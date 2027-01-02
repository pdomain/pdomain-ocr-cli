"""Persistent PowerShell Runspace host for fast isolated installer tests.

Spawning a fresh ``pwsh`` process per test pays ~0.4-2.0s of .NET CLR startup
and script parsing overhead. Keeping one ``pwsh`` process per pytest worker
and executing each test case inside a fresh cloned ``Runspace`` preserves full
PowerShell variable, function, environment, and working-directory isolation
while reducing per-test overhead to ~20-40ms.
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
$InstallerIss.Variables.Add(
    [Management.Automation.Runspaces.SessionStateVariableEntry]::new(
        'Definitions', $Definitions, 'Parsed installer FunctionDefinitionAst nodes'
    )
)

$BaseRs = [Management.Automation.Runspaces.RunspaceFactory]::CreateRunspace($BaseIss)
$BaseRs.Open()
$InstallerRs = [Management.Automation.Runspaces.RunspaceFactory]::CreateRunspace($InstallerIss)
$InstallerRs.Open()

function Sync-Environment([hashtable]$Desired) {
    $Current = [Environment]::GetEnvironmentVariables()
    foreach ($Key in @($Current.Keys)) {
        if (-not $Desired.ContainsKey($Key)) {
            [Environment]::SetEnvironmentVariable($Key, $null)
        }
    }
    foreach ($Entry in $Desired.GetEnumerator()) {
        if ($Current[$Entry.Key] -cne $Entry.Value) {
            [Environment]::SetEnvironmentVariable($Entry.Key, $Entry.Value)
        }
    }
}

$Line = $null
while ($null -ne ($Line = [Console]::In.ReadLine())) {
    if ($Line -eq '') { continue }
    $Req = $Line | ConvertFrom-Json -AsHashtable
    Sync-Environment $Req.env
    [Environment]::CurrentDirectory = $Req.cwd
    $Rs = if ($Req.preload_installer) { $InstallerRs } else { $BaseRs }
    $Ps = [powershell]::Create()
    $Ps.Runspace = $Rs
    $Out = [Collections.Generic.List[string]]::new()
    $Err = [Collections.Generic.List[string]]::new()
    $Rc = 0
    $InvokeOut = $null
    try {
        $null = $Ps.AddScript(
            'param($WorkDir, $ScriptFile)' + "`n" +
            'Set-Location -LiteralPath $WorkDir' + "`n" +
            '$global:LASTEXITCODE = 0' + "`n" +
            '$global:__PWSH_HOST_COMPLETED = $false' + "`n" +
            '& $ScriptFile'
        ).AddArgument($Req.cwd).AddArgument($Req.script_path)
        $InvokeOut = $Ps.Invoke()
    } catch {
        $Rc = 1
        $Ex = $_.Exception
        if ($null -ne $Ex.InnerException) { $Ex = $Ex.InnerException }
        $Err.Add($Ex.Message)
    } finally {
        foreach ($Info in $Ps.Streams.Information) {
            $Out.Add($Info.ToString())
        }
        foreach ($Warn in $Ps.Streams.Warning) {
            $Out.Add('WARNING: ' + $Warn.ToString())
        }
        if ($null -ne $InvokeOut) {
            foreach ($Item in $InvokeOut) {
                if ($null -ne $Item) { $Out.Add($Item.ToString()) }
            }
        }
        foreach ($E in $Ps.Streams.Error) {
            $Err.Add($E.ToString())
        }
        $Completed = $Rs.SessionStateProxy.GetVariable('__PWSH_HOST_COMPLETED')
        $Last = $Rs.SessionStateProxy.GetVariable('LASTEXITCODE')
        if ($Rc -eq 0 -and -not $Completed -and $Last -is [int] -and $Last -ne 0) {
            $Rc = $Last
        }
        $Ps.Dispose()
    }
    $Resp = [pscustomobject]@{
        returncode = $Rc
        stdout = if ($Out.Count -gt 0) { ($Out -join "`n") + "`n" } else { '' }
        stderr = if ($Err.Count -gt 0) { ($Err -join "`n") + "`n" } else { '' }
    } | ConvertTo-Json -Compress
    [IO.File]::WriteAllText($Req.response_path, $Resp, [Text.UTF8Encoding]::new($false))
    [Console]::Out.WriteLine('OK')
    [Console]::Out.Flush()
}
$BaseRs.Close()
$InstallerRs.Close()
"""

_INSTALLER = Path(__file__).resolve().parents[2] / "install.ps1"


class _PwshWorker:
    def __init__(self) -> None:
        self._dir = tempfile.TemporaryDirectory(prefix="pdomain-pwsh-host-")
        self._host_ps1 = Path(self._dir.name) / "host.ps1"
        _ = self._host_ps1.write_text(_HOST_SCRIPT, encoding="utf-8")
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
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        atexit.register(self.close)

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
        wrapped_script = Path(self._dir.name) / "run_case.ps1"
        body = script_path.read_text(encoding="utf-8")
        _ = wrapped_script.write_text(
            body + "\n$global:__PWSH_HOST_COMPLETED = $true\n",
            encoding="utf-8",
        )
        payload = json.dumps(
            {
                "script_path": str(wrapped_script),
                "cwd": str(cwd),
                "env": dict(os.environ if env is None else env),
                "response_path": str(response_path),
                "preload_installer": preload_installer,
            }
        )
        _ = self._proc.stdin.write(payload + "\n")
        self._proc.stdin.flush()
        ack = self._proc.stdout.readline()
        if ack.strip() != "OK":
            stderr = self._proc.stderr.read() if self._proc.stderr is not None else ""
            raise RuntimeError(f"pwsh host failed (ack={ack!r}): {stderr}")
        data = cast(
            "dict[str, object]",
            json.loads(response_path.read_text(encoding="utf-8")),
        )
        return subprocess.CompletedProcess(
            args=["pwsh", "-NoProfile", "-NonInteractive", "-File", str(script_path)],
            returncode=cast("int", data["returncode"]),
            stdout=cast("str", data["stdout"]),
            stderr=cast("str", data["stderr"]),
        )

    def close(self) -> None:
        if self._proc.poll() is None:
            if self._proc.stdin is not None:
                self._proc.stdin.close()
            try:
                _ = self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                _ = self._proc.wait()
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
    if not _WORKER or _WORKER[0]._proc.poll() is not None:
        _WORKER[:] = [_PwshWorker()]
    return _WORKER[0].run(
        script_path,
        cwd=cwd,
        env=env,
        preload_installer=preload_installer,
    )
