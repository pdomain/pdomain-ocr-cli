param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidatePattern('(?-i)\Av[0-9]+\.[0-9]+\.[0-9]+\z')]
    [string]$ReleaseTag,
    [Parameter(Position = 1)]
    [string]$OutputDirectory,
    [string]$CompilerPath,
    [string]$ReferenceDirectory
)

$ErrorActionPreference = 'Stop'
$Repo = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
if (-not $OutputDirectory) {
    $OutputDirectory = Join-Path $Repo 'dist/windows-setup'
}
if (-not $CompilerPath) {
    if (-not $env:WINDIR) {
        throw 'Use Windows or pass -CompilerPath and -ReferenceDirectory to cross-compile.'
    }
    $CompilerPath = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
}
$CompilerPath = (Resolve-Path -LiteralPath $CompilerPath).ProviderPath
if (-not $ReferenceDirectory) {
    $ReferenceDirectory = Split-Path $CompilerPath -Parent
}

$References = @('mscorlib.dll', 'System.dll', 'System.Core.dll', 'System.Drawing.dll', 'System.Windows.Forms.dll') |
    ForEach-Object {
        $Assembly = Join-Path $ReferenceDirectory $_
        '/reference:' + (Resolve-Path -LiteralPath $Assembly).ProviderPath
    }

$OutputDirectory = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDirectory)
$null = New-Item -ItemType Directory -Path $OutputDirectory -Force
$Output = Join-Path $OutputDirectory 'OCR-CLI-Setup.exe'
if (Test-Path -LiteralPath $Output) {
    throw "Choose a fresh build output directory. The installer already exists: $Output"
}

$Stage = Join-Path $OutputDirectory ('setup-build-' + [Guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $Stage
try {
    $TagFile = Join-Path $Stage 'release-tag'
    [IO.File]::WriteAllText($TagFile, $ReleaseTag, [Text.Encoding]::ASCII)
    $InstallScript = Join-Path $Repo 'install.ps1'
    $Worker = Join-Path $PSScriptRoot 'setup-worker.ps1'
    $Icon = Join-Path $PSScriptRoot 'ocr-cli.ico'
    if (-not (Test-Path -LiteralPath $Worker -PathType Leaf)) {
        throw "The setup worker is missing: $Worker"
    }
    $Exe = Join-Path $Stage 'OCR-CLI-Setup.exe'
    $CompileArguments = @(
        '/nologo', '/noconfig', '/nostdlib+', '/langversion:5', '/target:winexe',
        '/platform:x64', '/optimize+', '/warnaserror+', "/out:$Exe",
        "/resource:$InstallScript,install.ps1", "/resource:$Worker,setup-worker.ps1",
        "/resource:$TagFile,release-tag", "/win32icon:$Icon", "/resource:$Icon,ocr-cli.ico",
        (Join-Path $PSScriptRoot 'Setup.cs')
    ) + $References
    if ([IO.Path]::GetExtension($CompilerPath) -eq '.dll') {
        & dotnet $CompilerPath @CompileArguments
    } else {
        & $CompilerPath @CompileArguments
    }
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $Exe -PathType Leaf)) {
        throw "C# compiler did not produce the setup executable (exit code $LASTEXITCODE)."
    }
    [IO.File]::Move($Exe, $Output)
    Write-Output $Output
} finally {
    Remove-Item -LiteralPath $Stage -Recurse -Force
}
