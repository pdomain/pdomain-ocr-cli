param(
    [Parameter(Mandatory = $true)][ValidateSet('Install', 'Uninstall')][string]$Mode,
    [string]$ReleaseTag,
    [switch]$SkipModels,
    [switch]$AutoUpdateCheck
)

$ErrorActionPreference = 'Stop'
if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) { throw 'OCR CLI Setup requires Windows.' }

$LocalAppData = [Environment]::GetFolderPath('LocalApplicationData')
$Root = Join-Path $LocalAppData 'Programs/pdomain-ocr-cli'
$RegistryKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\pdomain-ocr-cli'
$PowerShell = Join-Path ([Environment]::GetFolderPath('System')) 'WindowsPowerShell/v1.0/powershell.exe'
$WorkerPath = Join-Path $Root 'setup-worker.ps1'
$InstallerPath = Join-Path $Root 'install.ps1'
$StatePath = Join-Path $Root 'install.json'
$UninstallCommand = '"{0}" -NoLogo -NoProfile -NonInteractive -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File "{1}" -Mode Uninstall' -f $PowerShell, $WorkerPath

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
    foreach ($Path in @($Root, $WorkerPath, $InstallerPath, $StatePath)) {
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

function Register-OcrCli {
    $StagedInstaller = Join-Path $PSScriptRoot 'install.ps1'
    if (Test-Path -LiteralPath $StatePath -PathType Leaf) {
        $Previous = Read-SetupState
        $env:UV_TOOL_DIR = $Previous.tool_dir
        $env:UV_TOOL_BIN_DIR = Split-Path -Parent $Previous.launcher
    }
    foreach ($Name in @('UV_TOOL_DIR', 'UV_TOOL_BIN_DIR', 'UV_INSTALL_DIR', 'UV_UNMANAGED_INSTALL',
        'CARGO_DIST_FORCE_INSTALL_DIR', 'CARGO_HOME', 'UV_CACHE_DIR', 'UV_PYTHON_INSTALL_DIR',
        'HF_HOME', 'PD_SUITE_DATA_DIR', 'XDG_BIN_HOME', 'XDG_DATA_HOME', 'XDG_CONFIG_HOME')) {
        $Override = [Environment]::GetEnvironmentVariable($Name, 'Process')
        if ($Override) { Assert-PersistentPath -Path $Override -Description $Name }
    }
    $env:PD_OCR_INSTALL_AUTO_UPDATE_CHECK = if ($AutoUpdateCheck) { '1' } else { '0' }
    $Result = $null
    & $StagedInstaller -ReleaseTag $ReleaseTag -PassThruSetup -SkipModels:$SkipModels |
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

    $State = @{
        uv = $Result.Uv
        tool_dir = $Result.ToolDir
        launcher = $Result.Launcher
        environment = @{}
    }
    foreach ($Name in @('PD_SUITE_DATA_DIR', 'UV_PYTHON_INSTALL_DIR', 'XDG_CONFIG_HOME', 'HF_HOME')) {
        $State.environment[$Name] = [Environment]::GetEnvironmentVariable($Name, 'Process')
    }

    $ExistingSetup = Test-Path -LiteralPath $StatePath -PathType Leaf
    $null = New-Item -ItemType Directory -Path $Root -Force
    try {
        Set-OwnedFile -Source $StagedInstaller -Destination $InstallerPath
        Set-OwnedFile -Source $PSCommandPath -Destination $WorkerPath
        Set-OwnedFile -Content ($State | ConvertTo-Json -Depth 3) -Destination $StatePath
    } catch {
        if (-not $ExistingSetup) {
            foreach ($Owned in @($StatePath, $InstallerPath, $WorkerPath)) {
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

function Remove-RegisteredOcrCli {
    if ([IO.Path]::GetFullPath($PSCommandPath) -ine [IO.Path]::GetFullPath($WorkerPath) -or
        -not (Test-Path -LiteralPath $RegistryKey) -or
        -not (Test-Path -LiteralPath $StatePath -PathType Leaf)) {
        throw 'Open OCR CLI in Windows Installed apps to start removal.'
    }
    $State = Read-SetupState
    $Tool = Join-Path $State.tool_dir 'pdomain-ocr-cli'
    $Choice = [Windows.Forms.MessageBox]::Show(
        "Remove OCR CLI from this account?$([Environment]::NewLine)$Tool$([Environment]::NewLine)$([Environment]::NewLine)OCR files, settings, models, uv, and Python will stay.",
        'Uninstall OCR CLI', 'OKCancel', 'Question', 'Button2')
    if ($Choice -ne [Windows.Forms.DialogResult]::OK) { return }

    if ((Test-Path -LiteralPath $Tool) -or (Test-Path -LiteralPath $State.launcher)) {
        if (-not (Test-Path -LiteralPath $State.uv -PathType Leaf)) {
            throw 'The uv executable recorded by setup is missing. Reinstall OCR CLI and retry removal.'
        }
        foreach ($Name in @('PD_SUITE_DATA_DIR', 'UV_PYTHON_INSTALL_DIR', 'XDG_CONFIG_HOME', 'HF_HOME')) {
            [Environment]::SetEnvironmentVariable($Name, $State.environment.$Name, 'Process')
        }
        $env:UV_TOOL_DIR = $State.tool_dir
        $env:UV_TOOL_BIN_DIR = Split-Path -Parent $State.launcher
        $env:PATH = (Split-Path -Parent $State.uv) + ';' + $env:PATH
        & $InstallerPath -Uninstall -AppRemovalConfirmed
    }
    if ((Test-Path -LiteralPath $Tool) -or (Test-Path -LiteralPath $State.launcher)) {
        throw 'Windows setup could not verify OCR CLI removal. The uninstall entry was kept.'
    }
    $Backup = @{}
    foreach ($Path in @($InstallerPath, $StatePath, $WorkerPath)) {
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
    $null = [Windows.Forms.MessageBox]::Show('OCR CLI was removed.', 'Uninstall OCR CLI', 'OK', 'Information')
}

$Mutex = [Threading.Mutex]::new($false, 'Local\pdomain-ocr-cli-setup')
$Locked = $false
$Status = 0
try {
    if ($Mode -eq 'Uninstall') { Add-Type -AssemblyName System.Windows.Forms }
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
