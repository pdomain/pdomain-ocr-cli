"""CLI interruption and partial-progress reporting tests."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest
from _fakes import FakePage

from pdomain_ocr_cli import ocr_to_txt
from pdomain_ocr_cli._ocr._artifacts import PageOutputTransaction


def test_main_keyboard_interrupt_mid_batch_emits_summary_and_exits_130(
    mock_heavy_deps, monkeypatch, run_main, make_images, capsys
):
    """B20 regression: Ctrl-C mid-batch must NOT escape the for-loop.

    ``KeyboardInterrupt`` derives from ``BaseException``, so the
    per-image ``except Exception`` does not catch it. Without a
    dedicated handler the signal escapes the loop, skipping the
    end-of-batch summary, the update-thread join, and the
    deterministic exit code. The fix must:

    1. close the unterminated ``Processing X ...`` stdout line,
    2. emit a partial-progress summary on stderr naming
       processed/total/error counts,
    3. join the update-notice thread (no race against process exit),
    4. exit with code 130 (SIGINT convention).
    """
    import threading

    ns = mock_heavy_deps()
    imgs = make_images(3)
    out = imgs[0].parent / "out"

    # First page processes normally (batch_pages=1 ensures each image is
    # its own batch).  The second page raises KeyboardInterrupt during
    # per-page post-processing (reorganize_page) — same point in the loop
    # as the old per-image factory raise.  The third page MUST never run.
    call_count = {"n": 0}
    third_seen = {"n": 0}

    def interrupting_batch(images, *, predictor, device, source_identifiers):
        call_count["n"] += 1
        n = call_count["n"]
        if n == 1:
            p = FakePage(text="OK")
            return [p]
        if n == 2:
            p = FakePage(text="OK")
            p.reorganize_page = MagicMock(side_effect=KeyboardInterrupt)
            return [p]
        third_seen["n"] += 1
        return [FakePage(text="OK")]

    ns.runtime_session.runner = interrupting_batch

    # Track the update-notice thread so we can assert it was joined.
    class _RecordingThread(threading.Thread):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.joined = False

        def join(self, timeout=None):
            self.joined = True
            return super().join(timeout=timeout)

    started = _RecordingThread(target=lambda: None, daemon=True)
    started.start()
    monkeypatch.setattr(ocr_to_txt, "_start_update_check_thread", lambda disabled: started)

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--layout-backend",
            "none",
            "--batch-pages",
            "1",  # one image per batch so the interrupt fires on the 2nd image
            "-o",
            str(out),
            str(imgs[0]),
            str(imgs[1]),
            str(imgs[2]),
        )

    # SIGINT convention: 128 + signal number.
    assert exc_info.value.code == 130
    # Loop must have broken — third image never visited.
    assert third_seen["n"] == 0
    # Update thread join must still fire (otherwise a fast notice
    # racing SIGINT can interleave with shell prompt).
    assert started.joined is True

    captured = capsys.readouterr()
    # First image's success line ran; second image's "Processing ..."
    # was unterminated by ``end=" "`` and must be closed before the
    # summary so subsequent stderr/stdout don't concatenate onto it.
    assert "Processing " in captured.out
    # Partial-progress summary on stderr names processed/total.
    assert "Interrupted after 1/3 image(s)" in captured.err
    # No "Done." (full success) and no "Done (N error(s))." (regular
    # failure) lines — KeyboardInterrupt is its own exit path.
    assert "Done." not in captured.out
    assert "Done (" not in captured.out


def test_main_keyboard_interrupt_mid_commit_with_failing_rollback_emits_summary_and_exits_130(
    mock_heavy_deps, monkeypatch, run_main, make_images, capsys
):
    """Regression for N1: a ``KeyboardInterrupt`` raised mid-``commit()``,
    where the resulting rollback *also* fails, must still reach the
    per-page loop as a plain ``KeyboardInterrupt`` — not wrapped in a
    ``BaseExceptionGroup``, which is neither a ``KeyboardInterrupt`` nor an
    ``Exception`` and would escape both per-page handlers, skipping the
    B20 summary/exit-130 path this test exists to confirm still fires.
    """
    import threading

    ns = mock_heavy_deps()
    imgs = make_images(3)
    out = imgs[0].parent / "out"
    second_stem = imgs[1].stem

    call_count = {"n": 0}
    third_seen = {"n": 0}

    def counting_batch(images, *, predictor, device, source_identifiers):
        call_count["n"] += 1
        if call_count["n"] == 3:
            third_seen["n"] += 1
        return [FakePage(text="OK") for _ in images]

    ns.runtime_session.runner = counting_batch

    # The second image's ``.txt`` promotion raises KeyboardInterrupt after
    # its (--save-json) sidecar already promoted successfully; the
    # resulting rollback then also fails to unlink that sidecar.
    real_promote = PageOutputTransaction._promote

    def flaky_promote(self, destination, staged):
        if destination.stem == second_stem and destination.suffix == ".txt":
            raise KeyboardInterrupt
        real_promote(self, destination, staged)

    monkeypatch.setattr(PageOutputTransaction, "_promote", flaky_promote)

    real_unlink = Path.unlink

    def flaky_unlink(self, missing_ok=False):
        if self.stem == second_stem and self.suffix == ".json":
            raise OSError("rollback unlink boom")
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", flaky_unlink)

    class _RecordingThread(threading.Thread):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.joined = False

        def join(self, timeout=None):
            self.joined = True
            return super().join(timeout=timeout)

    started = _RecordingThread(target=lambda: None, daemon=True)
    started.start()
    monkeypatch.setattr(ocr_to_txt, "_start_update_check_thread", lambda disabled: started)

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--layout-backend",
            "none",
            "--batch-pages",
            "1",
            "--save-json",
            "-o",
            str(out),
            str(imgs[0]),
            str(imgs[1]),
            str(imgs[2]),
        )

    assert exc_info.value.code == 130
    assert third_seen["n"] == 0
    assert started.joined is True

    captured = capsys.readouterr()
    assert "Interrupted after 1/3 image(s)" in captured.err
    assert captured.err.index("rollback also failed") < captured.err.index("Interrupted after")
    assert "rollback unlink boom" in captured.err
    assert "Done." not in captured.out
    assert "Done (" not in captured.out
