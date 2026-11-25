param(
    [Parameter(Mandatory = $true)][ValidateSet('Install', 'Uninstall', 'ProbeRuntime', 'InstallRuntime')][string]$Mode,
    [string]$ReleaseTag,
    [switch]$SkipModels,
    [switch]$AutoUpdateCheck
)

$ErrorActionPreference = 'Stop'
if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) { throw 'OCR CLI Setup requires Windows.' }

if ($Mode -eq 'ProbeRuntime' -or $Mode -eq 'InstallRuntime') {
    $StagedInstaller = Join-Path $PSScriptRoot 'install.ps1'
    if ($Mode -eq 'ProbeRuntime') {
        $RuntimeStatus = & $StagedInstaller -ProbeNativeRuntime -NativeRuntimeDirectory $PSScriptRoot
        $ExpectedStatus = @(0, 2, 3010)
    } else {
        $RuntimeMutex = [Threading.Mutex]::new($false, 'Local\pdomain-ocr-cli-setup')
        $RuntimeLocked = $false
        try {
            try { $RuntimeLocked = $RuntimeMutex.WaitOne(0) }
            catch [Threading.AbandonedMutexException] { $RuntimeLocked = $true }
            if (-not $RuntimeLocked) { throw 'Another OCR CLI setup operation is running.' }
            $RuntimeStatus = & $StagedInstaller -PrepareNativeRuntime $PSScriptRoot
        } finally {
            if ($RuntimeLocked) { $RuntimeMutex.ReleaseMutex() }
            $RuntimeMutex.Dispose()
        }
        $ExpectedStatus = @(0, 3010)
    }
    if ($RuntimeStatus -isnot [int] -or $RuntimeStatus -notin $ExpectedStatus) {
        throw 'The Visual C++ runtime step did not report a valid status.'
    }
    exit $RuntimeStatus
}

$LocalAppData = [Environment]::GetFolderPath('LocalApplicationData')
$Root = Join-Path $LocalAppData 'Programs/pdomain-ocr-cli'
$RegistryKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\pdomain-ocr-cli'
$PowerShell = Join-Path ([Environment]::GetFolderPath('System')) 'WindowsPowerShell/v1.0/powershell.exe'
$WorkerPath = Join-Path $Root 'setup-worker.ps1'
$InstallerPath = Join-Path $Root 'install.ps1'
$StatePath = Join-Path $Root 'install.json'
$IconPath = Join-Path $Root 'ocr-cli.ico'
$UninstallCommand = '"{0}" -NoLogo -NoProfile -NonInteractive -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File "{1}" -Mode Uninstall' -f $PowerShell, $WorkerPath
$RetainedEnvironment = @(
    'PD_SUITE_DATA_DIR', 'UV_PYTHON_INSTALL_DIR', 'UV_CACHE_DIR', 'XDG_CONFIG_HOME',
    'HF_HOME', 'HF_HUB_CACHE', 'HUGGINGFACE_HUB_CACHE'
)

function Assert-PersistentPath {
    param([string]$Path, [string]$Description)
    if ($Path -notmatch '^(?:[a-z]:[\\/]|\\\\[^\\/]+[\\/][^\\/]+[\\/])') {
        throw "$Description must use an absolute Windows path: $Path"
    }
    $Full = [IO.Path]::GetFullPath($Path).TrimEnd('\', '/')
    $Stage = [IO.Path]::GetFullPath($PSScriptRoot).TrimEnd('\', '/')
    if ($Full -ieq $Stage -or $Full.StartsWith("$Stage\", [StringComparison]::OrdinalIgnoreCase)) {
        throw "$Description cannot be stored in the temporary setup directory."
    }
}

function Assert-NoReparsePoint {
    param([string]$Path)
    $Cursor = [IO.Path]::GetFullPath($Path)
    while ($Cursor) {
        $Item = Get-Item -LiteralPath $Cursor -Force -ErrorAction SilentlyContinue
        if ($Item -and ($Item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Setup cannot use a linked path: $Cursor"
        }
        $Cursor = Split-Path -Parent $Cursor
    }
}

function Assert-SetupDirectory {
    foreach ($Path in @($Root, $WorkerPath, $InstallerPath, $StatePath, $IconPath)) {
        Assert-NoReparsePoint -Path $Path
    }
    if (Test-Path -LiteralPath $RegistryKey) {
        $Entry = Get-ItemProperty -LiteralPath $RegistryKey -Name UninstallString
        if ($Entry.UninstallString -cne $UninstallCommand) {
            throw 'An existing Windows uninstall entry is outside this setup.'
        }
    }
    if ((Test-Path -LiteralPath $Root) -and -not (Test-Path -LiteralPath $StatePath -PathType Leaf)) {
        if (Get-ChildItem -LiteralPath $Root -Force | Select-Object -First 1) {
            throw "Setup cannot replace the existing files in $Root."
        }
    }
}

function Set-OwnedFile {
    param([string]$Destination, [string]$Source, [string]$Content)
    $Temporary = Join-Path $Root ([Guid]::NewGuid().ToString('N') + '.tmp')
    try {
        if ($Source) { Copy-Item -LiteralPath $Source -Destination $Temporary }
        else { Set-Content -LiteralPath $Temporary -Value $Content -Encoding UTF8 }
        if ([IO.File]::Exists($Destination)) {
            [IO.File]::Replace($Temporary, $Destination, [NullString]::Value)
        } else {
            [IO.File]::Move($Temporary, $Destination)
        }
    } finally {
        if ([IO.File]::Exists($Temporary)) { [IO.File]::Delete($Temporary) }
    }
}

function Get-NativeAppData {
    if ($env:APPDATA) { return $env:APPDATA }
    $ProfilePath = $env:USERPROFILE
    if (-not $ProfilePath -and $env:HOMEPATH) { $ProfilePath = "$($env:HOMEDRIVE)$($env:HOMEPATH)" }
    if ($ProfilePath) { Join-Path $ProfilePath 'AppData/Roaming' }
}

function Register-OcrCli {
    $StagedInstaller = Join-Path $PSScriptRoot 'install.ps1'
    if (Test-Path -LiteralPath $StatePath -PathType Leaf) {
        $Previous = Read-SetupState
        $env:UV_TOOL_DIR = $Previous.tool_dir
        $env:UV_TOOL_BIN_DIR = Split-Path -Parent $Previous.launcher
    }
    $PathOverrides = @('UV_TOOL_DIR', 'UV_TOOL_BIN_DIR', 'UV_INSTALL_DIR', 'UV_UNMANAGED_INSTALL',
        'CARGO_DIST_FORCE_INSTALL_DIR', 'CARGO_HOME', 'XDG_BIN_HOME', 'XDG_DATA_HOME', 'APPDATA')
    foreach ($Name in ($PathOverrides + $RetainedEnvironment)) {
        $Override = [Environment]::GetEnvironmentVariable($Name, 'Process')
        if ($Override) { Assert-PersistentPath -Path $Override -Description $Name }
    }
    $env:PD_OCR_INSTALL_AUTO_UPDATE_CHECK = if ($AutoUpdateCheck) { '1' } else { '0' }
    $Result = $null
    & $StagedInstaller -ReleaseTag $ReleaseTag -PassThruSetup -NativeRuntimeDirectory $PSScriptRoot -SkipModels:$SkipModels |
        ForEach-Object {
            if ($_ -is [pscustomobject] -and $_.PSObject.Properties['RestartRequired']) {
                $Result = $_
            } else {
                Write-Host $_
            }
        }
    if (-not $Result -or $Result.ReleaseTag -cne $ReleaseTag) {
        throw 'The installer did not confirm the requested release.'
    }

    foreach ($Path in @($Result.Uv, $Result.ToolDir, $Result.Launcher)) {
        Assert-PersistentPath -Path $Path -Description 'Installed OCR CLI path'
    }
    if (-not $Result.RestartRequired) {
        & $Result.Launcher --check-runtime | ForEach-Object { Write-Host $_ }
        if ($LASTEXITCODE -ne 0) {
            throw 'OCR CLI was installed, but the runtime check did not pass.'
        }
    }

    $AppData = Get-NativeAppData
    if ($AppData) { Assert-PersistentPath -Path $AppData -Description 'OCR CLI settings location' }
    $State = @{
        uv = $Result.Uv
        tool_dir = $Result.ToolDir
        launcher = $Result.Launcher
        app_data = $AppData
        environment = @{}
    }
    foreach ($Name in $RetainedEnvironment) {
        $State.environment[$Name] = [Environment]::GetEnvironmentVariable($Name, 'Process')
    }

    $ExistingSetup = Test-Path -LiteralPath $StatePath -PathType Leaf
    $null = New-Item -ItemType Directory -Path $Root -Force
    try {
        Set-OwnedFile -Source $StagedInstaller -Destination $InstallerPath
        Set-OwnedFile -Source $PSCommandPath -Destination $WorkerPath
        Set-OwnedFile -Source (Join-Path $PSScriptRoot 'ocr-cli.ico') -Destination $IconPath
        Set-OwnedFile -Content ($State | ConvertTo-Json -Depth 3) -Destination $StatePath
    } catch {
        if (-not $ExistingSetup) {
            foreach ($Owned in @($StatePath, $InstallerPath, $WorkerPath, $IconPath)) {
                if (Test-Path -LiteralPath $Owned -PathType Leaf) { Remove-Item -LiteralPath $Owned }
            }
        }
        throw
    }
    $NewEntry = -not (Test-Path -LiteralPath $RegistryKey)
    try {
        if ($NewEntry) { $null = New-Item -Path $RegistryKey -Force }
        $Values = @{
            DisplayName = 'OCR CLI'
            DisplayVersion = $ReleaseTag.Substring(1)
            InstallLocation = $Root
            UninstallString = $UninstallCommand
            DisplayIcon = $IconPath
            Publisher = 'pdomain'
        }
        foreach ($Name in $Values.Keys) {
            $null = New-ItemProperty -LiteralPath $RegistryKey -Name $Name -Value $Values[$Name] -PropertyType String -Force
        }
        foreach ($Name in @('NoModify', 'NoRepair')) {
            $null = New-ItemProperty -LiteralPath $RegistryKey -Name $Name -Value 1 -PropertyType DWord -Force
        }
    } catch {
        if ($NewEntry -and (Test-Path -LiteralPath $RegistryKey)) { Remove-Item -LiteralPath $RegistryKey }
        throw
    }
    if ($Result.RestartRequired) { return 3010 }
    return 0
}

function Read-SetupState {
    $State = Get-Content -LiteralPath $StatePath -Raw | ConvertFrom-Json
    foreach ($Path in @($State.uv, $State.tool_dir, $State.launcher)) {
        Assert-PersistentPath -Path $Path -Description 'Setup receipt path'
    }
    if ([IO.Path]::GetFileName($State.uv) -ine 'uv.exe' -or
        [IO.Path]::GetFileName($State.launcher) -ine 'pdomain-ocr.exe') {
        throw 'The setup receipt contains unexpected executables.'
    }
    return $State
}

function Get-NativeSettingsRemoval {
    param([string]$AppData)
    if (-not $AppData) { return }
    try {
        Assert-PersistentPath -Path $AppData -Description 'Recorded settings location'
        $Path = Join-Path $AppData 'pdomain-ocr/update.toml'
        Assert-NoReparsePoint -Path $Path
        if (Test-Path -LiteralPath $Path -PathType Leaf) {
            [pscustomobject]@{ Path = $Path; Hash = (Get-FileHash -LiteralPath $Path).Hash }
        }
    } catch {
        # Only a readable, unlinked OCR CLI preferences file is eligible.
    }
}

function Remove-NativeSettings {
    param([string]$AppData, $Expected)
    $Current = Get-NativeSettingsRemoval -AppData $AppData
    if (-not $Expected -or -not $Current -or $Current.Path -cne $Expected.Path -or $Current.Hash -cne $Expected.Hash) {
        return 'Kept OCR CLI settings because the file changed after the preview or could no longer be verified.'
    }
    try {
        Remove-Item -LiteralPath $Current.Path
        return "Removed OCR CLI settings: $($Current.Path)"
    } catch {
        return "Kept OCR CLI settings: $($_.Exception.Message)"
    }
}

function Show-NativeUninstall {
    param([string]$Tool, [string]$Launcher, $Plan, $RuntimePackage, $SettingsPreview, [string]$IconPath)

    $Choice = @{
        Confirmed = $false
        RemoveUv = $false
        RemoveUvCache = $false
        RemoveModels = $false
        RemovePython = $false
        RemoveVcRuntime = $false
        RemoveSettings = $false
    }
    $CachePaths = @()
    $Window = [Windows.Forms.Form]::new()
    $Window.Text = 'Uninstall OCR CLI'
    $Window.StartPosition = 'CenterScreen'
    $Window.Size = [Drawing.Size]::new(720, 625)
    $Window.MinimumSize = [Drawing.Size]::new(540, 470)
    $Window.AutoScaleMode = 'Dpi'
    $Icon = $null
    try {
        if ($IconPath -and (Test-Path -LiteralPath $IconPath -PathType Leaf)) {
            try {
                $Icon = [Drawing.Icon]::new($IconPath)
                $Window.Icon = $Icon
            } catch {
                Write-Verbose 'The retained OCR CLI icon could not be loaded.'
            }
        }
        $Layout = [Windows.Forms.TableLayoutPanel]::new()
        $Layout.Dock = 'Fill'
        $Layout.ColumnCount = 1
        $Layout.RowCount = 4
        $Layout.Padding = [Windows.Forms.Padding]::new(12)
        $null = $Layout.ColumnStyles.Add([Windows.Forms.ColumnStyle]::new('Percent', 100))
        $null = $Layout.RowStyles.Add([Windows.Forms.RowStyle]::new('AutoSize'))
        $null = $Layout.RowStyles.Add([Windows.Forms.RowStyle]::new('Percent', 100))
        $null = $Layout.RowStyles.Add([Windows.Forms.RowStyle]::new('AutoSize'))
        $null = $Layout.RowStyles.Add([Windows.Forms.RowStyle]::new('AutoSize'))
        $Window.Controls.Add($Layout)

        $Message = [Windows.Forms.Label]::new()
        $Message.AutoSize = $true
        $Message.Text = "Remove OCR CLI from this account?$([Environment]::NewLine)Optional removal boxes start unchecked. OCR input and output files stay."
        $Layout.Controls.Add($Message, 0, 0)

        $Preview = [Windows.Forms.TextBox]::new()
        $Preview.Dock = 'Fill'
        $Preview.Multiline = $true
        $Preview.ReadOnly = $true
        $Preview.WordWrap = $true
        $Preview.ScrollBars = 'Vertical'
        $Preview.AccessibleName = 'Uninstall details and paths'
        $Layout.Controls.Add($Preview, 0, 1)
        $Lines = [Collections.Generic.List[string]]::new()
        $Lines.Add('OCR CLI environment')
        $Lines.Add("  $Tool")
        $Lines.Add('OCR CLI launcher')
        $Lines.Add("  $Launcher")

        $Options = [Windows.Forms.FlowLayoutPanel]::new()
        $Options.Dock = 'Fill'
        $Options.AutoSize = $true
        $Options.FlowDirection = 'TopDown'
        $Options.WrapContents = $false
        $Layout.Controls.Add($Options, 0, 2)

        $Components = @(
            @{
                Name = 'uv'; Label = 'uv executables'; Selection = 'RemoveUv'
                Description = 'Removes the listed uv executables. Other tools or scripts that use uv can stop working.'
                Unavailable = 'Kept because setup has no verified record of installing the uv executables.'
            }
            @{
                Name = 'uv_cache'; Label = 'uv package cache'; Selection = 'RemoveUvCache'
                CheckboxText = 'Also clear the uv package cache'
                Description = 'Clears all cached uv packages at the listed location, including packages used by other tools. uv may need to download them again.'
                Unavailable = 'Kept because setup has no verified uv package cache location to clear.'
            }
            @{
                Name = 'python'; Label = 'Managed Python'; Selection = 'RemovePython'
                Description = 'Removes the listed Python version installed through uv. Other tools or virtual environments that use this exact build can stop working.'
                Unavailable = 'Kept because setup found no verified Python installation it could remove.'
            }
            @{
                Name = 'models'; Label = 'Downloaded OCR model entries'; Selection = 'RemoveModels'
                Description = 'Removes the listed model cache entries used for text and page layout detection. OCR may download them again. Shared model files stay.'
                Unavailable = 'Kept because setup found no verified OCR model cache entries it could remove.'
            }
            @{
                Name = 'runtime'; Label = 'Microsoft Visual C++ Redistributable'; Selection = 'RemoveVcRuntime'
                Description = 'Microsoft provides this runtime, and many Windows apps use it. Keep it unless you need to remove it. Windows may ask for administrator permission or a restart.'
                Unavailable = 'Kept because setup found no matching Visual C++ Redistributable it could remove.'
            }
            @{
                Name = 'settings'; Label = 'OCR CLI settings'; Selection = 'RemoveSettings'
                Description = 'Removes the saved automatic update preference. A future install can ask for the preference again. OCR input and output files stay.'
                Unavailable = 'No readable OCR CLI update preference file is available to remove.'
            }
        )
        $Boxes = @{}
        foreach ($Component in $Components) {
            $Paths = @()
            $Label = $Component.Label
            if ($Component.Name -eq 'runtime') {
                if ($RuntimePackage -and $RuntimePackage.UninstallPath) {
                    $Label = "$Label $($RuntimePackage.Version) ($($RuntimePackage.Architecture))"
                    $Paths = @($RuntimePackage.UninstallPath)
                }
            } elseif ($Component.Name -eq 'settings') {
                if ($SettingsPreview) { $Paths = @($SettingsPreview.Path) }
            } elseif ($Plan) {
                $Entry = $Plan.($Component.Name)
                if ($Entry -and $Entry.token) { $Paths = @($Entry.paths | Where-Object { $_ }) }
            }
            if ($Component.Name -eq 'uv_cache') { $CachePaths = $Paths }
            $Box = [Windows.Forms.CheckBox]::new()
            $Box.AutoSize = $true
            $Box.Text = if ($Component.CheckboxText) { $Component.CheckboxText } else { "Also remove $Label" }
            $Box.Checked = $false
            $Box.Enabled = $Paths.Count -gt 0
            $Options.Controls.Add($Box)
            $Boxes[$Component.Selection] = $Box
            $Lines.Add('')
            $Lines.Add($Label)
            if ($Component.Name -eq 'uv') {
                $Lines.Add('  uv is a Python package manager.')
                if ($Box.Enabled) { $Lines.Add('  A pdomain setup installed the listed uv files.') }
            }
            $Lines.Add("  $($Component.Description)")
            if ($Box.Enabled) {
                foreach ($Path in $Paths) { $Lines.Add("  $Path") }
            } else {
                $Reason = if ($Plan -and $Plan.reasons) { $Plan.reasons.($Component.Name) }
                if (-not $Reason) { $Reason = $Component.Unavailable }
                $Lines.Add("  $Reason")
            }
        }
        $Preview.Lines = $Lines.ToArray()

        $Actions = [Windows.Forms.FlowLayoutPanel]::new()
        $Actions.Dock = 'Fill'
        $Actions.AutoSize = $true
        $Actions.FlowDirection = 'RightToLeft'
        $Actions.WrapContents = $false
        $Layout.Controls.Add($Actions, 0, 3)

        $Cancel = [Windows.Forms.Button]::new()
        $Cancel.Text = 'Cancel'
        $Cancel.DialogResult = 'Cancel'
        $Actions.Controls.Add($Cancel)
        $Ok = [Windows.Forms.Button]::new()
        $Ok.Text = 'OK'
        $Ok.DialogResult = 'OK'
        $Actions.Controls.Add($Ok)
        $SelectUv = [Windows.Forms.Button]::new()
        $SelectUv.Text = 'Select all eligible uv components'
        $SelectUv.AutoSize = $true
        $UvBoxes = @($Boxes.RemoveUv, $Boxes.RemoveUvCache, $Boxes.RemovePython |
            Where-Object { $_.Enabled })
        $SelectUv.Enabled = $UvBoxes.Count -gt 0
        $SelectUv.Add_Click({
            foreach ($UvBox in $UvBoxes) { $UvBox.Checked = $true }
        }.GetNewClosure())
        $Actions.Controls.Add($SelectUv)
        $Window.CancelButton = $Cancel
        $Window.AcceptButton = $Cancel
        $Window.ActiveControl = $Cancel
        if ($Window.ShowDialog() -eq [Windows.Forms.DialogResult]::OK) {
            $Choice.Confirmed = $true
            foreach ($Component in $Components) {
                $Box = $Boxes[$Component.Selection]
                $Choice[$Component.Selection] = $Box.Enabled -and $Box.Checked
            }
        }
    } finally {
        $Window.Dispose()
        if ($Icon) { $Icon.Dispose() }
    }

    if ($Choice.RemoveUvCache) {
        $NewLine = [Environment]::NewLine
        $ListedCachePaths = $CachePaths -join $NewLine
        $Warning = "Clear all cached uv packages at the following location?$NewLine$NewLine$ListedCachePaths$NewLine$NewLine"
        $Warning += 'This cache may contain packages for other tools. uv may need to download them again. Environments linked to the cache may need to be reinstalled.'
        $Choice.RemoveUvCache = [Windows.Forms.MessageBox]::Show(
            $Warning, 'Clear the uv package cache?', 'YesNo', 'Warning', 'Button2'
        ) -eq [Windows.Forms.DialogResult]::Yes
    }
    if ($Choice.RemoveVcRuntime) {
        $NewLine = [Environment]::NewLine
        $Warning = 'Microsoft provides the Visual C++ runtime, and many Windows apps use it. Removing it can stop other apps from working. Keep it unless you need to remove it. Windows may ask for administrator permission.'
        $Warning += "$NewLine${NewLine}Remove version $($RuntimePackage.Version) ($($RuntimePackage.Architecture)) as well as OCR CLI?"
        $Choice.RemoveVcRuntime = [Windows.Forms.MessageBox]::Show(
            $Warning, 'Remove the Visual C++ runtime?', 'YesNo', 'Warning', 'Button2'
        ) -eq [Windows.Forms.DialogResult]::Yes
    }
    return $Choice
}

function Remove-RegisteredOcrCli {
    if ([IO.Path]::GetFullPath($PSCommandPath) -ine [IO.Path]::GetFullPath($WorkerPath) -or
        -not (Test-Path -LiteralPath $RegistryKey) -or
        -not (Test-Path -LiteralPath $StatePath -PathType Leaf)) {
        throw 'Open OCR CLI in Windows Installed apps to start removal.'
    }
    $State = Read-SetupState
    $Tool = Join-Path $State.tool_dir 'pdomain-ocr-cli'
    $SettingsPreview = Get-NativeSettingsRemoval -AppData $State.app_data
    $SelectionState = @{ Confirmed = $false; RemoveSettings = $false }
    $CleanupOutcomes = @()
    if ((Test-Path -LiteralPath $Tool) -or (Test-Path -LiteralPath $State.launcher)) {
        if (-not (Test-Path -LiteralPath $State.uv -PathType Leaf)) {
            throw 'The uv executable recorded by setup is missing. Reinstall OCR CLI and retry removal.'
        }
        if ($State.environment) {
            foreach ($Name in $RetainedEnvironment) {
                $Override = $State.environment.PSObject.Properties[$Name]
                if ($Override) {
                    [Environment]::SetEnvironmentVariable($Name, $Override.Value, 'Process')
                }
            }
        }
        $env:UV_TOOL_DIR = $State.tool_dir
        $env:UV_TOOL_BIN_DIR = Split-Path -Parent $State.launcher
        $env:UV_INSTALL_DIR = Split-Path -Parent $State.uv
        $env:PATH = $env:UV_INSTALL_DIR + ';' + $env:PATH

        $Dialog = (Get-Command Show-NativeUninstall -CommandType Function).ScriptBlock
        $Launcher = $State.launcher
        $Selector = {
            param($PreviewTool, $Plan, $RuntimePackage)
            $Selection = & $Dialog -Tool $PreviewTool -Launcher $Launcher -Plan $Plan -RuntimePackage $RuntimePackage -SettingsPreview $SettingsPreview -IconPath $IconPath
            $SelectionState.Confirmed = $Selection.Confirmed
            $SelectionState.RemoveSettings = $Selection.RemoveSettings
            return $Selection
        }.GetNewClosure()
        $UninstallOutput = @(& $InstallerPath -Uninstall -SelectNativeCleanup $Selector 6>&1)
        if (-not $SelectionState.Confirmed) { return }
        $CleanupOutcomes = @($UninstallOutput | ForEach-Object { [string]$_ } |
            Where-Object { $_ -match '^(Removed|Cleared|Kept|Keeping|Could not fully clear|Restart Windows) ' })
    } else {
        $Choice = [Windows.Forms.MessageBox]::Show(
            'OCR CLI is already absent. Remove its remaining setup entry?',
            'Uninstall OCR CLI', 'OKCancel', 'Question', 'Button2')
        if ($Choice -ne [Windows.Forms.DialogResult]::OK) { return }
    }
    if ((Test-Path -LiteralPath $Tool) -or (Test-Path -LiteralPath $State.launcher)) {
        throw 'Windows setup could not verify OCR CLI removal. The uninstall entry was kept.'
    }
    if ($SelectionState.RemoveSettings) {
        $CleanupOutcomes += Remove-NativeSettings -AppData $State.app_data -Expected $SettingsPreview
    }
    $Backup = @{}
    foreach ($Path in @($InstallerPath, $StatePath, $WorkerPath, $IconPath)) {
        if (Test-Path -LiteralPath $Path -PathType Leaf) {
            $Backup[$Path] = [IO.File]::ReadAllBytes($Path)
        }
    }
    try {
        foreach ($Path in $Backup.Keys) { Remove-Item -LiteralPath $Path }
        Remove-Item -LiteralPath $RegistryKey
    } catch {
        foreach ($Path in $Backup.Keys) {
            if (-not (Test-Path -LiteralPath $Path)) { [IO.File]::WriteAllBytes($Path, $Backup[$Path]) }
        }
        throw
    }
    if (-not (Get-ChildItem -LiteralPath $Root -Force | Select-Object -First 1)) {
        Remove-Item -LiteralPath $Root
    }
    $Message = 'OCR CLI was removed.'
    if ($CleanupOutcomes.Count) {
        $NewLine = [Environment]::NewLine
        $Message += $NewLine + $NewLine + ($CleanupOutcomes -join $NewLine)
    }
    $null = [Windows.Forms.MessageBox]::Show($Message, 'Uninstall OCR CLI', 'OK', 'Information')
}

$Mutex = [Threading.Mutex]::new($false, 'Local\pdomain-ocr-cli-setup')
$Locked = $false
$Status = 0
try {
    if ($Mode -eq 'Uninstall') { Add-Type -AssemblyName System.Windows.Forms, System.Drawing }
    try { $Locked = $Mutex.WaitOne(0) }
    catch [Threading.AbandonedMutexException] { $Locked = $true }
    if (-not $Locked) { throw 'Another OCR CLI setup operation is running.' }
    Assert-SetupDirectory
    if ($Mode -eq 'Install') { $Status = Register-OcrCli }
    else { Remove-RegisteredOcrCli }
} catch {
    if ($Mode -eq 'Install') { throw }
    $null = [Windows.Forms.MessageBox]::Show($_.Exception.Message, 'Uninstall OCR CLI', 'OK', 'Error')
    $Status = 1
} finally {
    if ($Locked) { $Mutex.ReleaseMutex() }
    $Mutex.Dispose()
}
exit $Status
