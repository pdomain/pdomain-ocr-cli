"""Exercise both local OCR launcher recipes in a linked Git worktree."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[1]
_VENV_NAME = "shared env"
_ALIAS_WARNING = "warning: 'run-local' is deprecated; use 'local-run'"

pytestmark = pytest.mark.skipif(os.name != "posix", reason="local-run uses Bash")


@pytest.fixture
def local_checkout(tmp_path: Path) -> tuple[Path, Path, dict[str, str]]:
    if any(shutil.which(tool) is None for tool in ("bash", "git", "just")):
        pytest.skip("local-run requires Bash, Git, and Just")

    (tmp_path / ".nobackup").touch()
    canonical = tmp_path / "canonical"
    worktree = tmp_path / "linked checkout"
    venv = canonical / _VENV_NAME
    venv.mkdir(parents=True)
    (venv / ".pdomain-local-mode").touch()
    (canonical / "scripts").mkdir()
    for filename in ("justfile", "scripts/local-run.sh"):
        _ = shutil.copy2(_REPO / filename, canonical / filename)

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    uv = bin_dir / "uv"
    _ = uv.write_text(
        r"""#!/bin/sh
printf '%s\n' "$PWD" "$VIRTUAL_ENV" "$@" > "$TEST_UV_CALL"
printf '%s\n' 'uv stub ran'
exit "${TEST_UV_EXIT:-0}"
""",
        encoding="utf-8",
    )
    uv.chmod(0o755)
    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', os.defpath)}",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "UV_PROJECT_ENVIRONMENT": _VENV_NAME,
        "TEST_UV_CALL": str(tmp_path / "uv-call"),
    }

    def git(*args: str) -> None:
        _ = subprocess.run(
            ["git", *args], cwd=canonical, env=env, capture_output=True, check=True, timeout=20
        )

    git("init", "--quiet", "--template=")
    git("add", "justfile", "scripts/local-run.sh")
    git(
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "-qm",
        "Set up local-run fixture",
    )
    git("worktree", "add", "--quiet", "--detach", str(worktree))
    return worktree.resolve(), venv.resolve(), env


def _run(
    worktree: Path, env: dict[str, str], recipe: str, *args: str
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["just", "--", recipe, *args],
        cwd=worktree,
        env=env,
        text=True,
        capture_output=True,
        check=False,
        timeout=20,
    )


@pytest.mark.parametrize("recipe", ["local-run", "run-local"])
@pytest.mark.parametrize("ai", [False, True])
def test_local_run_forwards_arguments(
    local_checkout: tuple[Path, Path, dict[str, str]], recipe: str, *, ai: bool
) -> None:
    worktree, venv, env = local_checkout
    if ai:
        env["AI"] = "1"
    args = ("page scan.png", "--save-json", "-o", "out dir")
    result = _run(worktree, env, recipe, *args)

    assert result.returncode == 0, result.stdout + result.stderr
    assert Path(env["TEST_UV_CALL"]).read_text(encoding="utf-8").splitlines() == [
        str(worktree),
        str(venv),
        "run",
        "--active",
        "--no-sync",
        "python",
        "-m",
        "pdomain_ocr_cli.ocr_to_txt",
        *args,
    ]
    output = (
        (worktree / ".ci-ai.log").read_text(encoding="utf-8")
        if ai
        else result.stdout + result.stderr
    )
    assert "uv stub ran" in output
    assert (_ALIAS_WARNING in output) == (recipe == "run-local")
    if ai:
        assert result.stdout.startswith(f"PASS: {recipe} ")


def test_local_run_requires_canonical_marker(
    local_checkout: tuple[Path, Path, dict[str, str]],
) -> None:
    worktree, venv, env = local_checkout
    (venv / ".pdomain-local-mode").unlink()
    (worktree / _VENV_NAME).mkdir()
    (worktree / _VENV_NAME / ".pdomain-local-mode").touch()

    result = _run(worktree, env, "local-run")

    assert result.returncode == 1
    assert "not in local-dev mode" in result.stderr
    assert not Path(env["TEST_UV_CALL"]).exists()


def test_run_local_propagates_failure_in_ai_mode(
    local_checkout: tuple[Path, Path, dict[str, str]],
) -> None:
    worktree, _, env = local_checkout
    env.update(AI="1", TEST_UV_EXIT="23")

    result = _run(worktree, env, "run-local")

    assert result.returncode == 23
    assert "FAIL: run-local (exit 23)" in result.stdout
