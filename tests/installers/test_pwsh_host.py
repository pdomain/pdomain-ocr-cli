"""Isolation, exit-code, and stderr-capture tests for ``_pwsh_host``."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from tests.installers._pwsh_host import run_pwsh_file

if TYPE_CHECKING:
    from pathlib import Path


def _run(
    tmp_path: Path,
    name: str,
    body: str,
    *,
    env: dict[str, str] | None = None,
    preload_installer: bool = False,
):
    script = tmp_path / name
    _ = script.write_text(body, encoding="utf-8")
    return run_pwsh_file(script, cwd=tmp_path, env=env, preload_installer=preload_installer)


def test_runspaces_isolate_globals_functions_location_and_definitions(tmp_path: Path) -> None:
    sub = tmp_path / "nested"
    sub.mkdir()
    first = _run(
        tmp_path,
        "pollute.ps1",
        f"""
$global:LeakedVar = 'leaked'
function global:LeakedFn {{ 'leaked' }}
Set-Alias -Scope Global -Name LeakedAlias -Value Get-Date
Push-Location '{sub}'
$Definitions[0] = $null
'polluted'
""",
        preload_installer=True,
    )
    assert first.returncode == 0, first.stderr
    assert first.stdout.strip() == "polluted"

    second = _run(
        tmp_path,
        "verify.ps1",
        """
$HasVar = $null -ne (Get-Variable -Name LeakedVar -Scope Global -ErrorAction SilentlyContinue)
$HasFn = $null -ne (Get-Command -Name LeakedFn -ErrorAction SilentlyContinue)
$HasAlias = $null -ne (Get-Alias -Name LeakedAlias -ErrorAction SilentlyContinue)
$StackDepth = (Get-Location -Stack).Count
$Def0Ok = $null -ne $Definitions[0]
"$HasVar|$HasFn|$HasAlias|$StackDepth|$Def0Ok"
""",
        preload_installer=True,
    )
    assert second.returncode == 0, second.stderr
    assert second.stdout.strip() == "False|False|False|0|True"


def test_native_stderr_over_pipe_capacity_does_not_deadlock_and_is_captured(
    tmp_path: Path,
) -> None:
    result = _run(
        tmp_path,
        "big_stderr.ps1",
        """
sh -c 'head -c 131072 /dev/zero | tr "\\0" "E" >&2; printf "\\nEND_ERR\\n" >&2'
'done'
""",
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "done"
    assert "END_ERR" in result.stderr
    assert len(result.stderr) >= 131072


def test_script_root_stream_order_exit_vs_return_and_case_distinct_env(tmp_path: Path) -> None:
    env = {**os.environ, "PWSH_HOST_CASE_TEST": "upper", "pwsh_host_case_test": "lower"}
    ret_case = _run(
        tmp_path,
        "early_return.ps1",
        """
Write-Host 'first'
'second'
Write-Host 'third'
"$PSScriptRoot|$PSCommandPath"
sh -c 'exit 77'
return
""",
        env=env,
    )
    assert ret_case.returncode == 0, ret_case.stderr
    assert ret_case.stdout.splitlines() == [
        "first",
        "second",
        "third",
        f"{tmp_path}|{tmp_path / 'early_return.ps1'}",
    ]

    exit_case = _run(tmp_path, "explicit_exit.ps1", "exit 7\n")
    assert exit_case.returncode == 7
