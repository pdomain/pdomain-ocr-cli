"""CLI batch and per-image failure isolation tests."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from _fakes import FakePage


def test_main_batch_runner_error_reports_chunk_and_exits_1(
    mock_heavy_deps, run_main, make_images, capsys
):
    ns = mock_heavy_deps()
    imgs = make_images(2)
    out = imgs[0].parent / "out"

    def boom_batch(images, *, predictor, device, source_identifiers):
        raise RuntimeError("batch backend exploded")

    ns.runtime_session.runner = boom_batch

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            "-o",
            str(out),
            str(imgs[0]),
            str(imgs[1]),
        )

    assert exc_info.value.code == 1
    captured = capsys.readouterr()
    assert "ERROR processing batch" in captured.err
    assert "batch backend exploded" in captured.err
    assert "Done (2 error(s))" in captured.out
    assert not (out / f"{imgs[0].stem}.txt").exists()
    assert not (out / f"{imgs[1].stem}.txt").exists()


def test_main_batch_result_count_mismatch_is_clean_error(
    mock_heavy_deps, run_main, make_images, capsys
):
    ns = mock_heavy_deps()
    imgs = make_images(2)
    out = imgs[0].parent / "out"

    def short_batch(images, *, predictor, device, source_identifiers):
        return [FakePage(text="ONLY ONE")]

    ns.runtime_session.runner = short_batch

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            "-o",
            str(out),
            str(imgs[0]),
            str(imgs[1]),
        )

    assert exc_info.value.code == 1
    captured = capsys.readouterr()
    assert "batch returned 1 page(s) for 2 image(s)" in captured.err
    assert "Done (2 error(s))" in captured.out


def test_main_per_image_exception_terminates_processing_stdout_line(
    mock_heavy_deps, run_main, make_images, capsys
):
    """B17: when the per-image ``try`` raises (caught by the broad
    ``except Exception``), the ``Processing X ...`` stdout line printed
    with ``end=" "`` must be terminated before the next image's
    ``Processing`` line is written. Otherwise consecutive failed images
    print as ``Processing a ... Processing b ... `` glued onto a single
    stdout line, with the corresponding ``ERROR processing`` messages
    going to stderr where they don't help readers reading stdout.

    The ``page is None`` and ``KeyboardInterrupt`` siblings already do
    this; the broad ``except Exception`` branch did not.
    """
    ns = mock_heavy_deps()
    imgs = make_images(2)
    out = imgs[0].parent / "out"

    # Both pages raise during per-page post-processing (reorganize_page).
    # This exercises the ``except Exception`` branch in the per-page loop
    # — the same branch the old per-image factory raise hit.
    call_idx = {"n": 0}

    def _boom_batch(images, *, predictor, device, source_identifiers):
        pages = []
        for _ in images:
            idx = call_idx["n"]
            call_idx["n"] += 1
            p = FakePage(text=f"PAGE_{idx}")
            p.reorganize_page = MagicMock(side_effect=RuntimeError(f"boom-img{idx}"))
            pages.append(p)
        return pages

    ns.runtime_session.runner = _boom_batch

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            "-o",
            str(out),
            str(imgs[0]),
            str(imgs[1]),
        )
    assert exc_info.value.code == 1

    captured = capsys.readouterr()
    # The two ``Processing`` lines must each terminate before the next
    # one is printed. They are emitted with ``end=" "``; on failure,
    # the exception branch must close the line so ``Processing b`` does
    # not glue onto the prior ``Processing a ...`` line.
    assert "Processing" in captured.out
    proc_lines = [ln for ln in captured.out.splitlines() if "Processing" in ln]
    assert len(proc_lines) == 2, (
        f"expected 2 separate Processing lines (one per image), got: {captured.out!r}"
    )
    # Both errors should still land on stderr.
    assert captured.err.count("ERROR processing") == 2


def test_main_per_image_exception_increments_error_count(
    mock_heavy_deps, run_main, single_image, capsys
):
    ns = mock_heavy_deps()
    img, out = single_image

    # Raise during per-page post-processing (reorganize_page is called inside
    # the per-page try/except block), which exercises the same error path as
    # the old per-image factory raise.
    def _boom_batch(images, *, predictor, device, source_identifiers):
        p = FakePage(text="OK")
        p.reorganize_page = MagicMock(side_effect=RuntimeError("synthetic OCR failure"))
        return [p for _ in images]

    ns.runtime_session.runner = _boom_batch

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            "-o",
            str(out),
            str(img),
        )
    assert exc_info.value.code == 1
    captured = capsys.readouterr()
    assert "ERROR processing" in captured.err
    assert "synthetic OCR failure" in captured.err
    assert "1 error(s)" in captured.out


def test_main_per_image_exception_with_debug_prints_traceback(
    mock_heavy_deps, monkeypatch, run_main, single_image, capsys
):
    """``PD_OCR_DEBUG=1`` adds a traceback to the per-image error output."""
    ns = mock_heavy_deps()
    img, out = single_image

    def _boom_batch(images, *, predictor, device, source_identifiers):
        p = FakePage(text="OK")
        p.reorganize_page = MagicMock(side_effect=RuntimeError("synthetic"))
        return [p for _ in images]

    ns.runtime_session.runner = _boom_batch
    monkeypatch.setenv("PD_OCR_DEBUG", "1")

    with pytest.raises(SystemExit):
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            "-o",
            str(out),
            str(img),
        )
    err = capsys.readouterr().err
    assert "ERROR processing" in err
    assert "Traceback" in err  # traceback.print_exc header


def test_main_doc_with_no_pages_warns_increments_errors_and_exits_1(
    mock_heavy_deps, run_main, make_images, capsys
):
    """B13 regression: ``page is None`` must (1) name the image in the
    warning, (2) increment the per-image error counter so the batch
    exit code reflects the failure, and (3) terminate the
    ``Processing X ...`` line so subsequent stdout doesn't concatenate
    onto it."""
    ns = mock_heavy_deps()
    imgs = make_images(2)
    out = imgs[0].parent / "out"

    # Return None pages so the per-page ``if page is None`` branch fires.
    def empty_batch(images, *, predictor, device, source_identifiers):
        return [None for _ in images]

    ns.runtime_session.runner = empty_batch

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            "-o",
            str(out),
            str(imgs[0]),
            str(imgs[1]),
        )
    # All images yielded no pages — batch exit code MUST be non-zero so
    # shell scripts branching on $? don't think a corrupt-JPEG batch
    # succeeded.
    assert exc_info.value.code == 1

    captured = capsys.readouterr()
    # Warning must name each image (unattributable in a 500-image batch
    # otherwise).
    assert f"no pages in result for {imgs[0]}" in captured.err
    assert f"no pages in result for {imgs[1]}" in captured.err
    # Final tally must reflect both errors.
    assert "Done (2 error(s))" in captured.out
    # ``Processing X ...`` was printed with end=" "; without an
    # explicit newline before ``continue`` the next iteration's
    # ``Processing`` concatenates onto the same line. Assert each
    # ``Processing`` starts at column zero.
    assert captured.out.count("\nProcessing ") + captured.out.startswith("Processing ") == 2


def test_main_layout_debug_setup_failure_recorded_per_image_not_batch_abort(
    mock_heavy_deps, monkeypatch, run_main, make_images, capsys
):
    """An unwritable ``--layout-debug-dir`` must not kill the whole batch.

    Regression for B8: ``setup_layout_debug_env`` previously ran outside the
    per-image ``try``, so a single ``mkdir`` failure aborted ``main()`` with
    an unhandled ``OSError``. The fix moves the call inside the try, so each
    image records the failure as its own per-image error and the loop keeps
    going.
    """
    mock_heavy_deps()
    imgs = make_images(2)
    out = imgs[0].parent / "out"

    # Use a *file* as the layout-debug-dir; mkdir(parents=True, exist_ok=True)
    # will raise FileExistsError because the path exists and is not a dir.
    bogus_debug = imgs[0].parent / "not-a-dir"
    bogus_debug.write_text("file, not directory", encoding="utf-8")

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-debug",
            "--layout-debug-dir",
            str(bogus_debug),
            "-o",
            str(out),
            str(imgs[0]),
            str(imgs[1]),
        )

    captured = capsys.readouterr()
    # Both images must be visited — the second one would never be touched if
    # the first mkdir failure aborted main() before re-entering the loop.
    assert imgs[0].name in (captured.out + captured.err)
    assert imgs[1].name in (captured.out + captured.err)
    # Both failures recorded as per-image errors, exit 1, "2 error(s)" tally.
    assert exc_info.value.code == 1
    assert "2 error(s)" in captured.out


def test_main_dest_dir_mkdir_failure_recorded_per_image_not_batch_abort(
    mock_heavy_deps, monkeypatch, run_main, make_images, capsys
):
    """A bogus ``-o`` (regular file) must not kill the whole batch.

    Regression for B14: ``dest_dir.mkdir(parents=True, exist_ok=True)``
    previously ran outside the per-image ``try``, so a single FS failure
    aborted ``main()`` with an unhandled ``FileExistsError``. The fix
    moves the mkdir inside the try, so each image records the failure as
    its own per-image error and the loop keeps going.
    """
    mock_heavy_deps()
    imgs = make_images(2)

    # ``-o`` points at a *file* — ``output_dir.mkdir(parents=True, exist_ok=True)``
    # raises FileExistsError because the path exists and is not a dir.
    bogus_out = imgs[0].parent / "out-not-a-dir"
    bogus_out.write_text("file, not directory", encoding="utf-8")

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            "-o",
            str(bogus_out),
            str(imgs[0]),
            str(imgs[1]),
        )

    captured = capsys.readouterr()
    # Both images must be visited — second wouldn't be touched if the first
    # mkdir failure aborted main() before re-entering the loop.
    assert imgs[0].name in (captured.out + captured.err)
    assert imgs[1].name in (captured.out + captured.err)
    assert exc_info.value.code == 1
    assert "2 error(s)" in captured.out
