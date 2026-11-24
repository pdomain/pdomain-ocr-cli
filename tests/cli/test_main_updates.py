"""CLI automatic update notice tests."""

from __future__ import annotations

from threading import Thread
from unittest.mock import Mock

from pdomain_ocr_cli import ocr_to_txt


def test_main_joins_update_check_thread_when_enabled(
    mock_heavy_deps, monkeypatch, run_main, single_image
):
    """An opted-in OCR run joins the background update check before exiting."""
    monkeypatch.delenv("PD_OCR_NO_UPDATE_CHECK", raising=False)
    monkeypatch.setenv("PD_OCR_AUTO_UPDATE_CHECK", "1")
    mock_heavy_deps()
    img, out = single_image

    thread = Mock(spec=Thread)
    start_thread = Mock(return_value=thread)
    monkeypatch.setattr(ocr_to_txt, "_start_update_check_thread", start_thread)

    run_main(
        "--layout-backend",
        "none",
        "-o",
        str(out),
        str(img),
    )

    start_thread.assert_called_once_with(disabled=False)
    thread.join.assert_called_once_with(timeout=3)


def test_main_update_check_thread_disabled_via_flag(
    mock_heavy_deps, monkeypatch, run_main, single_image
):
    mock_heavy_deps()
    img, out = single_image

    calls: list[bool] = []

    def fake_starter(disabled):
        calls.append(disabled)

    monkeypatch.setattr(ocr_to_txt, "_start_update_check_thread", fake_starter)

    run_main(
        "--no-auto-update-check",
        "--layout-backend",
        "none",
        "-o",
        str(out),
        str(img),
    )

    assert calls == [True]


def test_start_update_check_thread_returns_none_when_disabled():
    assert ocr_to_txt._start_update_check_thread(disabled=True) is None


def test_start_update_check_thread_spawns_when_enabled(monkeypatch):
    """Verify the helper actually spawns a daemon thread targeting _check_for_update."""
    fired = []
    monkeypatch.setattr(ocr_to_txt, "_check_for_update", lambda: fired.append(1))
    t = ocr_to_txt._start_update_check_thread(disabled=False)
    assert t is not None
    assert t.daemon is True
    t.join(timeout=2)
    assert fired == [1]
