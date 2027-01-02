"""Contract tests for ``scripts/release-common.sh`` build-before-push ordering."""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[2]
_RELEASE_COMMON = _REPO / "scripts/release-common.sh"

pytestmark = pytest.mark.skipif(os.name != "posix", reason="release-common.sh uses Bash")


def _git(cwd: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        env=env,
        text=True,
        capture_output=True,
        check=True,
        timeout=20,
    )


@pytest.fixture
def release_repo(tmp_path: Path) -> tuple[Path, Path, Path, dict[str, str]]:
    if any(shutil.which(tool) is None for tool in ("bash", "git")):
        pytest.skip("release-common.sh requires Bash and Git")

    origin = tmp_path / "origin.git"
    work = tmp_path / "work"
    bin_dir = tmp_path / "bin"
    gh_log = tmp_path / "gh.log"
    bin_dir.mkdir()

    gh = bin_dir / "gh"
    _ = gh.write_text(
        f'#!/bin/sh\nprintf "%s\\n" "$@" >> "{gh_log}"\n',
        encoding="utf-8",
    )
    gh.chmod(0o755)

    env = {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', os.defpath)}",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Fixture",
        "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
        "GIT_COMMITTER_NAME": "Fixture",
        "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
    }

    _ = _git(tmp_path, env, "init", "--bare", "--initial-branch=master", str(origin))
    work.mkdir()
    _ = _git(work, env, "init", "--initial-branch=master")
    _ = _git(work, env, "remote", "add", "origin", str(origin))
    (work / "scripts").mkdir()
    _ = shutil.copy2(_RELEASE_COMMON, work / "scripts/release-common.sh")
    _ = (work / "README.md").write_text("fixture\n", encoding="utf-8")
    _ = _git(work, env, "add", "README.md", "scripts/release-common.sh")
    _ = _git(work, env, "commit", "-qm", "Initial commit")
    _ = _git(work, env, "push", "-qu", "origin", "master")

    return work, origin, gh_log, env


def _run_release(
    work: Path, env: dict[str, str], **extra_env: str
) -> subprocess.CompletedProcess[str]:
    run_env = {
        **env,
        "RELEASE_PREFLIGHT": "true",
        "RELEASE_REPO": "pdomain/fixture",
        **extra_env,
    }
    return subprocess.run(
        [
            "bash",
            "-eu",
            "-c",
            ". ./scripts/release-common.sh && pdomain_release_main",
        ],
        cwd=work,
        env=run_env,
        text=True,
        capture_output=True,
        check=False,
        timeout=20,
    )


def test_failed_build_leaves_no_remote_or_local_tag_and_allows_retry(
    release_repo: tuple[Path, Path, Path, dict[str, str]],
) -> None:
    work, origin, gh_log, env = release_repo

    failed = _run_release(work, env, BUMP="minor", RELEASE_BUILD="false")
    assert failed.returncode == 1
    assert "Deleted local tag v0.1.0; nothing was pushed to origin." in failed.stderr
    assert _git(work, env, "ls-remote", "--tags", str(origin)).stdout.strip() == ""
    assert _git(work, env, "tag", "--list").stdout.strip() == ""
    assert not gh_log.exists()

    # Re-running after fixing the build computes the same v0.1.0 tag, sees it
    # locally during the build (for hatch-vcs), has not pushed it yet during the
    # build, and publishes both the tag and artifact once the build succeeds.
    build_cmd = (
        'test "$(git describe --exact-match --tags)" = "v0.1.0" && '
        'test -z "$(git ls-remote --tags origin)" && '
        'mkdir -p dist && printf "wheel" > dist/fixture-0.1.0-py3-none-any.whl'
    )
    succeeded = _run_release(work, env, BUMP="minor", RELEASE_BUILD=build_cmd)
    assert succeeded.returncode == 0, succeeded.stdout + succeeded.stderr
    assert "refs/tags/v0.1.0" in _git(work, env, "ls-remote", "--tags", str(origin)).stdout
    assert _git(work, env, "tag", "--list").stdout.splitlines() == ["v0.1.0"]
    assert gh_log.read_text(encoding="utf-8").splitlines() == [
        "release",
        "create",
        "v0.1.0",
        "dist/fixture-0.1.0-py3-none-any.whl",
        "--generate-notes",
        "--verify-tag",
    ]


def test_skip_push_keeps_tag_local_without_building_or_releasing(
    release_repo: tuple[Path, Path, Path, dict[str, str]],
) -> None:
    work, origin, gh_log, env = release_repo

    result = _run_release(work, env, BUMP="patch", SKIP_PUSH="1", RELEASE_BUILD="false")
    assert result.returncode == 0, result.stdout + result.stderr
    assert _git(work, env, "tag", "--list").stdout.splitlines() == ["v0.0.1"]
    assert _git(work, env, "ls-remote", "--tags", str(origin)).stdout.strip() == ""
    assert not gh_log.exists()
