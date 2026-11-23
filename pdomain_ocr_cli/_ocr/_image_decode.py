"""Load one image for OCR and enforce the image and chunk resource limits."""

from __future__ import annotations

import warnings
from dataclasses import dataclass
from typing import TYPE_CHECKING

import cv2
import numpy as np
from PIL import Image, UnidentifiedImageError

from pdomain_ocr_cli._ocr._image_limits import (
    MAX_IMAGE_PIXELS,
    ImageLimitError,
    exceeds_chunk_budget,
    read_capped,
    validate_byte_size,
    validate_pixel_count,
)

if TYPE_CHECKING:
    from pathlib import Path
    from typing import Protocol

    from cv2.typing import MatLike

    class _ShapedArray(Protocol):
        @property
        def shape(self) -> tuple[int, ...]: ...


@dataclass(frozen=True, slots=True)
class DecodedImage:
    array: MatLike
    pixels: int


def _header_dimensions(path: Path) -> tuple[int, int] | None:
    try:
        # Suppress Pillow's warning only for this open. Its hard error still
        # counts as a per-image limit violation.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            with Image.open(path) as header:
                return header.size
    except Image.DecompressionBombError as exc:
        raise ImageLimitError(
            f"{path}: decoded image exceeds the {MAX_IMAGE_PIXELS}-pixel limit "
            + f"(Pillow decompression-bomb guard: {exc})"
        ) from exc
    except UnidentifiedImageError:
        # OpenCV may decode formats Pillow does not recognize.
        return None


def _decoded_dimensions(array: _ShapedArray) -> tuple[int, int]:
    # OpenCV's type stub leaves the shape untyped. IMREAD_COLOR returns HWC.
    height, width, _channels = array.shape
    return width, height


def decode_image(path: Path, chunk_pixels: int) -> DecodedImage | None:
    """Decode an OCR image or return None if it must wait for the next chunk."""
    validate_byte_size(path, path.stat().st_size)
    dimensions = _header_dimensions(path)
    if dimensions is not None:
        validate_pixel_count(path, dimensions)
        if exceeds_chunk_budget(chunk_pixels, dimensions):
            return None

    # The file can grow between the stat above and this read.
    raw = read_capped(path)
    try:
        array = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
    except cv2.error as exc:
        if "CV_IO_MAX_IMAGE_PIXELS" not in str(exc):
            raise
        raise ImageLimitError(
            f"{path}: decoded image exceeds the {MAX_IMAGE_PIXELS}-pixel limit "
            + f"(OpenCV decoder cap: {exc})"
        ) from exc
    if array is None:
        raise ValueError("cv2.imdecode returned None -- image bytes are not a valid image format")

    if dimensions is None:
        dimensions = _decoded_dimensions(array)
        validate_pixel_count(path, dimensions)
        if exceeds_chunk_budget(chunk_pixels, dimensions):
            return None
    return DecodedImage(array, dimensions[0] * dimensions[1])
