"""Reorganize an OCR page and publish its output files."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

from pdomain_ocr_cli._ocr._artifacts import PageOutputTransaction, recover_stale_outputs
from pdomain_ocr_cli._ocr._pipeline import (
    apply_text_normalizations,
    diagnostic_output_paths,
    format_drops_warning,
    format_noise_drop_warning,
    illustration_crop_path,
    iter_crop_regions,
    upright_layout_source,
    write_diagnostic_snapshots,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from pdomain_ocr_cli._ocr._batch_plan import PageJob
    from pdomain_ocr_cli._ocr._policy import RunPolicy

    ValidateWordPreservation = Callable[[list[object], list[object]], list[str]]


class _LayoutRegion(Protocol):
    L: int
    R: int
    T: int
    B: int
    type: object
    confidence: float


class _PageLayout(Protocol):
    regions: Sequence[_LayoutRegion]
    inference_ms: int | float


class LayoutDetector(Protocol):
    def detect(self, source: object) -> _PageLayout: ...


class OcrPage(Protocol):
    text: str | None
    words: Sequence[object]
    diagnostic_pure_ocr: object
    diagnostic_post_noise_removal: object

    def reorganize_page(
        self,
        *,
        layout: _PageLayout | None = ...,
        drop_layout_words: bool = ...,
        emit_illustration_placeholders: bool = ...,
    ) -> None: ...


class _CropImage(Protocol):
    size: int

    def __getitem__(self, key: tuple[slice, slice]) -> _CropImage: ...


class _BytesConvertible(Protocol):
    def __bytes__(self) -> bytes: ...


class ImageEncoder(Protocol):
    def imencode(self, ext: str, image: _CropImage) -> tuple[bool, _BytesConvertible]: ...


class _PageProcessingArgs(Protocol):
    save_json: bool
    straight_quotes: bool
    em_dash_to_double_hyphen: bool
    layout_confidence: float


class SinglePageDocument:
    """Write the same JSON envelope as a book-tools document."""

    _page: OcrPage
    _image_path: Path

    def __init__(self, page: OcrPage, image_path: Path) -> None:
        self._page = page
        self._image_path = image_path

    def to_json_file(self, file_path: str | Path) -> None:
        def empty_page() -> dict[str, object]:
            return {}

        to_dict: Callable[[], object] = getattr(self._page, "to_dict", empty_page)
        page_dict = to_dict()
        envelope = {
            "source_lib": "pdomain_book_tools",
            "source_identifier": self._image_path.name,
            "source_path": str(self._image_path),
            "pages": [page_dict],
        }
        with Path(file_path).open("w", encoding="utf-8") as stream:
            json.dump(envelope, stream, ensure_ascii=False, indent=2)


def _reorganize_page(
    page: OcrPage,
    layout: _PageLayout | None,
    *,
    image_name: str,
    policy: RunPolicy,
    validate_word_preservation: ValidateWordPreservation | None,
) -> None:
    reorganize_page = page.reorganize_page
    pre_reorg_words = list(page.words) if policy.validate_reorg else []
    if not policy.do_reorg:
        return
    if layout is not None:
        reorganize_page(
            layout=layout,
            drop_layout_words=policy.drop_layout_words,
            emit_illustration_placeholders=policy.emit_illustration_placeholders,
        )
    else:
        reorganize_page(
            drop_layout_words=policy.drop_layout_words,
            emit_illustration_placeholders=policy.emit_illustration_placeholders,
        )

    # The warning also applies when diagnostic snapshots are unavailable.
    dropped_words: Sequence[object] | None = getattr(page, "diagnostic_noise_dropped_words", None)
    if dropped_words:
        for line in format_noise_drop_warning(
            list(dropped_words),
            image_name,
            diagnostic_flag_name="--save-json --save-reorganization-diagnostics",
        ):
            _ = sys.stderr.write(f"{line}\n")

    if validate_word_preservation is not None:
        drops = validate_word_preservation(pre_reorg_words, list(page.words))
        for line in format_drops_warning(drops, image_name):
            _ = sys.stderr.write(f"{line}\n")


def _stage_crops(
    transaction: PageOutputTransaction,
    job: PageJob,
    layout: _PageLayout,
    source_image: object,
    *,
    confidence: float,
    illustration_deps: tuple[ImageEncoder, set[object]],
) -> list[str]:
    encoder, crop_types = illustration_deps
    paths: list[str] = []
    # The decoder and OCR runtime supply the sliceable image through an untyped boundary.
    image = cast("_CropImage", source_image)
    for crop_index, region in iter_crop_regions(layout.regions, confidence, crop_types):
        crop = image[max(0, region.T) : max(0, region.B), max(0, region.L) : max(0, region.R)]
        if crop.size == 0:
            continue
        crop_path = illustration_crop_path(job.dest_dir, job.image_path.stem, crop_index)
        ok, encoded = encoder.imencode(".jpg", crop)
        if not ok:
            _ = sys.stderr.write(f"WARNING: cv2.imencode failed for {crop_path}\n")
            continue
        transaction.add_bytes(crop_path, bytes(encoded))
        paths.append(str(crop_path))
    return paths


def process_page(
    job: PageJob,
    page: OcrPage,
    source_array: object,
    *,
    args: _PageProcessingArgs,
    policy: RunPolicy,
    layout_detector: LayoutDetector | None,
    validate_word_preservation: ValidateWordPreservation | None,
    illustration_deps: tuple[ImageEncoder, set[object]] | None,
    debug_file: Path | None,
    stale_outputs: dict[Path, list[Path]],
) -> list[str]:
    """Process a page and return its sidecar labels in CLI display order."""
    image_path = job.image_path
    layout = None
    layout_source: object = image_path
    if layout_detector is not None:
        page_image: object = getattr(page, "cv2_numpy_page_image", None)
        rotation_degrees: object = getattr(page, "ocr_rotation_degrees", None)
        layout_source = upright_layout_source(
            image_path, source_array, page_image=page_image, rotation_degrees=rotation_degrees
        )
        layout = layout_detector.detect(layout_source)
        _ = sys.stdout.write(
            f"  layout: {len(layout.regions)} regions ({layout.inference_ms} ms)\n"
        )
        _ = sys.stdout.flush()

    _reorganize_page(
        page,
        layout,
        image_name=image_path.name,
        policy=policy,
        validate_word_preservation=validate_word_preservation,
    )
    text = apply_text_normalizations(
        page.text,
        straight_quotes=args.straight_quotes,
        em_dash_to_double_hyphen=args.em_dash_to_double_hyphen,
    )
    if not text:
        _ = sys.stderr.write(f"WARNING: empty text result for {image_path}\n")

    extra_paths: list[str] = []
    transaction = PageOutputTransaction()
    try:
        if args.save_json:
            doc = SinglePageDocument(page, image_path)
            transaction.add_via_writer(job.json_path, doc.to_json_file)
            extra_paths.append(str(job.json_path))
        if policy.want_diagnostic_export:
            diag_paths = diagnostic_output_paths(job.json_path, job.txt_path)
            written, notes = write_diagnostic_snapshots(
                page,
                pure_ocr_json=diag_paths["pure_ocr_json"],
                pure_ocr_txt=diag_paths["pure_ocr_txt"],
                post_noise_json=diag_paths["post_noise_json"],
                post_noise_txt=diag_paths["post_noise_txt"],
            )
            for note in notes:
                _ = sys.stderr.write(f"WARNING: {image_path.name}: {note}\n")
            extra_paths.extend(str(path) for path in written)
        if debug_file is not None:
            extra_paths.append(f"layout-debug: {debug_file}")

        if illustration_deps is not None and layout is not None:
            extra_paths.extend(
                _stage_crops(
                    transaction,
                    job,
                    layout,
                    source_array if layout_source is image_path else layout_source,
                    confidence=args.layout_confidence,
                    illustration_deps=illustration_deps,
                )
            )

        # Promote the text last so its presence can signal that the page completed.
        transaction.add_text(job.txt_path, text)
        for destination in transaction.destinations:
            for note in recover_stale_outputs(destination, stale_outputs.pop(destination, [])):
                _ = sys.stderr.write(f"WARNING: {note}\n")
        transaction.commit()
    except BaseException:
        transaction.abort()
        raise

    for warning in transaction.cleanup_warnings:
        _ = sys.stderr.write(f"WARNING: {warning}\n")
    return extra_paths
