"""CLI illustration extraction and crop-write tests."""

from __future__ import annotations

from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest
from _fakes import FakePage

from pdomain_ocr_cli._ocr import _runtime

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


def test_main_extract_illustrations_imencode_returns_false_no_tmp_swallows_unlink(
    mock_heavy_deps, monkeypatch, run_main, single_image, capsys
):
    """``cv2.imencode`` returns False without bytes:
    the defensive cleanup must swallow ``FileNotFoundError`` and warn
    rather than crashing the batch.
    """
    mock_heavy_deps()
    img, out = single_image

    fake_layout = MagicMock()
    fake_layout.detect = MagicMock(
        return_value=SimpleNamespace(
            regions=[SimpleNamespace(L=0, R=10, T=0, B=10, type="figure", confidence=0.99)],
            inference_ms=1,
        )
    )
    monkeypatch.setattr(_runtime, "load_layout_detector", lambda args, device: fake_layout)

    fake_cv2 = MagicMock()
    fake_cv2.imencode = MagicMock(return_value=(False, b""))
    monkeypatch.setattr(_runtime, "load_illustration_deps", lambda: (fake_cv2, {"figure"}))

    run_main(
        "--no-auto-update-check",
        "--layout-backend",
        "pp-doclayout-plus-l",
        "--extract-illustrations",
        "-o",
        str(out),
        str(img),
    )
    assert (out / "page.txt").exists()
    assert not (out / "i_page_01.jpg").exists()
    assert "cv2.imencode failed" in capsys.readouterr().err


def test_main_extract_illustrations_crop_atomic_write_failure_skips_and_cleans_tmp(
    mock_heavy_deps, monkeypatch, run_main, single_image, capsys
):
    """When staging a crop for the page's output transaction fails, the
    transaction must clean up any sibling temp it created, emit an error,
    and leave no orphaned crop or ``.txt`` behind — the whole page's
    artifact set (json/crops/``.txt``) is promoted together, so a crop
    failure must not leave a partial page on disk.
    (B18 atomic-write invariant for illustration crops; issue #22.)
    """
    mock_heavy_deps()
    img, out = single_image

    fake_layout = MagicMock()
    fake_layout.detect = MagicMock(
        return_value=SimpleNamespace(
            regions=[SimpleNamespace(L=0, R=10, T=0, B=10, type="figure", confidence=0.99)],
            inference_ms=1,
        )
    )
    monkeypatch.setattr(_runtime, "load_layout_detector", lambda args, device: fake_layout)

    fake_cv2 = MagicMock()
    fake_cv2.imencode = MagicMock(return_value=(True, b"\x00"))
    monkeypatch.setattr(_runtime, "load_illustration_deps", lambda: (fake_cv2, {"figure"}))

    def boom_write(fd, data):
        raise OSError("disk full")

    monkeypatch.setattr("pdomain_ocr_cli._ocr._artifacts.os.write", boom_write)

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "pp-doclayout-plus-l",
            "--extract-illustrations",
            "-o",
            str(out),
            str(img),
        )

    assert exc_info.value.code == 1
    assert not (out / "page.txt").exists()
    # The crop did not land, and no sibling temp/stage/backup file leaked.
    assert not (out / "i_page_01.jpg").exists()
    assert list(out.iterdir()) == []
    err = capsys.readouterr().err
    assert "disk full" in err


def test_main_extract_illustrations_loads_cv2_deps(
    mock_heavy_deps, monkeypatch, run_main, single_image
):
    """``--extract-illustrations`` triggers load_illustration_deps + a layout detector."""
    mock_heavy_deps()
    img, out = single_image

    fake_layout = SimpleNamespace(regions=[], inference_ms=1)
    monkeypatch.setattr(
        _runtime,
        "load_layout_detector",
        lambda args, device: MagicMock(detect=MagicMock(return_value=fake_layout)),
    )

    load_illustration_deps = MagicMock(return_value=(MagicMock(), {"figure"}))
    monkeypatch.setattr(_runtime, "load_illustration_deps", load_illustration_deps)

    run_main(
        "--no-auto-update-check",
        "--layout-backend",
        "pp-doclayout-plus-l",
        "--extract-illustrations",
        "-o",
        str(out),
        str(img),
    )

    load_illustration_deps.assert_called_once_with()
    assert (out / "page.txt").exists()


@pytest.mark.parametrize(
    ("reading_order_flags", "expected_text"),
    [
        pytest.param((), "REORGANIZED TEXT\n[Illustration]\ncaption", id="reorganized"),
        pytest.param(("--no-reorganization",), "RAW OCR TEXT", id="raw"),
    ],
)
def test_main_extract_illustrations_writes_crops(
    mock_heavy_deps: Callable[..., SimpleNamespace],
    monkeypatch: pytest.MonkeyPatch,
    run_main: Callable[..., None],
    single_image: tuple[Path, Path],
    reading_order_flags: tuple[str, ...],
    expected_text: str,
) -> None:
    mock_heavy_deps(
        page=FakePage(text="RAW OCR TEXT", body="REORGANIZED TEXT", illustration_caption="caption")
    )

    img, out = single_image

    figure_ok = SimpleNamespace(type="figure", confidence=0.9, T=0, B=10, L=0, R=10)
    figure_empty = SimpleNamespace(type="figure", confidence=0.9, T=5, B=5, L=5, R=5)
    text_region = SimpleNamespace(type="text", confidence=0.99, T=0, B=10, L=0, R=10)
    fake_layout = SimpleNamespace(regions=[figure_ok, figure_empty, text_region], inference_ms=1)

    monkeypatch.setattr(
        _runtime,
        "load_layout_detector",
        lambda args, device: MagicMock(detect=MagicMock(return_value=fake_layout)),
    )

    fake_cv2 = MagicMock()
    fake_cv2.imencode = MagicMock(return_value=(True, b"\x00"))
    monkeypatch.setattr(
        _runtime,
        "load_illustration_deps",
        lambda: (fake_cv2, {"figure"}),
    )

    run_main(
        "--no-auto-update-check",
        "--layout-backend",
        "pp-doclayout-plus-l",
        "--extract-illustrations",
        *reading_order_flags,
        "-o",
        str(out),
        str(img),
    )

    # The empty-crop region was skipped; only one encode call ran.
    assert fake_cv2.imencode.call_count == 1
    assert (out / "i_page_01.jpg").exists()
    assert (out / "page.txt").read_text(encoding="utf-8") == expected_text
