"""Persistent PowerShell Runspace host for fast isolated installer tests.

Spawning a fresh ``pwsh`` process per test pays ~0.4-2.0s of .NET CLR startup
and script parsing overhead. Keeping one ``pwsh`` process per pytest worker
and creating a fresh ``Runspace`` per test case from pre-parsed
``InitialSessionState`` templates preserves full PowerShell isolation
(globals, functions, aliases, modules, PSDrives, location stack, and
``$Definitions``), exact ``$PSScriptRoot``/``$PSCommandPath``, exact
``exit`` vs ``return`` codes, chronological stream ordering, and native
stderr capture without pipe-buffer deadlocks.
"""

from __future__ import annotations

import atexit
import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Mapping

_HOST_SCRIPT = r"""
param([string]$InstallerPath)
$ErrorActionPreference = 'Stop'

Add-Type -TypeDefinition @"
using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.Globalization;
using System.Management.Automation;
using System.Management.Automation.Host;
using System.Security;
using System.Text;

public sealed class PdomainCaptureRawUI : PSHostRawUserInterface {
    public override ConsoleColor BackgroundColor { get; set; }
    public override Size BufferSize { get { return new Size(4096, 256); } set {} }
    public override Coordinates CursorPosition { get; set; }
    public override int CursorSize { get; set; }
    public override ConsoleColor ForegroundColor { get; set; }
    public override bool KeyAvailable => false;
    public override Size MaxPhysicalWindowSize => new Size(4096, 256);
    public override Size MaxWindowSize => new Size(4096, 256);
    public override Coordinates WindowPosition { get; set; }
    public override Size WindowSize { get { return new Size(4096, 256); } set {} }
    public override string WindowTitle { get; set; } = "";
    public override void FlushInputBuffer() {}
    public override BufferCell[,] GetBufferContents(Rectangle rectangle) => new BufferCell[0, 0];
    public override KeyInfo ReadKey(ReadKeyOptions options) => new KeyInfo();
    public override void ScrollBufferContents(Rectangle source, Coordinates destination, Rectangle clip, BufferCell fill) {}
    public override void SetBufferContents(Coordinates origin, BufferCell[,] contents) {}
    public override void SetBufferContents(Rectangle rectangle, BufferCell fill) {}
}

public sealed class PdomainCaptureHostUI : PSHostUserInterface {
    private readonly PdomainCaptureRawUI _raw = new PdomainCaptureRawUI();
    public readonly StringBuilder Out = new StringBuilder();
    public override PSHostRawUserInterface RawUI => _raw;
    public override string ReadLine() => "";
    public override SecureString ReadLineAsSecureString() => new SecureString();
    public override void Write(string value) { if (value != null) Out.Append(value); }
    public override void Write(ConsoleColor fg, ConsoleColor bg, string value) { if (value != null) Out.Append(value); }
    public override void WriteLine(string value) { if (value != null) Out.Append(value); Out.Append('\n'); }
    public override void WriteLine() { Out.Append('\n'); }
    public override void WriteLine(ConsoleColor fg, ConsoleColor bg, string value) { if (value != null) Out.Append(value); Out.Append('\n'); }
    public override void WriteErrorLine(string value) {}
    public override void WriteDebugLine(string message) {}
    public override void WriteProgress(long sourceId, ProgressRecord record) {}
    public override void WriteVerboseLine(string message) {}
    public override void WriteWarningLine(string message) { Out.Append("WARNING: ").Append(message).Append('\n'); }
    public override Dictionary<string, PSObject> Prompt(string caption, string message, Collection<FieldDescription> descriptions) => new Dictionary<string, PSObject>();
    public override PSCredential PromptForCredential(string caption, string message, string userName, string targetName) => null;
    public override PSCredential PromptForCredential(string caption, string message, string userName, string targetName, PSCredentialTypes allowedCredentialTypes, PSCredentialUIOptions options) => null;
    public override int PromptForChoice(string caption, string message, Collection<ChoiceDescription> choices, int defaultChoice) => defaultChoice;
}

public sealed class PdomainCaptureHost : PSHost {
    private readonly Guid _id = Guid.NewGuid();
    public readonly PdomainCaptureHostUI CaptureUI = new PdomainCaptureHostUI();
    public int? ExitCode { get; private set; }
    public override string Name => "PdomainCaptureHost";
    public override Version Version => new Version(1, 0);
    public override Guid InstanceId => _id;
    public override PSHostUserInterface UI => CaptureUI;
    public override CultureInfo CurrentCulture => CultureInfo.CurrentCulture;
    public override CultureInfo CurrentUICulture => CultureInfo.CurrentUICulture;
    public override void SetShouldExit(int exitCode) { ExitCode = exitCode; }
    public override void EnterNestedPrompt() {}
    public override void ExitNestedPrompt() {}
    public override void NotifyBeginApplication() {}
    public override void NotifyEndApplication() {}
}
"@

$BaseIss = [Management.Automation.Runspaces.InitialSessionState]::CreateDefault()
$InstallerIss = [Management.Automation.Runspaces.InitialSessionState]::CreateDefault()
$InstallerAst = [Management.Automation.Language.Parser]::ParseFile(
    $InstallerPath, [ref]$null, [ref]$null
)
$Definitions = @($InstallerAst.FindAll({
    param($Node)
    $Node -is [Management.Automation.Language.FunctionDefinitionAst]
}, $false))
foreach ($Definition in $Definitions) {
    $Body = $Definition.Body.Extent.Text
    if ($Body.StartsWith('{') -and $Body.EndsWith('}')) {
        $Body = $Body.Substring(1, $Body.Length - 2)
    }
    $InstallerIss.Commands.Add(
        [Management.Automation.Runspaces.SessionStateFunctionEntry]::new(
            $Definition.Name, $Body
        )
    )
}

function Sync-Environment([object[]]$Pairs) {
    $Desired = [Collections.Generic.Dictionary[string, string]]::new([StringComparer]::Ordinal)
    foreach ($Pair in $Pairs) {
        $Desired[[string]$Pair[0]] = [string]$Pair[1]
    }
    $Current = [Environment]::GetEnvironmentVariables()
    foreach ($Key in @($Current.Keys)) {
        if (-not $Desired.ContainsKey([string]$Key)) {
            [Environment]::SetEnvironmentVariable([string]$Key, $null)
        }
    }
    foreach ($Entry in $Desired.GetEnumerator()) {
        if ([Environment]::GetEnvironmentVariable($Entry.Key) -cne $Entry.Value) {
            [Environment]::SetEnvironmentVariable($Entry.Key, $Entry.Value)
        }
    }
}

$Line = $null
while ($null -ne ($Line = [Console]::In.ReadLine())) {
    if ($Line -eq '') { continue }
    $Req = $Line | ConvertFrom-Json
    Sync-Environment $Req.env
    [Environment]::CurrentDirectory = $Req.cwd

    $CaptureHost = [PdomainCaptureHost]::new()
    $Iss = if ($Req.preload_installer) { $InstallerIss.Clone() } else { $BaseIss.Clone() }
    if ($Req.preload_installer) {
        $Iss.Variables.Add(
            [Management.Automation.Runspaces.SessionStateVariableEntry]::new(
                'Definitions', $Definitions.Clone(), 'Parsed installer FunctionDefinitionAst nodes'
            )
        )
    }

    $Rs = [Management.Automation.Runspaces.RunspaceFactory]::CreateRunspace($CaptureHost, $Iss)
    $Rs.Open()
    $Err = [Collections.Generic.List[string]]::new()
    $Rc = 0
    try {
        $Tokens = $null
        $ParseErrors = $null
        $Ast = [Management.Automation.Language.Parser]::ParseFile(
            $Req.script_path, [ref]$Tokens, [ref]$ParseErrors
        )
        if ($ParseErrors -and $ParseErrors.Count -gt 0) {
            $Rc = 1
            foreach ($Pe in $ParseErrors) { $Err.Add($Pe.ToString()) }
        } else {
            $SetupPs = [powershell]::Create()
            $SetupPs.Runspace = $Rs
            try {
                $null = $SetupPs.AddCommand('Set-Location').AddParameter('LiteralPath', $Req.cwd)
                $null = $SetupPs.Invoke()
            } finally {
                $SetupPs.Dispose()
            }
            $Sb = $Ast.GetScriptBlock()
            $Ps = [powershell]::Create()
            $Ps.Runspace = $Rs
            try {
                $null = $Ps.AddScript('. $args[0]').AddArgument($Sb).AddCommand('Out-Default')
                $null = $Ps.Invoke()
            } catch {
                $Rc = 1
                $Ex = $_.Exception
                if ($null -ne $Ex.InnerException) { $Ex = $Ex.InnerException }
                $Err.Add($Ex.Message)
            } finally {
                if ($null -ne $CaptureHost.ExitCode) {
                    $Rc = $CaptureHost.ExitCode
                }
                foreach ($E in $Ps.Streams.Error) {
                    $Err.Add($E.ToString())
                }
                $Ps.Dispose()
            }
        }
    } finally {
        $Rs.Close()
        $Rs.Dispose()
    }
    [Console]::Error.Flush()
    $Resp = [pscustomobject]@{
        returncode = $Rc
        stdout = $CaptureHost.CaptureUI.Out.ToString()
        stderr = if ($Err.Count -gt 0) { ($Err -join "`n") + "`n" } else { '' }
    } | ConvertTo-Json -Compress
    [IO.File]::WriteAllText($Req.response_path, $Resp, [Text.UTF8Encoding]::new($false))
    [Console]::Out.WriteLine('OK')
    [Console]::Out.Flush()
}
"""

_INSTALLER = Path(__file__).resolve().parents[2] / "install.ps1"


class _PwshWorker:
    def __init__(self) -> None:
        self._closed = False
        self._dir = tempfile.TemporaryDirectory(prefix="pdomain-pwsh-host-")
        self._host_ps1 = Path(self._dir.name) / "host.ps1"
        _ = self._host_ps1.write_text(_HOST_SCRIPT, encoding="utf-8")
        self._stderr_path = Path(self._dir.name) / "native_stderr.log"
        # O_APPEND ensures that truncating to 0 between cases resets the child's
        # next native stderr write to offset 0 without pipe-buffer deadlocks.
        self._stderr_file = self._stderr_path.open("ab")
        self._proc = subprocess.Popen(
            [
                "pwsh",
                "-NoProfile",
                "-NonInteractive",
                "-File",
                str(self._host_ps1),
                str(_INSTALLER),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self._stderr_file,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        _ = atexit.register(self.close)

    def run(
        self,
        script_path: Path,
        *,
        cwd: Path,
        env: Mapping[str, str] | None = None,
        preload_installer: bool = False,
    ) -> subprocess.CompletedProcess[str]:
        if self._proc.poll() is not None:
            raise RuntimeError("pwsh host exited unexpectedly")
        assert self._proc.stdin is not None
        assert self._proc.stdout is not None
        response_path = Path(self._dir.name) / "response.json"
        if response_path.exists():
            response_path.unlink()
        os.ftruncate(self._stderr_file.fileno(), 0)
        env_map = os.environ if env is None else env
        payload = json.dumps(
            {
                "script_path": str(script_path),
                "cwd": str(cwd),
                "env": [[k, v] for k, v in env_map.items()],
                "response_path": str(response_path),
                "preload_installer": preload_installer,
            }
        )
        _ = self._proc.stdin.write(payload + "\n")
        self._proc.stdin.flush()
        ack = self._proc.stdout.readline()
        native_stderr = self._stderr_path.read_text(encoding="utf-8", errors="replace")
        os.ftruncate(self._stderr_file.fileno(), 0)
        if ack.strip() != "OK":
            raise RuntimeError(f"pwsh host failed (ack={ack!r}): {native_stderr}")
        data = cast(
            "dict[str, object]",
            json.loads(response_path.read_text(encoding="utf-8")),
        )
        ps_stderr = cast("str", data["stderr"])
        combined_stderr = (
            f"{native_stderr}{ps_stderr}"
            if not native_stderr or native_stderr.endswith("\n") or not ps_stderr
            else f"{native_stderr}\n{ps_stderr}"
        )
        return subprocess.CompletedProcess(
            args=["pwsh", "-NoProfile", "-NonInteractive", "-File", str(script_path)],
            returncode=cast("int", data["returncode"]),
            stdout=cast("str", data["stdout"]),
            stderr=combined_stderr,
        )

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        atexit.unregister(self.close)
        if self._proc.stdin is not None:
            self._proc.stdin.close()
        if self._proc.poll() is None:
            try:
                _ = self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                _ = self._proc.wait()
        if self._proc.stdout is not None:
            self._proc.stdout.close()
        self._stderr_file.close()
        self._dir.cleanup()


_WORKER: list[_PwshWorker] = []


def run_pwsh_file(
    script_path: Path,
    *,
    cwd: Path,
    env: Mapping[str, str] | None = None,
    preload_installer: bool = False,
) -> subprocess.CompletedProcess[str]:
    """Run ``script_path`` inside a fresh isolated PowerShell Runspace."""
    if _WORKER and _WORKER[0]._proc.poll() is not None:
        _WORKER[0].close()
        _WORKER.clear()
    if not _WORKER:
        _WORKER.append(_PwshWorker())
    return _WORKER[0].run(
        script_path,
        cwd=cwd,
        env=env,
        preload_installer=preload_installer,
    )
