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

$CleanupRejected = $false
try { & $Installer -Uninstall -AppRemovalConfirmed -RemoveUv }
catch { $CleanupRejected = $_.Exception.Message -match 'only to default app removal' }
if (-not $CleanupRejected) { throw 'Native app confirmation must not approve optional cleanup.' }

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
