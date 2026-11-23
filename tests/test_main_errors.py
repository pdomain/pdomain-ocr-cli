"""Error-path tests for ocr_to_txt.main() with heavy deps mocked."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING, cast
from unittest.mock import MagicMock

import cv2
import pytest
from _fakes import FakePage
from PIL import Image as _PILImage
from PIL import UnidentifiedImageError as _PILUnidentifiedImageError

from pdomain_ocr_cli import ocr_to_txt
from pdomain_ocr_cli._ocr import _hf_models, _runtime
from pdomain_ocr_cli._ocr._artifacts import PageOutputTransaction
from pdomain_ocr_cli._ocr._image_limits import MAX_IMAGE_BYTES, MAX_IMAGE_PIXELS
from pdomain_ocr_cli._ocr._page_processing import SinglePageDocument

if TYPE_CHECKING:
    from collections.abc import Callable

    from pdomain_ocr_cli._cli_args import ParsedCliArgs

# ---------------------------------------------------------------------------
# Atomic-write / JSON sidecar cleanup
# ---------------------------------------------------------------------------


def test_main_save_json_failure_cleans_up_tmp_and_increments_errors(
    mock_heavy_deps, monkeypatch, run_main, single_image, capsys
):
    """If ``SinglePageDocument.to_json_file`` fails mid-write the canonical ``.json``
    must not exist and the sibling tmp must be cleaned up. The error
    counter increments. (B18 atomic-write invariant for the JSON
    sidecar.)
    """
    mock_heavy_deps()
    img, out = single_image

    def partial_write(_document: SinglePageDocument, file_path: str | Path) -> None:
        _ = Path(file_path).write_text("PARTIAL", encoding="utf-8")
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(SinglePageDocument, "to_json_file", partial_write)

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            "--save-json",
            "-o",
            str(out),
            str(img),
        )
    assert exc_info.value.code == 1

    # No canonical JSON, and no leftover stage or temp sibling.
    assert not (out / "page.json").exists()
    assert list(out.glob(".*.stage")) == []
    assert list(out.glob(".*.tmp")) == []
    err = capsys.readouterr().err
    assert "ERROR processing" in err
    assert "No space left on device" in err
    # B19: ``.txt`` is written *after* the json sidecar (and the rest
    # of the per-page artifacts) so a json failure must not leave an
    # orphan ``.txt`` for downstream pipelines that key on its
    # existence to mean "this page completed".
    assert not (out / "page.txt").exists()


def test_main_exception_before_commit_removes_staged_sidecars(
    mock_heavy_deps, monkeypatch, run_main, single_image, capsys
):
    """A failure after a sidecar is staged, and before commit, must not
    leave the ``.stage`` file in the output directory.
    """
    mock_heavy_deps()
    img, out = single_image

    def boom(_self, _path, _text, *, encoding="utf-8"):
        raise RuntimeError("before commit")

    monkeypatch.setattr(PageOutputTransaction, "add_text", boom)

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            "--save-json",
            "-o",
            str(out),
            str(img),
        )
    assert exc_info.value.code == 1
    assert not (out / "page.json").exists()
    assert not (out / "page.txt").exists()
    assert list(out.glob(".*.stage")) == []
    assert "before commit" in capsys.readouterr().err


def test_main_save_json_failure_with_no_tmp_swallows_unlink_error(
    mock_heavy_deps, monkeypatch, run_main, single_image, capsys
):
    """When ``SinglePageDocument.to_json_file`` raises *before* it ever creates
    the sibling tmp, the defensive ``unlink()`` must swallow
    ``FileNotFoundError`` and re-raise the original error. Covers the
    same B18 cleanup branch when no partial tmp ever lands on disk.
    """
    mock_heavy_deps()
    img, out = single_image

    def fail_before_write(_document: SinglePageDocument, _file_path: str | Path) -> None:
        raise RuntimeError("explode before any byte hits disk")

    monkeypatch.setattr(SinglePageDocument, "to_json_file", fail_before_write)

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            "--save-json",
            "-o",
            str(out),
            str(img),
        )
    assert exc_info.value.code == 1
    err = capsys.readouterr().err
    assert "explode before any byte hits disk" in err
    assert not (out / "page.json").exists()


# ---------------------------------------------------------------------------
# Page output transaction rollback (issue #22) — driven through the real
# ocr_to_txt.main() write path, not PageOutputTransaction directly.
# ---------------------------------------------------------------------------


def test_main_txt_promotion_failure_rolls_back_json_sidecar(
    mock_heavy_deps, monkeypatch, run_main, single_image, capsys
):
    """A page's JSON sidecar and final ``.txt`` are promoted through one
    ``PageOutputTransaction``. When the ``.txt`` promotion (the last step)
    fails, the transaction must roll back the already-promoted JSON
    sidecar too, leaving no orphaned sidecar on disk. This drives the real
    ``ocr_to_txt.main()`` write path end to end, not ``PageOutputTransaction``
    in isolation, proving issue #22 is fixed for the shipped CLI.
    """
    mock_heavy_deps()
    img, out = single_image

    real_promote = PageOutputTransaction._promote

    def flaky_promote(self, destination, staged):
        if destination.suffix == ".txt":
            raise OSError("simulated txt promotion failure")
        real_promote(self, destination, staged)

    monkeypatch.setattr(PageOutputTransaction, "_promote", flaky_promote)

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            "--save-json",
            "-o",
            str(out),
            str(img),
        )

    assert exc_info.value.code == 1
    # Neither the (already-promoted) json sidecar nor the failed .txt
    # survive — and no sibling temp/backup file leaks either.
    assert not (out / "page.txt").exists()
    assert not (out / "page.json").exists()
    assert list(out.iterdir()) == []


def test_main_reports_affected_paths_when_rollback_also_fails(
    mock_heavy_deps, monkeypatch, run_main, single_image, capsys
):
    """Spec AC4: when a page's transaction fails *and* its own rollback
    also fails, the operator must see every affected sub-exception on the
    normal ``ERROR processing`` line — not just a bare
    ``artifact promotion and rollback failed (N sub-exceptions)`` summary
    that only expands under ``PD_OCR_DEBUG``.
    """
    mock_heavy_deps()
    img, out = single_image

    real_promote = PageOutputTransaction._promote

    def flaky_promote(self, destination, staged):
        if destination.suffix == ".txt":
            raise OSError("simulated txt promotion failure")
        real_promote(self, destination, staged)

    monkeypatch.setattr(PageOutputTransaction, "_promote", flaky_promote)

    real_unlink = Path.unlink

    def flaky_unlink(self, missing_ok=False):
        if self.suffix == ".json":
            raise OSError("simulated rollback unlink failure")
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", flaky_unlink)

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            "--save-json",
            "-o",
            str(out),
            str(img),
        )

    assert exc_info.value.code == 1
    err = capsys.readouterr().err
    assert "ERROR processing" in err
    assert "artifact promotion and rollback failed" in err
    # Both the original failure and the rollback failure are named on the
    # same line, with no PD_OCR_DEBUG needed.
    assert "simulated txt promotion failure" in err
    assert "simulated rollback unlink failure" in err


# ---------------------------------------------------------------------------
# Illustration encode cleanup
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Per-image exception paths
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# Image resource limits (oversized inputs rejected before OCR work)
# ---------------------------------------------------------------------------


def test_main_rejects_oversized_byte_size_and_continues_batch(
    mock_heavy_deps: Callable[..., SimpleNamespace],
    run_main: Callable[..., None],
    make_images: Callable[[int], list[Path]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A file over ``MAX_IMAGE_BYTES`` is rejected via the per-image error
    channel; the batch continues and a second, valid image still produces
    text output."""
    _ = mock_heavy_deps()
    imgs = make_images(2)
    out = imgs[0].parent / "out"
    big_path = imgs[0]
    _ = big_path.write_bytes(b"\x00" * (MAX_IMAGE_BYTES + 1))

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
    err = capsys.readouterr().err
    assert str(big_path) in err
    assert f"{MAX_IMAGE_BYTES + 1} bytes" in err
    assert str(MAX_IMAGE_BYTES) in err
    assert (out / f"{imgs[1].stem}.txt").exists()


def test_main_rejects_oversized_pixel_dimensions_and_continues_batch(
    mock_heavy_deps: Callable[..., SimpleNamespace],
    monkeypatch: pytest.MonkeyPatch,
    run_main: Callable[..., None],
    make_images: Callable[[int], list[Path]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An image whose decoded pixel count exceeds ``MAX_IMAGE_PIXELS`` is
    rejected via the per-image error channel; the batch continues and a
    second, valid image still produces text output.

    A narrowly-scoped ``PIL.Image.open`` seam stands in for a real
    100-million-pixel file (which would be slow and memory-heavy to
    construct); the real decoder is used for every other path so the
    second image is genuinely OCR'd end to end.
    """
    _ = mock_heavy_deps()
    imgs = make_images(2)
    out = imgs[0].parent / "out"
    big_path = imgs[0]
    oversized_dimensions = (100_000_001, 1)

    real_open = _PILImage.open

    class _FakeImageHeader:
        size: tuple[int, int] = oversized_dimensions

        def __enter__(self) -> _FakeImageHeader:
            return self

        def __exit__(self, *exc_info: object) -> None:
            return None

    def fake_open(fp: Path) -> _FakeImageHeader | _PILImage.Image:
        if fp == big_path:
            return _FakeImageHeader()
        return real_open(fp)

    monkeypatch.setattr(_PILImage, "open", fake_open)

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
    err = capsys.readouterr().err
    assert str(big_path) in err
    assert "100000001 pixels" in err
    assert str(MAX_IMAGE_PIXELS) in err
    assert (out / f"{imgs[1].stem}.txt").exists()


def test_main_pillow_unidentified_format_falls_through_to_cv2_and_still_produces_text(
    mock_heavy_deps: Callable[..., SimpleNamespace],
    monkeypatch: pytest.MonkeyPatch,
    run_main: Callable[..., None],
    single_image: tuple[Path, Path],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A format Pillow can't identify (e.g. a HEIC/HEIF variant whose
    Pillow codec isn't registered, even though the suffix is admitted at
    collection) but that cv2 CAN decode must not be rejected outright.

    ``Image.open`` is stubbed to always raise ``UnidentifiedImageError``
    for this path; the real, valid fixture bytes are left on disk so
    ``cv2.imdecode`` decodes them normally and the page still produces
    text -- proving the pixel-limit checks do not become a hard Pillow
    format gate ahead of cv2.
    """
    _ = mock_heavy_deps()
    img, out = single_image

    def fake_open(fp: Path) -> _PILImage.Image:
        raise _PILUnidentifiedImageError(f"cannot identify image file {fp!r}")

    monkeypatch.setattr(_PILImage, "open", fake_open)

    run_main("--no-auto-update-check", "--layout-backend", "none", "-o", str(out), str(img))

    assert (out / f"{img.stem}.txt").read_text() == "FAKE OCR TEXT"
    # No error should have been recorded for the fallback path.
    assert "ERROR processing" not in capsys.readouterr().err


def test_main_pillow_unidentified_format_cv2_backstop_rejects_oversized_decode(
    mock_heavy_deps: Callable[..., SimpleNamespace],
    monkeypatch: pytest.MonkeyPatch,
    run_main: Callable[..., None],
    make_images: Callable[[int], list[Path]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The cv2-decode backstop pixel check (used when Pillow can't
    identify the format) must actually reject an oversized decoded array,
    not just accept small ones -- the only other fallback test exercises
    the accepting side, which would leave this rejection branch untested
    and any regression there invisible to the coverage gate.

    ``Image.open`` raises ``UnidentifiedImageError`` for one path;
    ``cv2.imdecode`` is stubbed to report a decoded shape over
    ``MAX_IMAGE_PIXELS`` for that same path's bytes. A second, valid image
    in the same batch must still produce text.
    """
    _ = mock_heavy_deps()
    # ``make_images`` copies the same fixture bytes to every path, so the
    # two inputs are byte-for-byte identical; ``cv2.imdecode`` receives only
    # the raw buffer, not a path. Gate the fake on call order instead: the
    # per-image loop processes jobs in input-argument order, so the first
    # ``cv2.imdecode`` call belongs to ``imgs[0]`` (the ``UnidentifiedImageError``
    # path) and the second to ``imgs[1]`` (the real decode).
    imgs = make_images(2)
    out = imgs[0].parent / "out"
    unidentified_path = imgs[0]

    real_open = _PILImage.open

    def fake_open(fp: Path) -> _PILImage.Image:
        if fp == unidentified_path:
            raise _PILUnidentifiedImageError(f"cannot identify image file {fp!r}")
        return real_open(fp)

    monkeypatch.setattr(_PILImage, "open", fake_open)

    real_imdecode = cv2.imdecode
    call_count = 0

    class _FakeDecodedArray:
        shape: tuple[int, int, int] = (10_001, 10_001, 3)

    def fake_imdecode(buf: cv2.typing.MatLike, flags: int) -> cv2.typing.MatLike | None:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return cast("cv2.typing.MatLike", cast("object", _FakeDecodedArray()))
        return real_imdecode(buf, flags)

    monkeypatch.setattr(cv2, "imdecode", fake_imdecode)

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
    err = capsys.readouterr().err
    assert str(unidentified_path) in err
    assert "100020001 pixels" in err
    assert str(MAX_IMAGE_PIXELS) in err
    assert (out / f"{imgs[1].stem}.txt").exists()


def test_main_real_oversized_image_cv2_decoder_cap_reports_limit_and_continues_batch(
    mock_heavy_deps: Callable[..., SimpleNamespace],
    monkeypatch: pytest.MonkeyPatch,
    run_main: Callable[..., None],
    make_images: Callable[[int], list[Path]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """End to end, with a genuinely oversized image and the REAL (not
    stubbed) cv2 decoder: ``OPENCV_IO_MAX_IMAGE_PIXELS`` (set at process
    start, see the top of ``ocr_to_txt.py``) makes cv2 itself refuse to
    decode past ``MAX_IMAGE_PIXELS``, raising ``cv2.error`` -- OpenCV's own
    raw assertion text, not this CLI's ``ImageLimitError`` -- instead of
    returning ``None``. That must still surface through the per-file error
    channel naming the path and this CLI's limit, not OpenCV's raw
    assertion text alone.

    This is the only test in the suite that drives the real default
    runtime path for a genuinely oversized image: the sibling
    ``..._cv2_backstop_rejects_oversized_decode`` test stubs
    ``cv2.imdecode`` itself, which only exercises the Python backstop that
    OpenCV's own cap makes unreachable by default.
    """
    _ = mock_heavy_deps()
    imgs = make_images(2)
    out = imgs[0].parent / "out"
    oversized_path = imgs[0]
    # Real, genuinely oversized PNG: 10_001 x 10_001 = 100_020_001 pixels,
    # one over MAX_IMAGE_PIXELS. A solid-color image compresses to ~100 KB
    # and both constructs and decodes in well under a second.
    _PILImage.new("L", (10_001, 10_001)).save(oversized_path)

    real_open = _PILImage.open

    def fake_open(fp: Path) -> _PILImage.Image:
        if fp == oversized_path:
            raise _PILUnidentifiedImageError(f"cannot identify image file {fp!r}")
        return real_open(fp)

    monkeypatch.setattr(_PILImage, "open", fake_open)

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
    err = capsys.readouterr().err
    assert str(oversized_path) in err
    assert f"{MAX_IMAGE_PIXELS}-pixel limit" in err
    assert (out / f"{imgs[1].stem}.txt").exists()


def test_main_cv2_error_unrelated_to_pixel_cap_is_not_relabeled_as_limit_violation(
    mock_heavy_deps: Callable[..., SimpleNamespace],
    monkeypatch: pytest.MonkeyPatch,
    run_main: Callable[..., None],
    make_images: Callable[[int], list[Path]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A ``cv2.error`` that is NOT OpenCV's ``CV_IO_MAX_IMAGE_PIXELS``
    pixel-cap assertion (e.g. genuine decode corruption cv2 reports via an
    exception rather than by returning ``None``) must be left as-is --
    reported through the normal per-file error channel with its own
    message, not relabeled as this CLI's pixel-limit rejection.
    """
    _ = mock_heavy_deps()
    imgs = make_images(2)
    out = imgs[0].parent / "out"
    corrupt_path = imgs[0]

    real_imdecode = cv2.imdecode
    call_count = 0

    def fake_imdecode(buf: cv2.typing.MatLike, flags: int) -> cv2.typing.MatLike | None:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            raise cv2.error("OpenCV(4.14.0) some/other/file.cpp:1: error: unrelated decode failure")
        return real_imdecode(buf, flags)

    monkeypatch.setattr(cv2, "imdecode", fake_imdecode)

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
    err = capsys.readouterr().err
    assert str(corrupt_path) in err
    assert "unrelated decode failure" in err
    assert f"{MAX_IMAGE_PIXELS}-pixel limit" not in err
    assert (out / f"{imgs[1].stem}.txt").exists()


def test_main_pillow_decompression_bomb_error_rejected_and_continues_batch(
    mock_heavy_deps: Callable[..., SimpleNamespace],
    monkeypatch: pytest.MonkeyPatch,
    run_main: Callable[..., None],
    make_images: Callable[[int], list[Path]],
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A file so large that Pillow's own decompression-bomb guard raises
    ``DecompressionBombError`` while merely opening the header (more than
    double Pillow's own, lower, default pixel threshold) must be rejected
    through the same per-file error channel as every other oversized
    input, naming the path and this CLI's ``MAX_IMAGE_PIXELS`` limit.

    ``Image.open`` is stubbed to raise ``DecompressionBombError`` directly
    for this path, standing in for a real image far too large to
    construct quickly in a test.
    """
    _ = mock_heavy_deps()
    imgs = make_images(2)
    out = imgs[0].parent / "out"
    huge_path = imgs[0]

    real_open = _PILImage.open

    def fake_open(fp: Path) -> _PILImage.Image:
        if fp == huge_path:
            raise _PILImage.DecompressionBombError(
                "Image size (500000000 pixels) exceeds limit of 178956970 pixels, could be decompression bomb DOS attack."
            )
        return real_open(fp)

    monkeypatch.setattr(_PILImage, "open", fake_open)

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
    err = capsys.readouterr().err
    assert str(huge_path) in err
    assert str(MAX_IMAGE_PIXELS) in err
    assert (out / f"{imgs[1].stem}.txt").exists()


def test_main_does_not_disable_pillow_decompression_bomb_guard_for_other_consumers(
    mock_heavy_deps: Callable[..., SimpleNamespace],
    run_main: Callable[..., None],
    single_image: tuple[Path, Path],
    tmp_path: Path,
) -> None:
    """Regression for a prior bug: ``main()`` must not mutate
    ``PIL.Image.MAX_IMAGE_PIXELS`` (or otherwise disable Pillow's own
    decompression-bomb guard) as a process-global side effect.

    After a normal run completes, a real image in Pillow's own
    warn-but-not-error range (its default ``MAX_IMAGE_PIXELS`` is lower
    than this CLI's 100-million-pixel limit) must still trip Pillow's
    guard for any other Pillow consumer -- e.g. book-tools' own
    ``Image.open`` calls -- opened directly, outside this CLI's checks.
    Under this repo's ``filterwarnings = ["error", ...]``, Pillow's
    warning surfaces as a raised ``DecompressionBombWarning``.
    """
    _ = mock_heavy_deps()
    img, out = single_image
    run_main("--no-auto-update-check", "--layout-backend", "none", "-o", str(out), str(img))

    still_guarded = tmp_path / "still_guarded.png"
    # Just over Pillow's own default MAX_IMAGE_PIXELS (~89.5M) but under
    # this CLI's 100M limit -- warn-range for Pillow, not this CLI.
    _PILImage.new("L", (90_000_000, 1)).save(still_guarded)

    with pytest.raises(_PILImage.DecompressionBombWarning):
        _PILImage.open(still_guarded).close()


# ---------------------------------------------------------------------------
# Load / startup errors
# ---------------------------------------------------------------------------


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


def test_main_no_valid_images_exits_clean(mock_heavy_deps, monkeypatch, run_main, tmp_path, capsys):
    mock_heavy_deps()
    notes = tmp_path / "notes.txt"
    notes.write_text("not an image", encoding="utf-8")

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            str(notes),
        )
    assert exc_info.value.code == 1
    err = capsys.readouterr().err
    assert "no valid image files found" in err


# ---------------------------------------------------------------------------
# None-page and per-image mkdir failures
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# CLI-side image decode failures (corrupt bytes, before batch inference)
# ---------------------------------------------------------------------------


def test_main_corrupt_image_decode_failure_reports_error_continues_batch(
    mock_heavy_deps, monkeypatch, run_main, make_images, tmp_path, capsys
):
    """A corrupt image (cv2.imdecode returns None) must be reported as a
    per-image error and must NOT abort the rest of the batch.

    This exercises the decode-failure path added in the batch loop:
    lines that catch a decode error, emit ``ERROR processing``, increment
    the error count, and continue to the next image.  The survivor image
    still runs through ``_run_doctr_batch`` and completes successfully.
    """
    mock_heavy_deps()

    # One real fixture image (decodes fine) and one corrupt image.
    good_imgs = make_images(1)
    good = good_imgs[0]

    # Corrupt image: a .png file whose bytes are not a real PNG but are long
    # enough (16+ bytes) to pass the extension-based file-type gate in
    # collect_images, yet fail cv2.imdecode (returns None).
    corrupt = tmp_path / "corrupt.png"
    corrupt.write_bytes(b"NOT A VALID PNG IMAGE AT ALL \x00\x01\x02")

    out = tmp_path / "out"

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            "-o",
            str(out),
            str(corrupt),
            str(good),
        )

    captured = capsys.readouterr()
    # Corrupt image must appear in ERROR line on stderr.
    assert "ERROR processing" in captured.err
    assert "corrupt.png" in captured.err
    # Exit 1 because of the one decode error.
    assert exc_info.value.code == 1
    # Summary must name exactly 1 error.
    assert "1 error(s)" in captured.out
    # Good image must have produced a .txt output (stem of fixture = "page_00").
    assert (out / f"{good.stem}.txt").exists()


def test_main_all_images_corrupt_skips_batch_exits_1(mock_heavy_deps, run_main, tmp_path, capsys):
    """When every image in a chunk fails to decode, the batch call must be
    skipped entirely (``if not survivor_arrays: continue``), and the final
    exit code must be 1.
    """
    ns = mock_heavy_deps()

    # Two corrupt images — long enough to pass the extension gate (16+ bytes)
    # but not valid images, so cv2.imdecode returns None for each.
    c1 = tmp_path / "bad1.png"
    c2 = tmp_path / "bad2.png"
    c1.write_bytes(b"GARBAGE_IMAGE_1_CORRUPT_DATA_HERE")
    c2.write_bytes(b"GARBAGE_IMAGE_2_CORRUPT_DATA_HERE")

    out = tmp_path / "out"

    # Track whether _run_doctr_batch was ever called — it must NOT be.
    batch_called: list[int] = []

    def _spy_batch(images, *, predictor, device, source_identifiers):
        batch_called.append(1)
        return []

    ns.runtime_session.runner = _spy_batch

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            "-o",
            str(out),
            str(c1),
            str(c2),
        )

    captured = capsys.readouterr()
    assert exc_info.value.code == 1
    assert "ERROR processing" in captured.err
    assert "2 error(s)" in captured.out
    # _run_doctr_batch must have been skipped entirely.
    assert batch_called == [], "batch must not be called when all images fail to decode"


def test_main_cv2_decode_failure_with_valid_pillow_header_reports_error(
    mock_heavy_deps: Callable[..., SimpleNamespace],
    monkeypatch: pytest.MonkeyPatch,
    run_main: Callable[..., None],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A file whose Pillow header opens fine (so it clears the byte- and
    pixel-limit checks) but whose bytes ``cv2.imdecode`` can't decode
    (e.g. a Pillow-only codec cv2 lacks, like some AVIF/HEIC builds) must
    still be reported as a per-image decode error.

    A narrowly-scoped ``PIL.Image.open`` seam stands in for a real
    Pillow-openable-but-cv2-undecodable file; the on-disk bytes stay
    plain garbage so ``cv2.imdecode`` genuinely returns ``None``. ``opened``
    pins the production code to actually calling the patched ``Image.open``
    -- without it, this test would still pass even if the ``Image.open``
    call were deleted from the production per-image loop.
    """
    _ = mock_heavy_deps()
    undecodable = tmp_path / "page.png"
    _ = undecodable.write_bytes(b"GARBAGE_BYTES_CV2_CANNOT_DECODE")
    out = tmp_path / "out"

    class _FakeImageHeader:
        size: tuple[int, int] = (10, 10)

        def __enter__(self) -> _FakeImageHeader:
            return self

        def __exit__(self, *exc_info: object) -> None:
            return None

    opened: list[Path] = []

    def fake_open(fp: Path) -> _FakeImageHeader:
        opened.append(fp)
        assert fp == undecodable
        return _FakeImageHeader()

    monkeypatch.setattr(_PILImage, "open", fake_open)

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            "-o",
            str(out),
            str(undecodable),
        )

    assert exc_info.value.code == 1
    captured = capsys.readouterr()
    assert "ERROR processing" in captured.err
    assert "cv2.imdecode returned None" in captured.err
    # Pins the header check running before cv2.imdecode: without a real
    # Image.open call in production, ``opened`` would stay empty.
    assert opened == [undecodable]
