"""CLI model resolution and runtime startup tests."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest

from pdomain_ocr_cli import ocr_to_txt
from pdomain_ocr_cli._ocr import _hf_models, _runtime

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from pdomain_ocr_cli._cli_args import ParsedCliArgs


def test_main_ocr_runtime_import_error_exits_clean(
    mock_heavy_deps, monkeypatch, run_main, single_image, capsys
):
    mock_heavy_deps()
    img, _ = single_image

    def import_boom(det, reco):
        raise ImportError("pdomain_ops.gpu import failed")

    monkeypatch.setattr(_runtime, "create_runtime_session", import_boom)

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            str(img),
        )
    assert exc_info.value.code == 1
    err = capsys.readouterr().err
    assert "could not import OCR runtime" in err
    assert "pdomain_ops.gpu import failed" in err


def test_main_predictor_returns_none_exits(
    mock_heavy_deps, monkeypatch, run_main, single_image, capsys
):
    mock_heavy_deps()
    img, _ = single_image
    monkeypatch.setattr(
        _runtime,
        "create_runtime_session",
        lambda det, reco: (_ for _ in ()).throw(RuntimeError("failed to load models.")),
    )

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            str(img),
        )
    assert exc_info.value.code == 1
    err = capsys.readouterr().err
    assert "failed to load models" in err


def test_main_model_resolution_error_exits_clean(
    mock_heavy_deps, monkeypatch, run_main, single_image, capsys
):
    mock_heavy_deps()
    img, _ = single_image

    def fail_model_resolution(args):
        raise RuntimeError("model repo unavailable")

    monkeypatch.setattr(_hf_models, "resolve_ocr_models", fail_model_resolution)

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            str(img),
        )

    assert exc_info.value.code == 1
    err = capsys.readouterr().err
    assert "ERROR resolving OCR model files" in err
    assert "model repo unavailable" in err


def test_main_model_resolution_system_exit_is_preserved(
    mock_heavy_deps, monkeypatch, run_main, single_image
):
    mock_heavy_deps()
    img, _ = single_image

    def exit_model_resolution(args):
        raise SystemExit(7)

    monkeypatch.setattr(_hf_models, "resolve_ocr_models", exit_model_resolution)

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            str(img),
        )

    assert exc_info.value.code == 7


def test_main_layout_prefetch_error_exits_clean(
    mock_heavy_deps, monkeypatch, run_main, single_image, capsys
):
    mock_heavy_deps()
    img, _ = single_image

    def fail_prefetch(repo, revision):
        raise RuntimeError("layout repo unavailable")

    monkeypatch.setattr(_hf_models, "prefetch_layout_files", fail_prefetch)

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "pp-doclayout-plus-l",
            str(img),
        )

    assert exc_info.value.code == 1
    err = capsys.readouterr().err
    assert "ERROR resolving layout model files" in err
    assert "layout repo unavailable" in err


@pytest.mark.parametrize("backend", ["none", "contour"])
@pytest.mark.parametrize("source_option", ["--local-layout-dir", "--hf-layout-repo"])
def test_main_layout_source_requires_pp_doclayout_before_startup(
    backend: str,
    source_option: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    run_main: Callable[..., None],
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.chdir(tmp_path)
    source = str(tmp_path) if source_option == "--local-layout-dir" else "owner/model"
    resolve_ocr = MagicMock()
    prefetch = MagicMock()
    pick_device = MagicMock()
    monkeypatch.setattr(_hf_models, "resolve_ocr_models", resolve_ocr)
    monkeypatch.setattr(_hf_models, "prefetch_layout_files", prefetch)
    monkeypatch.setattr(_runtime, "detect_torch_device", pick_device)

    with pytest.raises(SystemExit) as exc:
        run_main("--layout-backend", backend, source_option, source, "page.png")

    assert exc.value.code == 2
    assert (
        f"{source_option} requires --layout-backend pp-doclayout-plus-l" in capsys.readouterr().err
    )
    resolve_ocr.assert_not_called()
    prefetch.assert_not_called()
    pick_device.assert_not_called()


def test_main_disappeared_layout_directory_reports_local_error(
    mock_heavy_deps: Callable[..., object],
    monkeypatch: pytest.MonkeyPatch,
    run_main: Callable[..., None],
    single_image: tuple[Path, Path],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    resolve_layout_source = _hf_models.resolve_layout_source
    mock_heavy_deps()
    monkeypatch.setattr(_hf_models, "resolve_layout_source", resolve_layout_source)
    image, out_dir = single_image
    checkpoints = tmp_path / "weights"
    checkpoints.mkdir()
    parse_args = ocr_to_txt.parse_args

    def parse_and_remove_layout_directory() -> ParsedCliArgs:
        args = parse_args()
        checkpoints.rmdir()
        return args

    prefetch = MagicMock()
    pick_device = MagicMock()
    monkeypatch.setattr(ocr_to_txt, "parse_args", parse_and_remove_layout_directory)
    monkeypatch.setattr(_hf_models, "prefetch_layout_files", prefetch)
    monkeypatch.setattr(_runtime, "detect_torch_device", pick_device)

    with pytest.raises(SystemExit) as exc:
        run_main(
            "--no-auto-update-check",
            "--local-layout-dir",
            str(checkpoints),
            "-o",
            str(out_dir),
            str(image),
        )

    assert exc.value.code == 1
    error = capsys.readouterr().err
    assert "local layout directory" in error
    assert str(checkpoints) in error
    assert "connection" not in error
    prefetch.assert_not_called()
    pick_device.assert_not_called()


def test_main_layout_resolution_system_exit_is_preserved(
    mock_heavy_deps, monkeypatch, run_main, single_image
):
    mock_heavy_deps()
    img, _ = single_image

    def exit_layout_resolution(args):
        raise SystemExit(9)

    monkeypatch.setattr(_hf_models, "resolve_layout_source", exit_layout_resolution)

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "pp-doclayout-plus-l",
            str(img),
        )

    assert exc_info.value.code == 9


@pytest.mark.parametrize("exc_cls", [ImportError, ValueError])
def test_main_layout_load_error_exits(
    mock_heavy_deps, monkeypatch, run_main, single_image, capsys, exc_cls
):
    mock_heavy_deps()
    img, _ = single_image

    def fail(args, device):
        raise exc_cls("layout backend missing")

    monkeypatch.setattr(_runtime, "load_layout_detector", fail)

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "pp-doclayout-plus-l",
            str(img),
        )
    assert exc_info.value.code == 1
    err = capsys.readouterr().err
    assert "layout backend missing" in err


def test_main_layout_enabled_with_local_checkpoint_skips_prefetch(
    mock_heavy_deps, monkeypatch, run_main, single_image
):
    """When ``resolve_layout_source`` returns ``(None, None, descriptor)``,
    the ``prefetch_layout_files`` call must be skipped — covers the False
    branch of the ``if layout_repo is not None`` gate.
    """
    mock_heavy_deps()
    img, out = single_image

    monkeypatch.setattr(
        _hf_models,
        "resolve_layout_source",
        lambda args: (None, None, "local-checkpoint.pt"),
    )
    prefetch_calls: list = []
    monkeypatch.setattr(
        _hf_models,
        "prefetch_layout_files",
        lambda repo, rev: prefetch_calls.append((repo, rev)),
    )

    run_main(
        "--no-auto-update-check",
        "--layout-backend",
        "pp-doclayout-plus-l",
        "-o",
        str(out),
        str(img),
    )

    assert prefetch_calls == []  # skipped because layout_repo was None
    assert (out / "page.txt").exists()


def test_main_layout_enabled_loads_detector(mock_heavy_deps, monkeypatch, run_main, single_image):
    """With layout enabled, load_layout_detector should be called and `detect` runs per page."""
    mock_heavy_deps()
    img, out = single_image

    fake_layout = SimpleNamespace(regions=[], inference_ms=5)
    fake_detector = MagicMock(detect=MagicMock(return_value=fake_layout))
    load_calls: list = []

    def fake_load_layout(args, device):
        load_calls.append((args.layout_model, device))
        return fake_detector

    monkeypatch.setattr(_runtime, "load_layout_detector", fake_load_layout)

    run_main(
        "--no-auto-update-check",
        "--layout-backend",
        "pp-doclayout-plus-l",
        "-o",
        str(out),
        str(img),
    )

    assert load_calls == [("pp-doclayout-plus-l", "cpu")]
    assert fake_detector.detect.called
    assert (out / "page.txt").exists()
