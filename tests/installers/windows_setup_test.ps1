$ErrorActionPreference = 'Stop'
$Repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$Installer = Join-Path $Repo 'install.ps1'
$Tokens = $null
$Errors = $null
$Ast = [Management.Automation.Language.Parser]::ParseFile($Installer, [ref]$Tokens, [ref]$Errors)
if ($Errors.Count) { throw ($Errors | Out-String) }
$Resolver = $Ast.Find({
    param($Node)
    $Node -is [Management.Automation.Language.FunctionDefinitionAst] -and
    $Node.Name -eq 'Get-OcrReleaseUrl'
}, $false)
if (-not $Resolver) { throw 'The installer cannot resolve an explicit release tag.' }
. ([scriptblock]::Create($Resolver.Extent.Text))
$Base = 'https://api.github.com/repos/pdomain/pdomain-ocr-cli/releases'
if ((Get-OcrReleaseUrl -Repo 'pdomain/pdomain-ocr-cli') -cne "$Base/latest") {
    throw 'Terminal installs must still resolve the latest release.'
}
if ((Get-OcrReleaseUrl -Repo 'pdomain/pdomain-ocr-cli' -ReleaseTag 'v1.2.3') -cne "$Base/tags/v1.2.3") {
    throw 'Native setup must resolve the release embedded at build time.'
}
$Rejected = $false
try { $null = Get-OcrReleaseUrl -Repo 'pdomain/pdomain-ocr-cli' -ReleaseTag 'v1.2.3/../latest' }
catch { $Rejected = $true }
if (-not $Rejected) { throw 'Release tags must be validated before URL construction.' }
Write-Output 'Windows setup release URL contract passed.'

$Probe = @{ RequestedUrl = $null }
function Invoke-RestMethod {
    param([string]$Uri)
    $Probe.RequestedUrl = $Uri
    return @{ tag_name = 'v9.9.9' }
}
$MismatchRejected = $false
try { & $Installer -ReleaseTag 'v1.2.3' 6>$null }
catch { $MismatchRejected = $_.Exception.Message -match 'Expected release v1\.2\.3 but found v9\.9\.9' }
if (-not $MismatchRejected -or $Probe.RequestedUrl -cne "$Base/tags/v1.2.3") {
    throw 'Native setup must refuse a release response with the wrong tag.'
}

foreach ($Flag in @('RemoveUv', 'RemoveUvCache')) {
    $CleanupRejected = $false
    $Parameters = @{ Uninstall = $true; AppRemovalConfirmed = $true; $Flag = $true }
    try { & $Installer @Parameters }
    catch { $CleanupRejected = $_.Exception.Message -match 'only to default app removal' }
    if (-not $CleanupRejected) { throw "Native app confirmation must not approve $Flag." }
}

foreach ($Name in @('installer/windows/build.ps1', 'scripts/windows_native_acceptance.ps1', 'installer/windows/setup-worker.ps1')) {
    $Path = Join-Path $Repo $Name
    $Ast = [Management.Automation.Language.Parser]::ParseFile($Path, [ref]$Tokens, [ref]$Errors)
    if ($Errors.Count) { throw ($Errors | Out-String) }
}
$PathGuard = $Ast.Find({
    param($Node)
    $Node -is [Management.Automation.Language.FunctionDefinitionAst] -and
    $Node.Name -eq 'Assert-PersistentPath'
}, $false)
if (-not $PathGuard) { throw 'Setup must guard its persistent destinations.' }
. ([scriptblock]::Create($PathGuard.Extent.Text))
foreach ($Path in @('relative-tools', 'C:relative-tools', '\relative-tools')) {
    $Rejected = $false
    try { Assert-PersistentPath -Path $Path -Description 'uv tool path' }
    catch { $Rejected = $_.Exception.Message -match 'absolute Windows path' }
    if (-not $Rejected) { throw "Setup accepted a relative tool destination: $Path" }
}
Write-Output 'Windows setup worker contracts passed.'

$Uninstall = [Management.Automation.Language.Parser]::ParseFile($Installer, [ref]$Tokens, [ref]$Errors).Find({
    param($Node)
    $Node -is [Management.Automation.Language.FunctionDefinitionAst] -and $Node.Name -eq 'Invoke-CliUninstall'
}, $false)
. ([scriptblock]::Create($Uninstall.Extent.Text))

$Root = Join-Path ([IO.Path]::GetTempPath()) ("ocr-native-uninstall-" + [guid]::NewGuid().ToString('N'))
$ToolPath = Join-Path $Root 'pdomain-ocr-cli'
$null = New-Item -ItemType Directory -Path $ToolPath
try {
    Set-Content -LiteralPath (Join-Path $ToolPath 'uv-receipt.toml') -Value 'receipt'
    $Observed = @{ previews = 0; executions = 0; selection = $null; runtime = $null }
    function uv { $global:LASTEXITCODE = 0; return $Root }
    function Get-WindowsSharedCleanupPreview {
        $Observed.previews++
        @{
            uv = @{ token = 'exact-uv' }
            uv_cache = @{ token = 'exact-cache'; paths = @('cache') }
            python = @{ token = 'exact-python' }; python_root = 'root'; python_base = 'base'
        }
    }
    function Get-CliRuntimeCleanupPackage { @{ Version = '14.51'; Architecture = 'X64'; UninstallPath = 'runtime' } }
    function Invoke-UninstallWithClaimRelease {
        param($Tool, $Receipt, $RuntimePackage, $SharedSelection)
        $Observed.executions++
        $Observed.selection = if ($SharedSelection) { ConvertFrom-Json $SharedSelection }
        $Observed.runtime = $RuntimePackage
        return $true
    }
    function Read-Host { throw 'Native confirmation must not require a terminal prompt.' }

    Invoke-CliUninstall -SelectNativeCleanup { @{ Confirmed = $false; RemoveUv = $true; RemoveUvCache = $true } } 6>$null
    if ($Observed.executions -ne 0) { throw 'Native cancellation invoked removal.' }
    Invoke-CliUninstall -SelectNativeCleanup { @{ Confirmed = $true } } 6>$null
    if ($Observed.executions -ne 1 -or $Observed.selection -or $Observed.runtime) {
        throw 'Native default removal must keep optional dependencies.'
    }
    Invoke-CliUninstall -SelectNativeCleanup {
        param($Tool, $Plan, $Runtime)
        if ($Tool -cne $ToolPath -or $Plan.uv.token -cne 'exact-uv' -or
            $Plan.uv_cache.paths[0] -cne 'cache' -or $Runtime.UninstallPath -cne 'runtime') {
            throw 'Native dialog did not receive the verified ownership preview.'
        }
        @{ Confirmed = $true; RemoveUv = $true; RemoveUvCache = $true; RemoveModels = $true; RemoveVcRuntime = $true }
    } 6>$null
    if ($Observed.executions -ne 2 -or $Observed.previews -ne 3 -or
        $Observed.selection.uv -cne 'exact-uv' -or $Observed.selection.uv_cache -cne 'exact-cache' -or $Observed.selection.models -or
        $Observed.selection.python -or $Observed.runtime.UninstallPath -cne 'runtime') {
        throw 'Only selected, eligible ownership proofs may reach removal.'
    }
    $Preview = (Invoke-CliUninstall -Preview 6>&1) -join ' '
    if ($Preview -notmatch 'Microsoft provides the Visual C\+\+ runtime' -or
        $Preview -notmatch 'many Windows apps use it' -or
        $Preview -notmatch 'Windows may ask for administrator permission') {
        throw 'The Visual C++ removal preview must explain the vendor, shared use, and possible elevation.'
    }
} finally {
    Remove-Item -LiteralPath $Root -Recurse -Force
}
Write-Output 'Native ownership selection contracts passed.'

$Ast = [Management.Automation.Language.Parser]::ParseFile($Installer, [ref]$Tokens, [ref]$Errors)
foreach ($Name in @('Select-VcRuntimeRegistration', 'Get-NativeVcRuntimeStatus', 'Initialize-NativeVcRuntime', 'Assert-NativeVcRuntimeReady', 'Test-NativeVcRuntimeRestartPending')) {
    $Function = $Ast.Find({
        param($Node)
        $Node -is [Management.Automation.Language.FunctionDefinitionAst] -and $Node.Name -eq $Name
    }, $false)
    if (-not $Function) { throw "Missing native runtime contract: $Name" }
    . ([scriptblock]::Create($Function.Extent.Text))
}
$Registrations = @(
    @{
        Publisher = 'Microsoft Corporation'; DisplayName = 'Microsoft Visual C++ v14 Redistributable (x64) - 14.52.37029'
        DisplayVersion = '14.52.37029'; PSChildName = '{eb81a023-99e3-483f-b77f-ef8119282732}'
        UninstallString = '"C:\ProgramData\Package Cache\VC_redist.x64.exe" /uninstall'
    }
    @{
        Publisher = 'Microsoft Corporation'; DisplayName = 'Microsoft Visual C++ 2022 X64 Minimum Runtime - 14.52.37029'
        DisplayVersion = '14.52.37029'; PSChildName = '{5eacce81-5f34-4c55-a1ca-a14332692ed4}'
        UninstallString = 'MsiExec.exe /I{5eacce81-5f34-4c55-a1ca-a14332692ed4}'
    }
)
$Detected = @(Select-VcRuntimeRegistration -Entries $Registrations)
if ($Detected.Count -ne 1 -or $Detected[0].PackageId -cne 'eb81a023-99e3-483f-b77f-ef8119282732' -or
    $Detected[0].UninstallPath -cne 'C:\ProgramData\Package Cache\VC_redist.x64.exe') {
    throw 'Detect the v14 redistributable bundle and exclude individual MSI components.'
}
$NewRuntime = @{ PackageId = 'one'; Version = '14.51'; Architecture = 'X64'; UninstallPath = 'runtime' }
$NativeProbe = @{
    adequate = $false; installs = 0; package = $null; outcome = 'installed'
    existing = $null; preparation = $null; boot = 'boot-1'; minimum = [version]'14.42'
}
function Get-NativeVcRuntimeState { $NativeProbe.preparation }
function Save-NativeVcRuntimeState { param($State) $NativeProbe.preparation = $State }
function Get-NativeVcBootId { $NativeProbe.boot }
function Get-NativeVcRuntimeIdentity { 'verified-file-identity' }
function Get-VcRuntimeStatus {
    param([version]$Minimum)
    if ($Minimum -ne $NativeProbe.minimum) { throw 'Setup must check the native runtime floor' }
    @{ Adequate = $NativeProbe.adequate; Installed = $NativeProbe.existing; Missing = @('one', 'two', 'three') }
}
function Get-VcRuntimeRegistration { if ($NativeProbe.package) { $NativeProbe.package } }
function Install-VcRuntime {
    param($WorkDir, [switch]$ReportExisting)
    if (-not $ReportExisting) { throw 'Setup must distinguish an existing runtime' }
    $NativeProbe.installs++
    if ($NativeProbe.outcome -eq 'declined') { throw 'UAC declined' }
    $NativeProbe.package = $NewRuntime
    $NativeProbe.adequate = $true
    return $NativeProbe.outcome
}
$NativeRoot = Join-Path ([IO.Path]::GetTempPath()) ('ocr-runtime-contract-' + [Guid]::NewGuid())
$null = New-Item -ItemType Directory -Path $NativeRoot
try {
    $Blocked = $false
    try { Assert-NativeVcRuntimeReady -Directory $NativeRoot }
    catch { $Blocked = $_.Exception.Message -match 'Install the Visual C\+\+ runtime first' }
    if (-not $Blocked -or $NativeProbe.installs -ne 0) { throw 'Missing runtime must block OCR without installing anything.' }
    $NativeProbe.outcome = 'declined'
    $Declined = $false
    try { Initialize-NativeVcRuntime -Directory $NativeRoot }
    catch { $Declined = $_.Exception.Message -ceq 'UAC declined' }
    if (-not $Declined -or $NativeProbe.preparation) { throw 'A refused runtime must not earn ownership' }
    $NativeProbe.outcome = 'installed'
    if ((Initialize-NativeVcRuntime -Directory $NativeRoot) -ne 0 -or
        $NativeProbe.preparation.Created.PackageId -cne 'one' -or
        $NativeProbe.preparation.Identity -cne 'verified-file-identity') {
        throw 'Setup must retain the proven fresh runtime identity.'
    }
    Assert-NativeVcRuntimeReady -Directory $NativeRoot
    if ((Initialize-NativeVcRuntime -Directory $NativeRoot) -ne 0 -or $NativeProbe.installs -ne 2) {
        throw 'An adequate runtime must be reused.'
    }
    $UpgradeRoot = Join-Path $NativeRoot 'upgrade'
    $null = New-Item -ItemType Directory -Path $UpgradeRoot
    $NativeProbe.existing = [version]'14.40'
    $NativeProbe.adequate = $false
    $NativeProbe.preparation = $null
    if ((Initialize-NativeVcRuntime -Directory $UpgradeRoot) -ne 0 -or $NativeProbe.preparation) {
        throw 'Updating a pre-existing runtime must not earn removal ownership.'
    }
    $RestartRoot = Join-Path $NativeRoot 'restart'
    $null = New-Item -ItemType Directory -Path $RestartRoot
    $NativeProbe.outcome = 'restart-required'
    $NativeProbe.adequate = $false
    if ((Initialize-NativeVcRuntime -Directory $RestartRoot) -ne 3010) {
        throw 'A runtime restart must block native setup.'
    }
    $Blocked = $false
    $ReopenedRoot = Join-Path $NativeRoot 'reopened'
    $null = New-Item -ItemType Directory -Path $ReopenedRoot
    try { Assert-NativeVcRuntimeReady -Directory $ReopenedRoot }
    catch { $Blocked = $_.Exception.Message -match 'Restart Windows' }
    if (-not $Blocked) { throw 'Reopening Setup before restart must still block OCR.' }
    $NativeProbe.boot = 'boot-2'
    Assert-NativeVcRuntimeReady -Directory $ReopenedRoot
    $NativeProbe.minimum = [version]'14.50'
    Set-Content -LiteralPath (Join-Path $ReopenedRoot 'vc-runtime-minimum') -Value '14.50'
    Assert-NativeVcRuntimeReady -Directory $ReopenedRoot
} finally {
    Remove-Item -LiteralPath $NativeRoot -Recurse -Force
}
Write-Output 'Native runtime preflight contracts passed.'

$Worker = Join-Path $Repo 'installer/windows/setup-worker.ps1'
$Ast = [Management.Automation.Language.Parser]::ParseFile($Worker, [ref]$Tokens, [ref]$Errors)
foreach ($Name in @('Get-NativeAppData', 'Get-NativeSettingsRemoval', 'Remove-NativeSettings')) {
    $Function = $Ast.Find({
        param($Node)
        $Node -is [Management.Automation.Language.FunctionDefinitionAst] -and $Node.Name -eq $Name
    }, $false)
    if (-not $Function) { throw "Missing settings cleanup contract: $Name" }
    . ([scriptblock]::Create($Function.Extent.Text))
}
$SettingsRoot = Join-Path ([IO.Path]::GetTempPath()) ('ocr-settings-test-' + [Guid]::NewGuid())
$Settings = Join-Path $SettingsRoot 'pdomain-ocr/update.toml'
$Sibling = Join-Path $SettingsRoot 'pdomain-ocr/keep.txt'
$null = New-Item -ItemType Directory -Path (Split-Path -Parent $Settings)
function Assert-PersistentPath { param($Path, $Description) }
function Assert-NoReparsePoint { param($Path) if ($SettingsGuard.blocked) { throw 'test reparse point' } }
$SettingsGuard = @{ blocked = $false }
$PreviousAppData = $env:APPDATA
$PreviousProfile = $env:USERPROFILE
try {
    $env:APPDATA = $SettingsRoot
    if ((Get-NativeAppData) -cne $SettingsRoot) { throw 'Setup must record the actual APPDATA override.' }
    $env:APPDATA = $null
    $env:USERPROFILE = $SettingsRoot
    if ((Get-NativeAppData) -cne (Join-Path $SettingsRoot 'AppData/Roaming')) {
        throw 'Setup must record the profile fallback when APPDATA is unset.'
    }
    Set-Content -LiteralPath $Settings -Value 'auto_check = false'
    Set-Content -LiteralPath $Sibling -Value 'keep'
    $Preview = Get-NativeSettingsRemoval -AppData $SettingsRoot
    if (-not $Preview -or $Preview.Path -cne $Settings) { throw 'Preview must name the exact update settings file.' }
    Set-Content -LiteralPath $Settings -Value 'auto_check = true'
    if ((Remove-NativeSettings -AppData $SettingsRoot -Expected $Preview) -notmatch '^Kept ' -or
        -not (Test-Path -LiteralPath $Settings)) { throw 'A changed settings file must stay.' }
    $SettingsGuard.blocked = $true
    if (Get-NativeSettingsRemoval -AppData $SettingsRoot) { throw 'Linked settings must be ineligible.' }
    $SettingsGuard.blocked = $false
    $Preview = Get-NativeSettingsRemoval -AppData $SettingsRoot
    if ((Remove-NativeSettings -AppData $SettingsRoot -Expected $Preview) -notmatch '^Removed ' -or
        (Test-Path -LiteralPath $Settings) -or (Get-Content -LiteralPath $Sibling) -cne 'keep') {
        throw 'Settings removal must delete only the verified update settings file.'
    }
} finally {
    $env:APPDATA = $PreviousAppData
    $env:USERPROFILE = $PreviousProfile
    Remove-Item -LiteralPath $SettingsRoot -Recurse -Force
}
Write-Output 'Native settings cleanup contracts passed.'
