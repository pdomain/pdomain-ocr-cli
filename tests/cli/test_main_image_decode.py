"""CLI image admission and decoder fallback tests."""

from __future__ import annotations

from typing import TYPE_CHECKING

import cv2
import pytest
from PIL import Image as _PILImage
from PIL import UnidentifiedImageError as _PILUnidentifiedImageError

from pdomain_ocr_cli._ocr._image_limits import MAX_IMAGE_PIXELS

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path
    from types import SimpleNamespace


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
