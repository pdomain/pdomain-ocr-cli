param(
    [Parameter(Mandatory = $true)][string]$InstallerPath,
    [Parameter(Mandatory = $true)][string]$OutDir,
    [switch]$RemoveOwnedTooling,
    [switch]$CaptureSimulatedRuntimePreview,
    [switch]$DownloadModels
)

$ErrorActionPreference = 'Stop'
if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT -or -not [Environment]::UserInteractive) {
    throw 'Run this acceptance test on an interactive Windows desktop.'
}
$InstallerPath = (Resolve-Path -LiteralPath $InstallerPath).ProviderPath
$OutDir = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutDir)
if (Test-Path -LiteralPath $OutDir) { throw "Choose a fresh evidence directory: $OutDir" }
$null = [IO.Directory]::CreateDirectory($OutDir)

Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes, System.Windows.Forms, System.Drawing
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;

public static class OcrAcceptanceNative {
    [DllImport("user32.dll")]
    public static extern void mouse_event(uint flags, int x, int y, int data, UIntPtr extra);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern IntPtr SendMessage(IntPtr hwnd, int msg, int param, StringBuilder text);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)]
    public static extern IntPtr SendMessageTimeout(IntPtr hwnd, uint message, UIntPtr wParam, string setting, uint flags, uint timeout, out UIntPtr result);
}
'@

$Local = [Environment]::GetFolderPath('LocalApplicationData')
$Run = Join-Path $Local ('Temp\ocr-cli-acceptance-' + [Guid]::NewGuid().ToString('N').Substring(0, 12))
$ProgramsRoot = Join-Path $Local 'Programs\pdomain-ocr-cli'
$RegistryKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\pdomain-ocr-cli'
$PowerShell = Join-Path ([Environment]::SystemDirectory) 'WindowsPowerShell\v1.0\powershell.exe'
$ToolDir = Join-Path $Run 'tools'
$Tool = Join-Path $ToolDir 'pdomain-ocr-cli'
$Bin = Join-Path $Run 'bin'
$Cache = Join-Path $Run 'cache'
$Launcher = Join-Path $Bin 'pdomain-ocr.exe'
$AppData = Join-Path $Run 'roaming'
$Preference = Join-Path ([Environment]::GetFolderPath('ApplicationData')) 'pdomain-ocr\update.toml'
$Automation = [Windows.Automation.AutomationElement]
$Descendants = [Windows.Automation.TreeScope]::Descendants
$Results = [ordered]@{ passed = $false; runtime_changes_disabled = $true; screenshots = @() }
$NativeProcess = $null
$UserPath = $null
$RunCreated = $false
$InstallStarted = $false

function Write-ProgressLog([string]$Message) {
    ('{0:HH:mm:ss} {1}' -f (Get-Date), $Message) | Add-Content -LiteralPath (Join-Path $OutDir 'steps.log')
}

function Save-Screenshot([string]$Name) {
    $Desktop = [Windows.Forms.SystemInformation]::VirtualScreen
    $Bitmap = [Drawing.Bitmap]::new($Desktop.Width, $Desktop.Height)
    $Graphics = [Drawing.Graphics]::FromImage($Bitmap)
    try {
        $Graphics.CopyFromScreen($Desktop.X, $Desktop.Y, 0, 0, $Bitmap.Size)
        $File = "$Name.png"
        $Bitmap.Save((Join-Path $OutDir $File), [Drawing.Imaging.ImageFormat]::Png)
        $Results.screenshots += $File
    } finally {
        $Graphics.Dispose()
        $Bitmap.Dispose()
    }
}

function Wait-NativeElement {
    param(
        [Diagnostics.Process]$Process,
        [string]$Name,
        [int]$TimeoutSeconds = 30,
        [switch]$Disabled,
        [switch]$BottomRow,
        [string]$WindowTitle
    )
    $Deadline = [DateTime]::UtcNow.AddSeconds($TimeoutSeconds)
    $Condition = if ($Name) { [Windows.Automation.PropertyCondition]::new($Automation::NameProperty, $Name) }
    do {
        $Process.Refresh()
        if ($Process.HasExited) { throw "Native process exited before '$Name' appeared: $($Process.ExitCode)." }
        if ($Process.MainWindowHandle -ne [IntPtr]::Zero) {
            try {
                $Window = $Automation::FromHandle($Process.MainWindowHandle)
                if ($WindowTitle -and $Window.Current.Name -cne $WindowTitle) {
                    Start-Sleep -Milliseconds 200
                    continue
                }
                if (-not $Name) { return $Window }
                $Elements = $Window.FindAll($Descendants, $Condition)
                foreach ($Element in $Elements) {
                    if ($Element.Current.IsEnabled -eq [bool]$Disabled) { continue }
                    if ($BottomRow -and $Element.Current.BoundingRectangle.Bottom -lt
                        ($Window.Current.BoundingRectangle.Bottom - 85)) { continue }
                    return $Element
                }
            } catch [Windows.Automation.ElementNotAvailableException] {}
        }
        Start-Sleep -Milliseconds 200
    } while ([DateTime]::UtcNow -lt $Deadline)
    throw "The native window or control '$Name' did not become available."
}

function Click-NativeElement($Element) {
    $Bounds = $Element.Current.BoundingRectangle
    if ($Bounds.IsEmpty) { throw 'The target control is not on the desktop.' }
    [Windows.Forms.Cursor]::Position = [Drawing.Point]::new(
        [int]($Bounds.X + $Bounds.Width / 2), [int]($Bounds.Y + $Bounds.Height / 2))
    Start-Sleep -Milliseconds 100
    [OcrAcceptanceNative]::mouse_event(2, 0, 0, 0, [UIntPtr]::Zero)
    [OcrAcceptanceNative]::mouse_event(4, 0, 0, 0, [UIntPtr]::Zero)
}

function Wait-NativeExit([Diagnostics.Process]$Process, [int]$ExpectedCode) {
    if (-not $Process.WaitForExit(30000)) { throw 'The native process did not exit.' }
    if ($Process.ExitCode -ne $ExpectedCode) {
        throw "Expected native exit $ExpectedCode, received $($Process.ExitCode)."
    }
}

function Save-InstallerLog([Diagnostics.Process]$Process) {
    try {
        $Window = Wait-NativeElement -Process $Process
        $Condition = [Windows.Automation.PropertyCondition]::new(
            $Automation::ControlTypeProperty, [Windows.Automation.ControlType]::Edit)
        $Log = $Window.FindFirst($Descendants, $Condition)
        if ($Log -and $Log.Current.NativeWindowHandle) {
            $Buffer = [Text.StringBuilder]::new(100000)
            $Count = [OcrAcceptanceNative]::SendMessage([IntPtr]$Log.Current.NativeWindowHandle, 13, $Buffer.Capacity, $Buffer)
            if ($Count.ToInt64() -gt 0) {
                $Buffer.ToString() | Set-Content -LiteralPath (Join-Path $OutDir 'installer.log') -Encoding UTF8
                return
            }
        }
        Write-ProgressLog 'Installer log control could not be read. Refer to the screenshots for its visible output.'
    } catch {
        Write-ProgressLog "Installer log could not be read: $($_.Exception.Message)"
    }
}

function Confirm-TestOwnedPath([string]$Path) {
    $Item = Get-Item -LiteralPath $Path
    $Boundary = [IO.Path]::GetFullPath($Run).TrimEnd('\') + '\'
    if (-not $Item.FullName.StartsWith($Boundary, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Optional cleanup path is outside test scratch: $Path"
    }
    while ($Item.FullName -ine $Run) {
        if ($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Optional cleanup path is redirected: $($Item.FullName)"
        }
        $Item = Get-Item -LiteralPath (Split-Path -Parent $Item.FullName)
    }
    if ($Item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw 'The test scratch root is redirected.'
    }
}

function Get-NativeRuntimeHashes {
    foreach ($Name in @('msvcp140.dll', 'vcruntime140.dll', 'vcruntime140_1.dll')) {
        $Path = Join-Path ([Environment]::SystemDirectory) $Name
        if (Test-Path -LiteralPath $Path -PathType Leaf) {
            '{0}:{1}' -f $Name, (Get-FileHash -LiteralPath $Path).Hash
        }
    }
}

function Scroll-UninstallPreview([Diagnostics.Process]$Process, [string]$Key) {
    $Window = Wait-NativeElement $Process
    $EditCondition = [Windows.Automation.PropertyCondition]::new(
        $Automation::ControlTypeProperty, [Windows.Automation.ControlType]::Edit)
    $Details = $Window.FindFirst($Descendants, $EditCondition)
    if (-not $Details -or $Details.Current.BoundingRectangle.IsEmpty) {
        # The readonly preview occupies the center of the uninstall window.
        $Details = $Window
    }
    Click-NativeElement $Details
    [Windows.Forms.SendKeys]::SendWait($Key)
}

function Save-SimulatedRuntimePreview([Reflection.Assembly]$SetupAssembly) {
    $WorkerStream = $SetupAssembly.GetManifestResourceStream('setup-worker.ps1')
    if (-not $WorkerStream) { throw 'The setup executable has no bundled native worker.' }
    $Reader = [IO.StreamReader]::new($WorkerStream)
    try { $Worker = $Reader.ReadToEnd() }
    finally { $Reader.Dispose() }
    $Tokens = $null
    $Errors = $null
    $WorkerAst = [Management.Automation.Language.Parser]::ParseInput($Worker, [ref]$Tokens, [ref]$Errors)
    $Preview = $WorkerAst.Find({
        param($Node)
        $Node -is [Management.Automation.Language.FunctionDefinitionAst] -and $Node.Name -ceq 'Show-NativeUninstall'
    }, $true)
    if ($Errors.Count -or -not $Preview) { throw 'The bundled worker did not provide the native uninstall preview.' }

    # Load only the preview definition. No worker entry point or uninstall callback runs.
    $Script = Join-Path $Run 'simulated-runtime-preview.ps1'
    $Preview.Extent.Text + @'

Add-Type -AssemblyName System.Windows.Forms, System.Drawing
[Windows.Forms.Application]::EnableVisualStyles()
$Root = 'C:\SIMULATED-PREVIEW'
$Runtime = @{
    Version = '14.52.37029'
    Architecture = 'x64'
    UninstallPath = (Join-Path $Root 'VC_redist.x64.exe')
}
$Choice = Show-NativeUninstall -Tool (Join-Path $Root 'OCR CLI') -Launcher (Join-Path $Root 'pdomain-ocr.exe') -RuntimePackage $Runtime
if ($Choice.Confirmed -or $Choice.RemoveVcRuntime) { exit 1 }
'@ | Set-Content -LiteralPath $Script -Encoding UTF8
    $Arguments = '-NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File "{0}"' -f $Script
    $PreviewProcess = Start-Process -FilePath $PowerShell -ArgumentList $Arguments -PassThru
    try {
        $null = Wait-NativeElement $PreviewProcess 'Also remove Microsoft Visual C++ Redistributable 14.52.37029 (x64)'
        $null = Wait-NativeElement $PreviewProcess 'Cancel'
        Scroll-UninstallPreview $PreviewProcess '^{END}'
        Save-Screenshot '11-simulated-owned-visual-cpp-preview'
        [Windows.Forms.SendKeys]::SendWait('{ESC}')
        Wait-NativeExit $PreviewProcess 0
        $Results.simulated_runtime_preview_dismissed = $true
    } finally {
        if (-not $PreviewProcess.HasExited) { $PreviewProcess.Kill() }
        $PreviewProcess.Dispose()
    }
}

function Wait-OptInCompletion([Diagnostics.Process]$Process) {
    $Deadline = [DateTime]::UtcNow.AddSeconds(180)
    do {
        $Process.Refresh()
        if ($Process.HasExited) { throw "Uninstaller exited before optional cleanup completed: $($Process.ExitCode)." }
        if ($Process.MainWindowHandle -ne [IntPtr]::Zero) {
            try {
                $Window = $Automation::FromHandle($Process.MainWindowHandle)
                $Elements = $Window.FindAll($Descendants, [Windows.Automation.Condition]::TrueCondition)
                foreach ($Element in $Elements) {
                    $Label = $Element.Current.Name
                    if (-not $Label) { continue }
                    if ($Label.StartsWith('OCR CLI was removed.', [StringComparison]::Ordinal)) { return $Label }
                    if ($Label.StartsWith('Registry-aware OCR CLI removal did not finish', [StringComparison]::Ordinal)) {
                        $Label | Set-Content -LiteralPath (Join-Path $OutDir 'cleanup-error-dialog.txt') -Encoding UTF8
                        Save-Screenshot '10-uninstall-error'
                        Click-NativeElement (Wait-NativeElement $Process 'OK')
                        Wait-NativeExit $Process 1
                        throw 'Optional cleanup failed. See cleanup-error-dialog.txt.'
                    }
                }
            } catch [Windows.Automation.ElementNotAvailableException] {}
        }
        Start-Sleep -Milliseconds 250
    } while ([DateTime]::UtcNow -lt $Deadline)
    throw 'Optional cleanup did not report completion.'
}

function Start-RegisteredUninstall([switch]$ProbeRuntime) {
    $Entry = Get-ItemProperty -LiteralPath $RegistryKey
    $Receipt = Get-Content -LiteralPath (Join-Path $ProgramsRoot 'install.json') -Raw | ConvertFrom-Json
    $Worker = Join-Path $ProgramsRoot 'setup-worker.ps1'
    $Arguments = '-NoLogo -NoProfile -NonInteractive -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File "{0}" -Mode Uninstall' -f $Worker
    $Expected = '"{0}" {1}' -f $PowerShell, $Arguments
    if ($Receipt.launcher -ine $Launcher -or $Receipt.tool_dir -ine $ToolDir -or
        $Receipt.environment.UV_CACHE_DIR -ine $Cache -or
        $Entry.UninstallString -ine $Expected -or $Entry.InstallLocation -ine $ProgramsRoot -or
        -not (Test-Path -LiteralPath $Worker -PathType Leaf)) {
        throw 'The native receipt or registered command does not match this test installation.'
    }
    $Entry.UninstallString | Set-Content -LiteralPath (Join-Path $OutDir 'registered-command.txt') -Encoding UTF8
    # Launch like Installed Apps, without a cache override inherited from the test shell.
    $PreviousCache = $env:UV_CACHE_DIR
    $PreviousRuntime = $env:PD_OCR_SKIP_VC_RUNTIME
    try {
        $env:UV_CACHE_DIR = $null
        $env:PD_OCR_SKIP_VC_RUNTIME = if ($ProbeRuntime) { $null } else { '1' }
        Start-Process -FilePath $PowerShell -ArgumentList $Arguments -PassThru
    } finally {
        $env:UV_CACHE_DIR = $PreviousCache
        $env:PD_OCR_SKIP_VC_RUNTIME = $PreviousRuntime
    }
}

function Get-UserPath {
    $Key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment')
    if (-not $Key) { return @{ Value = $null; Kind = $null } }
    try {
        $Value = $Key.GetValue('Path', $null, 'DoNotExpandEnvironmentNames')
        @{
            Value = $Value
            Kind = if ($null -ne $Value) { $Key.GetValueKind('Path') }
        }
    } finally { $Key.Dispose() }
}

function Restore-UserPath($Original) {
    $Current = Get-UserPath
    if ($Current.Value -ceq $Original.Value -and $Current.Kind -eq $Original.Kind) { return }
    $Remaining = @($Current.Value -split ';' | Where-Object { $_.Trim().TrimEnd('\') -ine $Bin.TrimEnd('\') }) -join ';'
    $Raw = ([string]$Original.Value).Trim(';')
    $Expanded = [Environment]::ExpandEnvironmentVariables([string]$Original.Value).Trim(';')
    if ($Remaining.Trim(';') -cne $Raw -and $Remaining.Trim(';') -cne $Expanded) {
        throw 'The user PATH also changed outside this test. It was kept for manual review.'
    }
    $Key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment', $true)
    if (-not $Key) { throw 'The user Environment key is unavailable.' }
    try {
        if ($null -eq $Original.Kind) { $Key.DeleteValue('Path', $false) }
        else { $Key.SetValue('Path', $Original.Value, $Original.Kind) }
    } finally { $Key.Dispose() }
    $BroadcastResult = [UIntPtr]::Zero
    $null = [OcrAcceptanceNative]::SendMessageTimeout([IntPtr]65535, 26, [UIntPtr]::Zero, 'Environment', 2, 1000, [ref]$BroadcastResult)
}

function Test-NewTerminal([string]$Version) {
    $Probe = Join-Path $Run 'terminal.ps1'
    $Done = Join-Path $Run 'terminal-done'
    @'
param([string]$ExpectedLauncher, [string]$ExpectedVersion, [string]$Log)
$ErrorActionPreference = 'Stop'
$Result = 'fail'
Start-Transcript -Path $Log | Out-Null
try {
    $Command = Get-Command pdomain-ocr -CommandType Application
    if ($Command.Source -ine $ExpectedLauncher) { throw 'PATH resolved a different launcher.' }
    Write-Host ('Resolved pdomain-ocr at ' + $Command.Source)
    $VersionOutput = (pdomain-ocr --version | Out-String).Trim()
    Write-Host $VersionOutput
    if ($LASTEXITCODE -ne 0 -or $VersionOutput -cne "pdomain-ocr $ExpectedVersion") { throw 'CLI version check failed.' }
    pdomain-ocr --check-runtime
    if ($LASTEXITCODE -ne 0) { throw 'CLI runtime check failed.' }
    $Result = 'pass'
} catch {
    Write-Host $_.Exception.Message
} finally {
    Stop-Transcript | Out-Null
    $Result | Set-Content -LiteralPath (Join-Path $PSScriptRoot 'terminal-done')
}
'@ | Set-Content -LiteralPath $Probe -Encoding UTF8
    $OldPath = $env:PATH
    try {
        $env:PATH = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' +
            [Environment]::ExpandEnvironmentVariables([string](Get-UserPath).Value)
        $Arguments = '-NoLogo -NoProfile -NoExit -ExecutionPolicy Bypass -File "{0}" "{1}" "{2}" "{3}"' -f
            $Probe, $Launcher, $Version, (Join-Path $OutDir 'terminal.log')
        $Terminal = Start-Process -FilePath $PowerShell -ArgumentList $Arguments -PassThru
    } finally { $env:PATH = $OldPath }
    try {
        $Deadline = [DateTime]::UtcNow.AddSeconds(90)
        while (-not (Test-Path -LiteralPath $Done) -and [DateTime]::UtcNow -lt $Deadline) {
            Start-Sleep -Milliseconds 250
        }
        Save-Screenshot '06-terminal-version-runtime'
        if (-not (Test-Path -LiteralPath $Done) -or (Get-Content -LiteralPath $Done -Raw).Trim() -cne 'pass') {
            throw 'The new terminal failed its PATH, version, or runtime check.'
        }
    } finally {
        $Terminal.Refresh()
        if (-not $Terminal.HasExited) { Stop-Process -InputObject $Terminal }
    }
}

try {
    $Identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $Administrators = [Security.Principal.SecurityIdentifier]::new('S-1-5-32-544')
    $Results.elevated = [Security.Principal.WindowsPrincipal]::new($Identity).IsInRole($Administrators)
    if ((Test-Path -LiteralPath $RegistryKey) -or (Test-Path -LiteralPath $ProgramsRoot) -or
        (Get-Command pdomain-ocr.exe -CommandType Application -ErrorAction SilentlyContinue) -or
        (Get-Process -Name 'OCR-CLI-Setup' -ErrorAction SilentlyContinue)) {
        throw 'Use a clean disposable profile. An OCR CLI launcher, setup window, or native install already exists.'
    }
    $UserPath = Get-UserPath
    $OriginalRuntimeHashes = @(Get-NativeRuntimeHashes) -join [Environment]::NewLine
    $OriginalPreference = if (Test-Path -LiteralPath $Preference -PathType Leaf) { (Get-FileHash -LiteralPath $Preference).Hash }
    $SetupAssembly = [Reflection.Assembly]::Load([IO.File]::ReadAllBytes($InstallerPath))
    $TagStream = $SetupAssembly.GetManifestResourceStream('release-tag')
    if (-not $TagStream) { throw 'The executable has no bundled release tag.' }
    $Reader = [IO.StreamReader]::new($TagStream)
    try { $Tag = $Reader.ReadToEnd() }
    finally { $Reader.Dispose() }
    if ($Tag -cnotmatch '\Av[0-9]+\.[0-9]+\.[0-9]+\z') { throw 'The installer release tag is invalid.' }
    $Version = $Tag.Substring(1)
    $Results.release = $Tag
    $Results.installer_sha256 = (Get-FileHash -LiteralPath $InstallerPath).Hash

    foreach ($Path in @($Run, $AppData)) { $null = [IO.Directory]::CreateDirectory($Path) }
    $RunCreated = $true
    $Results.scratch_root = $Run
    $env:UV_TOOL_DIR = $ToolDir
    $env:UV_TOOL_BIN_DIR = $Bin
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $Run 'python'
    $env:UV_CACHE_DIR = $Cache
    $env:UV_INSTALL_DIR = $Bin
    $env:UV_UNMANAGED_INSTALL = $null
    $env:UV_NO_MODIFY_PATH = $null
    $env:UV_MANAGED_PYTHON = '1'
    $env:CARGO_HOME = Join-Path $Run 'cargo'
    $env:CARGO_DIST_FORCE_INSTALL_DIR = $null
    $env:XDG_BIN_HOME = $Bin
    $env:XDG_DATA_HOME = Join-Path $Run 'data'
    $env:HF_HOME = Join-Path $Run 'models'
    $env:HF_HUB_CACHE = Join-Path $env:HF_HOME 'hub'
    $env:HUGGINGFACE_HUB_CACHE = $null
    $env:TRANSFORMERS_CACHE = $null
    $env:TORCH_HOME = Join-Path $Run 'torch'
    $env:PD_SUITE_DATA_DIR = Join-Path $Run 'suite'
    $env:XDG_CONFIG_HOME = Join-Path $Run 'config'
    $env:APPDATA = $AppData
    $env:PD_OCR_SKIP_VC_RUNTIME = '1'
    $SetupCopy = Join-Path $Run 'OCR-CLI-Setup.exe'
    Copy-Item -LiteralPath $InstallerPath -Destination $SetupCopy

    $NativeProcess = Start-Process -FilePath $SetupCopy -PassThru
    $Cancel = Wait-NativeElement $NativeProcess 'Cancel'
    Save-Screenshot '01-setup-options'
    Click-NativeElement $Cancel
    Wait-NativeExit $NativeProcess 1602
    Save-Screenshot '02-setup-cancelled'
    if (@($Tool, $Launcher, $RegistryKey, $ProgramsRoot | Where-Object { Test-Path -LiteralPath $_ }).Count) {
        throw 'Cancel changed the installation.'
    }
    $Results.setup_cancel_preserved_baseline = $true

    $NativeProcess = Start-Process -FilePath $SetupCopy -PassThru
    $Models = Wait-NativeElement $NativeProcess 'Pre-download DocTR OCR and page layout model files'
    $Toggle = $null
    $HasToggle = $Models.TryGetCurrentPattern([Windows.Automation.TogglePattern]::Pattern, [ref]$Toggle)
    if ($HasToggle -and $Toggle.Current.ToggleState -ne [Windows.Automation.ToggleState]::On) {
        throw 'Setup did not start with model downloads selected.'
    }
    if ($DownloadModels) {
        Save-Screenshot '03-setup-model-download-selected'
    } else {
        Click-NativeElement $Models
        Start-Sleep -Milliseconds 200
        if ($HasToggle) {
            if ($Toggle.Current.ToggleState -ne [Windows.Automation.ToggleState]::Off) {
                throw 'The model download selection did not clear.'
            }
            $Results.skip_models_checked = $true
        } else {
            Write-ProgressLog 'The checkbox provider does not expose TogglePattern. Review 03-setup-skip-models.png.'
        }
        Save-Screenshot '03-setup-skip-models'
    }
    $Install = Wait-NativeElement $NativeProcess 'Install'
    $InstallStarted = $true
    Click-NativeElement $Install
    Write-ProgressLog 'Install clicked'
    $null = Wait-NativeElement $NativeProcess 'Cancel' -Disabled
    Save-Screenshot '04-installing'
    # Setup changes the bottom Cancel button to Close after the worker returns.
    $Close = Wait-NativeElement $NativeProcess 'Close' 420 -BottomRow
    Save-Screenshot '05-install-result'
    Save-InstallerLog $NativeProcess
    Click-NativeElement $Close
    Wait-NativeExit $NativeProcess 0
    $Entry = Get-ItemProperty -LiteralPath $RegistryKey
    if ($Entry.DisplayName -cne 'OCR CLI' -or $Entry.DisplayVersion -cne $Version -or
        -not (Test-Path -LiteralPath $Launcher -PathType Leaf)) {
        throw 'Installed launcher or Windows registration did not match the setup release.'
    }
    $Results.installed_apps_registration = $true
    $Receipt = Get-Content -LiteralPath (Join-Path $ProgramsRoot 'install.json') -Raw | ConvertFrom-Json
    if ($Receipt.environment.UV_CACHE_DIR -ine $Cache) {
        throw 'Native setup did not retain the isolated package cache path.'
    }
    Confirm-TestOwnedPath $Cache
    $ResolvedCache = (& $Receipt.uv cache dir | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or $ResolvedCache -ine $Cache) {
        throw 'uv did not identify the isolated package cache.'
    }
    $CachedPackages = @(Get-ChildItem -LiteralPath $Cache -Directory -Filter 'archive-v*' |
        ForEach-Object { Get-ChildItem -LiteralPath $_.FullName -Directory })
    if (-not $CachedPackages.Count) { throw 'Setup did not populate the isolated package cache.' }
    foreach ($Package in $CachedPackages) { Confirm-TestOwnedPath $Package.FullName }
    $Results.uv_cache_path = $Cache
    $Results.cached_package_archives_before = $CachedPackages.Count
    $CachedPackages.FullName | Set-Content -LiteralPath (Join-Path $OutDir 'uv-cache-before.txt') -Encoding UTF8
    $ToolPython = Join-Path $Tool 'Scripts\python.exe'
    $BasePython = (& $ToolPython -I -c 'from pathlib import Path; import sys; print(Path(sys._base_executable).resolve())' | Out-String).Trim()
    if ($LASTEXITCODE -ne 0 -or -not [IO.Path]::IsPathRooted($BasePython)) {
        throw 'The installed tool did not report an absolute base Python path.'
    }
    $RetainedRuntimes = @{}
    $ExpectedRemovals = @()
    if ($RemoveOwnedTooling) {
        $ManagedRoot = [IO.Path]::GetFullPath($env:UV_PYTHON_INSTALL_DIR).TrimEnd('\') + '\'
        if ($Receipt.uv -ine (Join-Path $Bin 'uv.exe') -or
            -not $BasePython.StartsWith($ManagedRoot, [StringComparison]::OrdinalIgnoreCase)) {
            throw 'Optional removal requires uv and managed Python installed inside this test case.'
        }
        $PythonBuild = $BasePython.Substring($ManagedRoot.Length).Split('\')[0]
        if ($PythonBuild -cnotmatch '\Acpython-[0-9]+\.[0-9]+\.[0-9]+-windows-[a-z0-9_]+-[a-z0-9_]+\z') {
            throw 'The test receipt did not identify an exact managed Python build.'
        }
        $ExpectedRemovals = @(Join-Path $ManagedRoot $PythonBuild)
        $ExpectedRemovals += @('uv.exe', 'uvx.exe', 'uvw.exe' | ForEach-Object { Join-Path $Bin $_ } |
            Where-Object { Test-Path -LiteralPath $_ -PathType Leaf })
        Confirm-TestOwnedPath $BasePython
        foreach ($Runtime in $ExpectedRemovals) { Confirm-TestOwnedPath $Runtime }
        $Results.test_owned_tooling = $ExpectedRemovals
    } else {
        foreach ($Runtime in @($Receipt.uv, $BasePython)) {
            $RetainedRuntimes[$Runtime] = (Get-FileHash -LiteralPath $Runtime).Hash
        }
    }
    $CachedModels = @()
    if (Test-Path -LiteralPath $env:HF_HUB_CACHE) {
        $CachedModels = @(Get-ChildItem -LiteralPath $env:HF_HUB_CACHE -Directory -Filter 'models--*')
    }
    if ($DownloadModels) {
        $ModelWeights = @(Get-ChildItem -LiteralPath $env:HF_HUB_CACHE -Recurse -File |
            Where-Object { $_.Length -ge 1MB -and ($_.FullName -match '\\blobs\\' -or
                $_.Extension -in '.pt', '.pth', '.bin', '.safetensors', '.onnx') } |
            Group-Object Length | ForEach-Object { $_.Group[0] })
        if ($CachedModels.Count -lt 2 -or $ModelWeights.Count -lt 3) {
            throw 'Setup did not populate the isolated OCR and layout model caches.'
        }
        $Results.model_repositories_downloaded = @($CachedModels.Name)
        $Results.model_weights_downloaded = @($ModelWeights | ForEach-Object { @{name = $_.Name; bytes = $_.Length} })
    } elseif ($CachedModels.Count) {
        throw 'Model repositories were downloaded despite clearing the setup option.'
    } else {
        $Results.no_model_prefetch = $true
    }
    Write-ProgressLog 'Starting a new terminal with the persisted Windows PATH to check version and runtime'
    Test-NewTerminal $Version
    $Results.terminal_path_version_runtime = $true

    $Sentinel = Join-Path $Run 'keep.txt'
    'keep me' | Set-Content -LiteralPath $Sentinel
    # This pass exercises read-only runtime eligibility and always dismisses the dialog.
    $NativeProcess = Start-RegisteredUninstall -ProbeRuntime
    $Cancel = Wait-NativeElement $NativeProcess 'Cancel'
    $null = Wait-NativeElement $NativeProcess 'Also remove Microsoft Visual C++ Redistributable' -Disabled
    $Results.actual_runtime_preview_ineligible = $true
    Save-Screenshot '07-uninstall-preview'
    Scroll-UninstallPreview $NativeProcess '^{END}'
    Save-Screenshot '07a-uninstall-preview-runtime-and-settings'
    [Windows.Forms.SendKeys]::SendWait('^{HOME}')
    if ($RemoveOwnedTooling) {
        Click-NativeElement (Wait-NativeElement $NativeProcess 'Select all eligible uv components')
        Save-Screenshot '07b-uninstall-uv-components-selected'
    }
    Click-NativeElement $Cancel
    Wait-NativeExit $NativeProcess 0
    Save-Screenshot '08-uninstall-cancelled'
    $RemainingPackages = @($CachedPackages | Where-Object { Test-Path -LiteralPath $_.FullName })
    if (-not (Test-Path -LiteralPath $RegistryKey) -or -not (Test-Path -LiteralPath $Launcher) -or
        $RemainingPackages.Count -ne $CachedPackages.Count) {
        throw 'Cancel removed part of the installation or package cache.'
    }
    $Results.uninstall_cancel_preserved_install = $true

    $NativeProcess = Start-RegisteredUninstall
    if ($RemoveOwnedTooling) {
        $null = Wait-NativeElement $NativeProcess 'Also remove Microsoft Visual C++ Redistributable' -Disabled
        Click-NativeElement (Wait-NativeElement $NativeProcess 'Also remove uv executables')
        Click-NativeElement (Wait-NativeElement $NativeProcess 'Also remove Managed Python')
        Click-NativeElement (Wait-NativeElement $NativeProcess 'Also clear the uv package cache')
        Start-Sleep -Milliseconds 150
    }
    $Approve = Wait-NativeElement $NativeProcess 'OK'
    Save-Screenshot '09-uninstall-confirmation'
    Click-NativeElement $Approve
    if ($RemoveOwnedTooling) {
        $ConfirmCache = Wait-NativeElement $NativeProcess 'Yes' -WindowTitle 'Clear the uv package cache?'
        Save-Screenshot '09b-uv-cache-confirmation'
        $Warning = Wait-NativeElement $NativeProcess -WindowTitle 'Clear the uv package cache?'
        $WarningPaths = @($Warning.FindAll($Descendants, [Windows.Automation.Condition]::TrueCondition) |
            ForEach-Object { $_.Current.Name -split '\r?\n' } |
            ForEach-Object { $_.Trim() } | Where-Object { $_ -match '^(?:[A-Za-z]:\\|\\\\)' })
        if ($WarningPaths.Count -ne 1 -or $WarningPaths[0] -ine $Cache) {
            Click-NativeElement (Wait-NativeElement $NativeProcess 'No' -WindowTitle 'Clear the uv package cache?')
            throw 'The cache warning did not name only the isolated package cache.'
        }
        Click-NativeElement $ConfirmCache
        $Outcome = Wait-OptInCompletion $NativeProcess
        $Outcome | Set-Content -LiteralPath (Join-Path $OutDir 'optional-results.txt') -Encoding UTF8
    } else {
        $null = Wait-NativeElement $NativeProcess 'OCR CLI was removed.' 120
    }
    Save-Screenshot '10-uninstall-complete'
    Click-NativeElement (Wait-NativeElement $NativeProcess 'OK')
    Wait-NativeExit $NativeProcess 0
    if (@($Tool, $Launcher, $RegistryKey, $ProgramsRoot | Where-Object { Test-Path -LiteralPath $_ }).Count) {
        throw 'Uninstall left the owned launcher, tool, files, or registration.'
    }
    if ((Get-Content -LiteralPath $Sentinel -Raw).Trim() -cne 'keep me') {
        throw 'Uninstall changed an unrelated file.'
    }
    if ($DownloadModels) {
        $MissingModels = @(($CachedModels + $ModelWeights) | Where-Object { -not (Test-Path -LiteralPath $_.FullName) })
        if ($MissingModels.Count) {
            throw 'Uninstall removed an unselected model cache or weight.'
        }
        $Results.unselected_model_caches_preserved = $true
    }
    $SavedPreference = Join-Path $AppData 'pdomain-ocr\update.toml'
    if (-not (Test-Path -LiteralPath $SavedPreference -PathType Leaf)) {
        throw 'Setup did not write the preference in the isolated Windows configuration, or uninstall removed it.'
    }
    $RemainingPackages = @($CachedPackages | Where-Object { Test-Path -LiteralPath $_.FullName })
    $Results.cached_package_archives_after = $RemainingPackages.Count
    if ($RemoveOwnedTooling) {
        foreach ($Runtime in $ExpectedRemovals) {
            if (Test-Path -LiteralPath $Runtime) { throw "Selected test-owned tooling was retained: $Runtime" }
        }
        if ($RemainingPackages.Count) { throw 'Selected package cache cleanup retained cached packages.' }
        $Results.opt_in_uv_and_python_removed = $true
        $Results.opt_in_uv_cache_cleared = $true
    } else {
        foreach ($Runtime in $RetainedRuntimes.Keys) {
            if (-not (Test-Path -LiteralPath $Runtime -PathType Leaf) -or
                (Get-FileHash -LiteralPath $Runtime).Hash -cne $RetainedRuntimes[$Runtime]) {
                throw 'Default removal did not preserve uv and base Python.'
            }
        }
        if ($RemainingPackages.Count -ne $CachedPackages.Count) {
            throw 'Default removal did not preserve the package cache.'
        }
        $Results.default_uninstall = $true
        $Results.uv_and_python_retained = $true
    }
    if ($CaptureSimulatedRuntimePreview) { Save-SimulatedRuntimePreview $SetupAssembly }
    if ((@(Get-NativeRuntimeHashes) -join [Environment]::NewLine) -cne $OriginalRuntimeHashes) {
        throw 'Visual C++ runtime files changed during the acceptance test.'
    }
    $Results.visual_cpp_runtime_preserved = $true
    $Results.isolated_settings_retained = $true
    $Results.passed = $true
} catch {
    $Results.error = $_.Exception.Message
    $Results.script_stack = $_.ScriptStackTrace
    Write-ProgressLog $Results.error
    try { Save-Screenshot 'failure' } catch { Write-ProgressLog "Screenshot failed: $($_.Exception.Message)" }
} finally {
    try {
        if ($RunCreated) {
            if ($NativeProcess -and -not $NativeProcess.HasExited) {
                if ($InstallStarted) {
                    throw 'A native process is still open. Its test files and PATH were kept for diagnosis.'
                }
                Click-NativeElement (Wait-NativeElement $NativeProcess 'Cancel')
                Wait-NativeExit $NativeProcess 1602
            }
            if ((Test-Path -LiteralPath $RegistryKey) -and -not $Results.default_uninstall) {
                $NativeProcess = Start-RegisteredUninstall
                Click-NativeElement (Wait-NativeElement $NativeProcess 'OK')
                $null = Wait-NativeElement $NativeProcess 'OCR CLI was removed.' 120
                Save-Screenshot 'recovery-uninstall-complete'
                Click-NativeElement (Wait-NativeElement $NativeProcess 'OK')
                Wait-NativeExit $NativeProcess 0
                $Results.recovery_uninstall = $true
            }
            Restore-UserPath $UserPath
            $Restored = Get-UserPath
            $Results.user_path_restored = $Restored.Value -ceq $UserPath.Value -and $Restored.Kind -eq $UserPath.Kind
            $CurrentPreference = if (Test-Path -LiteralPath $Preference -PathType Leaf) { (Get-FileHash -LiteralPath $Preference).Hash }
            $Results.profile_preference_unchanged = $CurrentPreference -ceq $OriginalPreference
            if (-not $Results.user_path_restored -or -not $Results.profile_preference_unchanged) {
                throw 'A pre-test profile setting changed.'
            }
            if ((Test-Path -LiteralPath $RegistryKey) -or (Test-Path -LiteralPath $ProgramsRoot)) {
                throw 'Native setup state remains. The test files were kept for guarded removal.'
            }
            $Directory = Get-Item -LiteralPath $Run
            if ($Directory.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw 'The test directory is a reparse point. It was kept.'
            }
            $Extended = '\\?\' + $Run
            & $env:ComSpec /d /c rd /s /q $Extended
            if ($LASTEXITCODE -ne 0 -or (Test-Path -LiteralPath $Run)) {
                throw 'The disposable test directory could not be removed.'
            }
            $Results.scratch_removed = $true
        }
    } catch {
        $Results.passed = $false
        $Results.cleanup_error = $_.Exception.Message
        Write-ProgressLog $Results.cleanup_error
    }
    $Results | ConvertTo-Json -Depth 3 | Set-Content -LiteralPath (Join-Path $OutDir 'result.json') -Encoding UTF8
}
if (-not $Results.passed) { throw "Windows installer acceptance failed. Evidence: $OutDir" }
Write-Output "Windows installer acceptance passed. Evidence: $OutDir"
