"""CLI image resource limit and decompression guard tests."""

from __future__ import annotations

from typing import TYPE_CHECKING, cast

import cv2
import pytest
from PIL import Image as _PILImage
from PIL import UnidentifiedImageError as _PILUnidentifiedImageError

from pdomain_ocr_cli._ocr._image_limits import MAX_IMAGE_BYTES, MAX_IMAGE_PIXELS

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path
    from types import SimpleNamespace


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
