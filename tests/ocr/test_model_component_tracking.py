"""Exercise the CLI prefetch entry point with the shared registry."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from importlib import import_module
from importlib.util import find_spec
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import ANY, Mock, call

import huggingface_hub
import pytest
from _fakes import hf_args
from huggingface_hub import constants, file_download
from huggingface_hub.errors import EntryNotFoundError
from pdomain_ops.suite.components import ComponentRegistry
from pdomain_ops.suite.model_components import (
    make_model_file_fetcher,
    preview_cached_models,
    remove_model_entry,
)

from pdomain_ocr_cli._ocr import _hf_models


@pytest.fixture
def hub_download(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[tuple[str, str, str]]:
    cache = tmp_path / "cache"
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(cache))
    monkeypatch.setenv("PD_SUITE_DATA_DIR", str(tmp_path / "suite"))
    monkeypatch.delenv("PDOMAIN_OCR_MODEL_SOURCE", raising=False)
    downloads: list[tuple[str, str, str]] = []

    def download(*, repo_id: str, filename: str, revision: str, cache_dir: Path = cache) -> str:
        downloads.append((repo_id, revision, filename))
        if filename.endswith(".vocab"):
            raise EntryNotFoundError(filename)
        snapshot = (
            Path(cache_dir) / f"models--{repo_id.replace('/', '--')}" / "snapshots" / revision
        )
        file = snapshot / filename
        file.parent.mkdir(parents=True, exist_ok=True)
        if not file.exists():
            _ = file.write_bytes(b"download")
        return str(file)

    monkeypatch.setattr(file_download, "hf_hub_download", download)
    monkeypatch.setattr(huggingface_hub, "hf_hub_download", download)
    return downloads


@pytest.fixture
def model_registry(monkeypatch: pytest.MonkeyPatch) -> tuple[Mock, Mock]:
    """Provide the optional registry API so the CLI contract runs on every lockfile."""
    entry = Mock(side_effect=lambda *args: args)
    track = Mock(side_effect=lambda _app, _source, _entries, download: download())
    registry = ModuleType("pdomain_ops.suite.model_components")
    monkeypatch.setattr(registry, "ModelCacheEntry", entry, raising=False)
    monkeypatch.setattr(registry, "track_model_download", track, raising=False)
    monkeypatch.setitem(sys.modules, registry.__name__, registry)
    return entry, track


@pytest.mark.parametrize("source", ["installer", "runtime"])
def test_layout_prefetch_passes_pinned_files_to_optional_registry(
    source: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    model_registry: tuple[Mock, Mock],
) -> None:
    entry, track = model_registry
    repo, revision = "pdomain/layout", "a" * 40
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(tmp_path))
    monkeypatch.delenv("PDOMAIN_OCR_MODEL_SOURCE", raising=False)
    if source == "installer":
        monkeypatch.setenv("PDOMAIN_OCR_MODEL_SOURCE", source)
    download = Mock(return_value=object())
    monkeypatch.setattr(_hf_models._HF, "prefetch_layout_files", download)

    assert _hf_models.prefetch_layout_files(repo, revision) is download.return_value

    entries = tuple((tmp_path, repo, revision, file) for file in _hf_models.LAYOUT_MODEL_FILES)
    assert entry.call_args_list == [call(*args) for args in entries]
    track.assert_called_once_with("pdomain-ocr-cli", source, entries, ANY)
    download.assert_called_once_with(repo, revision)


def test_layout_prefetch_preserves_sources_registry_cannot_track(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, model_registry: tuple[Mock, Mock]
) -> None:
    entry, track = model_registry
    repo, revision = "/custom/config", "b" * 40
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(tmp_path))
    entry.side_effect = ValueError("untrackable path")
    download = Mock(return_value=object())
    monkeypatch.setattr(_hf_models._HF, "prefetch_layout_files", download)

    assert _hf_models.prefetch_layout_files(repo, revision) is download.return_value

    entry.assert_called_once_with(tmp_path, repo, revision, _hf_models.LAYOUT_MODEL_FILES[0])
    track.assert_not_called()
    download.assert_called_once_with(repo, revision)


def test_optional_registry_requires_a_model_cache_path(
    monkeypatch: pytest.MonkeyPatch, model_registry: tuple[Mock, Mock]
) -> None:
    entry, track = model_registry
    monkeypatch.setattr(constants, "HF_HUB_CACHE", None)
    download = Mock()
    monkeypatch.setattr(_hf_models._HF, "prefetch_layout_files", download)

    with pytest.raises(TypeError, match="model cache path"):
        _ = _hf_models.prefetch_layout_files("pdomain/layout", "c" * 40)

    entry.assert_not_called()
    track.assert_not_called()
    download.assert_not_called()


@pytest.mark.parametrize("stage", ["OCR", "layout"])
@pytest.mark.parametrize("cache_state", ["ready", "missing", "unreadable"])
def test_model_preparation_announces_only_a_cache_miss(
    stage: str,
    cache_state: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    model_registry: tuple[Mock, Mock],
) -> None:
    revision = "a" * 40
    cache = tmp_path / "cache"
    repo = _hf_models.DEFAULT_HF_REPO if stage == "OCR" else "pdomain/layout"
    filenames = (
        (_hf_models.DEFAULT_DET_FILENAME, _hf_models.DEFAULT_RECO_FILENAME)
        if stage == "OCR"
        else _hf_models.LAYOUT_MODEL_FILES
    )
    snapshot = cache / f"models--{repo.replace('/', '--')}" / "snapshots" / revision
    for filename in filenames if cache_state == "ready" else filenames[:-1]:
        path = snapshot / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    monkeypatch.setattr(constants, "HF_HUB_CACHE", str(cache))
    monkeypatch.setenv("PD_SUITE_DATA_DIR", str(tmp_path / "suite"))
    if cache_state == "unreadable":

        def unreadable(*_args: object, **_kwargs: object) -> None:
            raise OSError("cache read failed")

        monkeypatch.setattr(huggingface_hub, "try_to_load_from_cache", unreadable)

    def check_notice() -> None:
        message = capsys.readouterr().out
        assert (f"Downloading missing {stage} model files" in message) == (cache_state == "missing")

    def resolve(**_kwargs: object) -> tuple[Path, Path]:
        check_notice()
        return snapshot / filenames[0], snapshot / filenames[1]

    def prefetch(_repo: str, _revision: str) -> None:
        check_notice()

    if stage == "OCR":
        monkeypatch.setattr(_hf_models, "_resolve_ocr_models_kwargs", resolve)
        _ = _hf_models.resolve_ocr_models(hf_args(model_version=revision))
    else:
        monkeypatch.setattr(_hf_models._HF, "prefetch_layout_files", prefetch)
        _ = _hf_models.prefetch_layout_files(repo, revision)


@pytest.mark.parametrize("missing", ["pdomain_ops.suite.model_components", "filelock"])
def test_prefetch_only_falls_back_for_older_ops(
    monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    def load(name: str) -> object:
        if name == "pdomain_ops.suite.model_components":
            raise ModuleNotFoundError(name=missing)
        return import_module(name)

    def download(**_kwargs: object) -> tuple[Path, Path]:
        return Path("det"), Path("rec")

    monkeypatch.setattr(_hf_models, "importlib", SimpleNamespace(import_module=load))
    monkeypatch.setattr(_hf_models, "_resolve_ocr_models_kwargs", download)
    if missing == "filelock":
        with pytest.raises(ModuleNotFoundError):
            _hf_models.prefetch_default_models(revision="a" * 40, layout_model="none")
    else:
        _hf_models.prefetch_default_models(revision="a" * 40, layout_model="none")


def test_layout_prefetch_tracks_in_runtime_and_falls_back_for_custom_repo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, hub_download: list[tuple[str, str, str]]
) -> None:
    suite = tmp_path / "suite"
    revision = "b" * 40
    calls: list[str] = []

    def download(repo: str, _revision: str) -> None:
        calls.append(repo)

    monkeypatch.setattr(_hf_models._HF, "prefetch_layout_files", download)
    _ = _hf_models.prefetch_layout_files("pdomain/layout", revision)
    _ = _hf_models.prefetch_layout_files("/custom/config", revision)
    assert calls == ["/custom/config"]
    assert hub_download == [
        ("pdomain/layout", revision, name) for name in _hf_models.LAYOUT_MODEL_FILES
    ]
    assert '"source": "runtime"' in (suite / "components.json").read_text()
    monkeypatch.setattr(constants, "HF_HUB_CACHE", None)
    with pytest.raises(TypeError, match="model cache path"):
        _ = _hf_models.prefetch_layout_files("pdomain/layout", revision)


@pytest.mark.parametrize("source", ["installer", "runtime"])
def test_only_new_pinned_files_become_removable_for_either_download_source(
    source: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    hub_download: list[tuple[str, str, str]],
) -> None:
    revision = "a" * 40
    cache = tmp_path / "cache"
    suite = tmp_path / "suite"
    snapshot = cache / "models--pdomain--pdomain-ocr-models" / "snapshots" / revision
    existing = snapshot / _hf_models.DEFAULT_DET_FILENAME
    created = snapshot / _hf_models.DEFAULT_RECO_FILENAME
    existing.parent.mkdir(parents=True)
    _ = existing.write_bytes(b"external")
    if source == "installer":
        monkeypatch.setenv("PDOMAIN_OCR_MODEL_SOURCE", source)
        _hf_models.prefetch_default_models(revision=revision, layout_model="none")
    else:
        assert _hf_models.resolve_ocr_models(hf_args(model_version=revision)) == (existing, created)
    assert (_hf_models.DEFAULT_HF_REPO, revision, _hf_models.DEFAULT_RECO_FILENAME) in hub_download
    record = (suite / "components.json").read_text()
    assert created.name in record
    assert existing.name not in record
    assert created.with_suffix(".arch").name in record
    assert created.with_suffix(".vocab").name not in record
    assert '"installed_by": "pdomain-ocr-cli"' in record
    assert f'"source": "{source}"' in record

    tool = tmp_path / "tools/pdomain-ocr-cli"
    python = tool / "bin/python"
    python.parent.mkdir(parents=True)
    (tool / "uv-receipt.toml").touch()
    _ = python.write_text('#!/bin/sh\nshift\nexec "$TEST_PYTHON" "$@"\n')
    python.chmod(0o755)
    uv = tmp_path / "uv"
    _ = uv.write_text(
        '#!/bin/sh\nif [ "$2" = uninstall ]; then\n'
        '    rm -f "$TEST_TOOL_DIR/pdomain-ocr-cli/uv-receipt.toml"\n'
        'else\n    printf "%s\\n" "$TEST_TOOL_DIR"\nfi\n'
    )
    uv.chmod(0o755)
    worker = Path(__file__).resolve().parents[2] / "installer/macos/setup-worker.sh"

    def run_worker(*args: str, answer: str | None = None) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["sh", str(worker), *args],
            input=answer,
            env={
                **os.environ,
                "HOME": str(tmp_path),
                "UV_UNMANAGED_INSTALL": str(tmp_path),
                "TEST_TOOL_DIR": str(tool.parent),
                "TEST_PYTHON": sys.executable,
                "HF_HUB_CACHE": str(cache),
            },
            text=True,
            capture_output=True,
            check=False,
        )

    result = run_worker("remove-preview")
    assert result.returncode == 0, result.stderr
    assert f"  {created}" in result.stdout
    assert str(existing) not in result.stdout
    assert created.is_file()
    marker = "OCR_SETUP_MODEL_TOKEN "
    (token,) = (
        line.removeprefix(marker) for line in result.stdout.splitlines() if line.startswith(marker)
    )
    sibling = tool.parent / "pdomain-ocr-simple-gui"
    sibling.mkdir()
    assert run_worker("remove", "keep-settings", token).returncode != 0
    assert created.is_file()
    sibling.rmdir()
    assert run_worker("remove", "keep-settings", "0" * 64).returncode != 0
    assert created.is_file()
    terminal_preview = run_worker("terminal-uninstall", "--preview")
    assert terminal_preview.returncode == 0, terminal_preview.stderr
    assert str(created) in terminal_preview.stdout
    assert "OCR_SETUP_MODEL_TOKEN" not in terminal_preview.stdout
    cancellation = run_worker("terminal-uninstall", "--remove-models", answer="no\n")
    assert cancellation.returncode == 0, cancellation.stderr
    assert created.is_file()
    outcome = run_worker("terminal-uninstall", "--remove-models", answer="REMOVE\n")
    assert outcome.returncode == 0, outcome.stderr
    assert not created.exists()
    assert not created.with_suffix(".arch").exists()
    assert existing.read_bytes() == b"external"


@pytest.mark.parametrize("first_app", ["pdomain-ocr-cli", "pdomain-ocr-simple-gui"])
def test_either_app_can_remove_a_claimed_file_after_the_other_releases_it(
    first_app: str, tmp_path: Path, hub_download: list[tuple[str, str, str]]
) -> None:
    cli, gui = "pdomain-ocr-cli", "pdomain-ocr-simple-gui"
    app_after_release = gui if first_app == cli else cli
    repo, revision = _hf_models.DEFAULT_HF_REPO, "a" * 40
    filename = _hf_models.DEFAULT_DET_FILENAME
    cache = tmp_path / "cache"
    file = cache / f"models--{repo.replace('/', '--')}" / "snapshots" / revision / filename
    registry = ComponentRegistry()

    def use_model(app: str) -> None:
        path = (
            _hf_models.resolve_ocr_models(hf_args(model_version=revision))[0]
            if app == cli
            else make_model_file_fetcher(gui, "runtime")(repo, filename, revision)
        )
        assert path == file

    use_model(first_app)
    use_model(app_after_release)
    assert hub_download.count((repo, revision, filename)) == 1
    assert file not in {item.path for item in preview_cached_models(registry, first_app, cache)}
    assert file not in {
        item.path for item in preview_cached_models(registry, app_after_release, cache)
    }
    registry.release(first_app)
    (selection,) = (
        item
        for item in preview_cached_models(registry, app_after_release, cache)
        if item.path == file
    )
    assert remove_model_entry(registry, app_after_release, selection, siblings_safe=lambda: True)
    assert not file.exists()


# setup-worker.sh appends these host dirs to PATH. The test strips them from its copy so a host uv there stays hidden.
_WORKER_FALLBACK_BINS = ":/opt/homebrew/bin:/usr/local/bin"
_WORKER_HOST_TOOLS = ("cat", "chmod", "cp", "dirname", "ln", "mkdir", "mktemp", "rm", "rmdir")


def _host_tools_without_uv(directory: Path) -> Path:
    """Link only the host tools setup-worker.sh needs, so a host uv stays off PATH."""
    directory.mkdir()
    for tool in _WORKER_HOST_TOOLS:
        found = shutil.which(tool)
        assert found, tool
        (directory / tool).symlink_to(found)
    return directory


def test_setup_records_fresh_uv_only_after_staging(tmp_path: Path) -> None:
    if find_spec("pdomain_ops.suite.model_components") is None:
        pytest.skip("shared registry is not available in this environment")
    worker = tmp_path / "setup-worker.sh"
    source = Path(__file__).resolve().parents[2] / "installer/macos/setup-worker.sh"
    script = source.read_text(encoding="utf-8")
    assert script.count(_WORKER_FALLBACK_BINS) == 1
    _ = worker.write_text(script.replace(_WORKER_FALLBACK_BINS, ""), encoding="utf-8")
    _ = (tmp_path / "release-tag").write_text("v0.10.0\n")
    _ = (tmp_path / "install.sh").write_text(
        """#!/bin/sh
set -eu
uv --color never python install --no-bin 3.13
"$TEST_PYTHON" - "$TEST_BASE" "$TEST_PYTHON_ROOT" <<'PY'
import sys
from pathlib import Path
from pdomain_ops.suite.components import ComponentProbe, ComponentRegistry
from pdomain_ops.suite.python_components import ManagedPython
base, root = map(Path, sys.argv[1:])
item = ManagedPython(root, base.parents[1].name, base)
assert ComponentRegistry().record_created(
    "pdomain-ocr-cli", "installer", ComponentProbe("python", item.identity, item.fingerprint), item.fingerprint()
)
PY
"""
    )
    tool_bin = tmp_path / "launchers"
    managed_uv_bin = tmp_path / "uv bin"
    python = tmp_path / "tools/pdomain-ocr-cli/bin/python"
    python.parent.mkdir(parents=True)
    (python.parents[1] / "uv-receipt.toml").touch()
    _ = python.write_text(
        """#!/bin/sh
shift
exec "$TEST_PYTHON" -c 'import os, sys
sys._base_executable = os.environ["TEST_BASE"]
sys.argv = sys.argv[1:]
exec(sys.stdin.read())' "$@"
"""
    )
    python.chmod(0o755)
    tool_bin.mkdir()
    launcher = tool_bin / "pdomain-ocr"
    _ = launcher.write_text('#!/bin/sh\n[ "$1" != --version ] || echo "pdomain-ocr 0.10.0"\n')
    launcher.chmod(0o755)
    fixture_bin = tmp_path / "fixture"
    fixture_bin.mkdir()
    curl = fixture_bin / "curl"
    _ = curl.write_text(
        """#!/bin/sh
cat > "$4" <<'INSTALL'
#!/bin/sh
cat > "$UV_UNMANAGED_INSTALL/uv" <<'UV'
#!/bin/sh
case "$*" in
    'tool dir') printf '%s\\n' "$TEST_TOOLS" ;;
    'tool dir --bin') printf '%s\\n' "$TEST_BIN" ;;
    'python dir') printf '%s\\n' "$TEST_PYTHON_ROOT" ;;
    'python find --no-project --no-python-downloads -- 3.13'|\
    'python find --no-project --no-python-downloads --managed-python -- 3.13')
        [ -x "$TEST_BASE" ] || exit 1
        printf '%s\\n' "$TEST_BASE"
        ;;
    '--color never python install --no-bin 3.13')
        mkdir -p "$(dirname "$TEST_BASE")"
        cp "$TEST_TOOLS/pdomain-ocr-cli/bin/python" "$TEST_BASE"
        printf '%s\\n' 'Installed Python 3.13.14 in 1s' ' + cpython-3.13.14-linux-x86_64-gnu'
        ;;
    'tool uninstall --offline pdomain-ocr-cli')
        tool="$TEST_TOOLS/pdomain-ocr-cli"
        rm -f "$tool/bin/python" "$tool/uv-receipt.toml" "$TEST_BIN/pdomain-ocr"
        rmdir "$tool/bin" "$tool"
        ;;
    "--offline python uninstall --install-dir $TEST_PYTHON_ROOT cpython-3.13.14-linux-x86_64-gnu")
        rm -f "$TEST_BASE"
        rmdir "$(dirname "$TEST_BASE")" "$(dirname "$(dirname "$TEST_BASE")")"
        ;;
    *) exit 2 ;;
esac
UV
chmod 700 "$UV_UNMANAGED_INSTALL/uv"
INSTALL
"""
    )
    curl.chmod(0o755)
    host_tools = _host_tools_without_uv(tmp_path / "host-tools")
    suite = tmp_path / "suite"
    python_root = tmp_path / "managed-python"
    base = python_root / "cpython-3.13.14-linux-x86_64-gnu/bin/python3.13"

    def run_worker(*args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["/bin/sh", str(worker), *args],
            env={
                "PATH": f"{fixture_bin}:{host_tools}",
                "HOME": str(tmp_path),
                "UV_UNMANAGED_INSTALL": str(managed_uv_bin),
                "TEST_TOOLS": str(python.parents[2]),
                "TEST_BIN": str(tool_bin),
                "TEST_PYTHON": sys.executable,
                "TEST_BASE": str(base),
                "TEST_PYTHON_ROOT": str(python_root),
                "PYTHONPATH": os.environ.get("PYTHONPATH", ""),
                "PD_SUITE_DATA_DIR": str(suite),
            },
            capture_output=True,
            text=True,
            check=False,
        )

    result = run_worker("install", "skip", "disabled")
    assert result.returncode == 0, result.stdout + result.stderr
    assert (managed_uv_bin / "uv").is_file()
    assert not list(managed_uv_bin.glob(".ocr-uv.*"))
    record = (suite / "components.json").read_text()
    assert '"installed_by": "pdomain-ocr-cli"' in record
    assert '"kind": "python"' in record
    preview = run_worker("remove-preview")
    assert preview.returncode == 0, preview.stderr
    marker = "OCR_SETUP_UV_TOKEN "
    (token,) = (
        line.removeprefix(marker) for line in preview.stdout.splitlines() if line.startswith(marker)
    )
    python_marker = "OCR_SETUP_PYTHON_TOKEN "
    (python_token,) = (
        line.removeprefix(python_marker)
        for line in preview.stdout.splitlines()
        if line.startswith(python_marker)
    )
    other_tool = python.parents[2] / "unrelated-tool"
    other_tool.mkdir()
    assert run_worker("remove", "keep-settings", "", token).returncode != 0
    assert (managed_uv_bin / "uv").is_file()
    other_tool.rmdir()
    removal = run_worker("remove", "keep-settings", "", token, python_token)
    assert removal.returncode == 0, removal.stderr
    assert not (managed_uv_bin / "uv").exists()
    assert not base.exists()
    assert not (suite / "components.json").exists()
