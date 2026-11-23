from __future__ import annotations

import importlib
from dataclasses import dataclass
from typing import TYPE_CHECKING, Generic, NotRequired, Protocol, TypedDict, TypeVar, cast

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    from pdomain_ocr_cli._cli_args import CliArgs
    from pdomain_ocr_cli._ocr._page_processing import (
        ImageEncoder,
        LayoutDetector,
        OcrPage,
        ValidateWordPreservation,
    )

    class _DoctrSupportModuleLike(Protocol):
        get_finetuned_torch_doctr_predictor: Callable[[Path, Path], object]

    class _LayoutModuleLike(Protocol):
        def get_detector(
            self,
            model: str,
            /,
            *,
            device: str,
            confidence: float,
            checkpoint_path: str | None,
            local_files_only: bool = False,
            trust_remote_checkpoint: bool = False,
        ) -> LayoutDetector: ...

    class _LayoutSourceOptions(TypedDict):
        checkpoint_path: str | None
        local_files_only: NotRequired[bool]
        trust_remote_checkpoint: NotRequired[bool]

    class _ReorganizeUtilsModuleLike(Protocol):
        validate_word_preservation: ValidateWordPreservation

    class _RegionTypeLike(Protocol):
        figure: object
        decoration: object
        table: object

    class _LayoutTypesModuleLike(Protocol):
        RegionType: _RegionTypeLike

    class _DeviceModuleLike(Protocol):
        def pick_device(self) -> str: ...

    class _DoctrBatchModuleLike(Protocol):
        def run_doctr_batch(
            self,
            images: list[object],
            /,
            *,
            predictor: object,
            device: str,
            build_smaller: Callable[[int, int], object] | None,
            source_identifiers: list[str] | None,
        ) -> list[OcrPage | None]: ...

    class _SingleImageOcrPage(OcrPage, Protocol):
        ocr_rotation_degrees: int

    class _SingleImageDocResultLike(Protocol):
        pages: Sequence[_SingleImageOcrPage]

    class _DocumentClassLike(Protocol):
        def from_image_ocr_via_doctr(
            self, image: object, /, *, source_identifier: str, predictor: object
        ) -> tuple[_SingleImageDocResultLike, int]: ...

    class _DocumentModuleLike(Protocol):
        Document: _DocumentClassLike


class RuntimeSetupError(RuntimeError):
    """Raised when runtime startup fails before page processing begins."""


class BatchRuntimeError(RuntimeError):
    """Raised when a batch OCR call fails or returns an invalid shape."""


PageT = TypeVar("PageT")
PageT_co = TypeVar("PageT_co", covariant=True)


class BatchRunner(Protocol[PageT_co]):
    def __call__(
        self,
        images: list[object],
        *,
        predictor: object,
        device: str,
        source_identifiers: list[str],
    ) -> Sequence[PageT_co | None]: ...


class RuntimeSession(Protocol[PageT]):
    predictor: object
    device: str

    def run_batch(
        self,
        images: list[object],
        *,
        source_identifiers: list[str],
    ) -> list[PageT | None]: ...


def validate_batch_result_count(pages: Sequence[object | None], expected: int) -> None:
    if len(pages) != expected:
        raise BatchRuntimeError(f"batch returned {len(pages)} page(s) for {expected} image(s)")


def run_batch_checked(
    runner: BatchRunner[PageT],
    images: list[object],
    *,
    predictor: object,
    device: str,
    source_identifiers: list[str],
) -> list[PageT | None]:
    try:
        pages = list(
            runner(
                images,
                predictor=predictor,
                device=device,
                source_identifiers=source_identifiers,
            )
        )
    except Exception as exc:
        raise BatchRuntimeError(str(exc)) from exc
    validate_batch_result_count(pages, len(images))
    return pages


@dataclass
class DefaultRuntimeSession(Generic[PageT]):
    predictor: object
    device: str
    runner: BatchRunner[PageT]

    def run_batch(
        self,
        images: list[object],
        *,
        source_identifiers: list[str],
    ) -> list[PageT | None]:
        return run_batch_checked(
            self.runner,
            images,
            predictor=self.predictor,
            device=self.device,
            source_identifiers=source_identifiers,
        )


def detect_torch_device() -> str:
    """Pick the best available torch device for the layout model."""
    try:
        import torch
    except ImportError:
        return "cpu"

    cuda: object = getattr(torch, "cuda", None)
    cuda_is_available: object = getattr(cuda, "is_available", None)
    if callable(cuda_is_available) and cast("Callable[[], bool]", cuda_is_available)():
        return "cuda"

    backends: object = getattr(torch, "backends", None)
    mps: object = getattr(backends, "mps", None)
    mps_is_available: object = getattr(mps, "is_available", None)
    if callable(mps_is_available) and cast("Callable[[], bool]", mps_is_available)():
        return "mps"
    return "cpu"


def load_predictor(det_path: Path, reco_path: Path) -> object:
    module = cast(
        "_DoctrSupportModuleLike",
        cast("object", importlib.import_module("pdomain_book_tools.ocr.doctr_support")),
    )
    return module.get_finetuned_torch_doctr_predictor(det_path, reco_path)


def load_layout_detector(args: CliArgs, device: str) -> LayoutDetector:
    from pdomain_ocr_cli._ocr._hf_models import (
        silence_transformers_load_chatter,
        validate_hf_layout_repo,
        validate_local_layout_dir,
    )

    _ = silence_transformers_load_chatter()
    module = cast(
        "_LayoutModuleLike", cast("object", importlib.import_module("pdomain_book_tools.layout"))
    )
    source: _LayoutSourceOptions = {"checkpoint_path": None}
    if args.local_layout_dir is not None:
        validate_local_layout_dir(args.local_layout_dir)
        source = {"checkpoint_path": args.local_layout_dir.as_posix(), "local_files_only": True}
    elif args.hf_layout_repo is not None:
        validate_hf_layout_repo(args.hf_layout_repo)
        source = {"checkpoint_path": args.hf_layout_repo, "trust_remote_checkpoint": True}
    return module.get_detector(
        args.layout_model,
        device=device,
        confidence=args.layout_confidence,
        **source,
    )


def load_validate_word_preservation() -> ValidateWordPreservation:
    module = cast(
        "_ReorganizeUtilsModuleLike",
        cast("object", importlib.import_module("pdomain_book_tools.ocr.reorganize_page_utils")),
    )
    return module.validate_word_preservation


def load_illustration_deps() -> tuple[ImageEncoder, set[object]]:
    cv2_module = cast("ImageEncoder", cast("object", importlib.import_module("cv2")))
    types_module = cast(
        "_LayoutTypesModuleLike",
        cast("object", importlib.import_module("pdomain_book_tools.layout.types")),
    )
    region_type = types_module.RegionType
    return cv2_module, {region_type.figure, region_type.decoration, region_type.table}


def pick_device() -> str:
    module = cast(
        "_DeviceModuleLike", cast("object", importlib.import_module("pdomain_ops.gpu.device"))
    )
    return module.pick_device()


def run_doctr_batch(
    images: list[object],
    *,
    predictor: object,
    device: str,
    build_smaller: Callable[[int, int], object] | None = None,
    source_identifiers: list[str] | None = None,
) -> list[OcrPage | None]:
    module = cast(
        "_DoctrBatchModuleLike",
        cast("object", importlib.import_module("pdomain_ops.gpu.doctr_batch")),
    )
    run_batch = module.run_doctr_batch
    try:
        return run_batch(
            images,
            predictor=predictor,
            device=device,
            build_smaller=build_smaller,
            source_identifiers=source_identifiers,
        )
    except AttributeError as exc:
        if "from_images_ocr_via_doctr" not in str(exc):
            raise
        return run_doctr_batch_single_image_compat(
            images,
            predictor=predictor,
            source_identifiers=source_identifiers,
        )


def run_doctr_batch_single_image_compat(
    images: Sequence[object],
    *,
    predictor: object,
    source_identifiers: Sequence[str] | None,
) -> list[OcrPage | None]:
    """Support book-tools wheels that lack the batch OCR entry point."""
    if source_identifiers is None:
        identifiers = [str(i) for i in range(len(images))]
    else:
        identifiers = list(source_identifiers)
        if len(identifiers) != len(images):
            raise ValueError(
                f"source_identifiers length ({len(identifiers)}) must match images length ({len(images)})"
            )

    module = cast(
        "_DocumentModuleLike",
        cast("object", importlib.import_module("pdomain_book_tools.ocr.document")),
    )
    from_image = module.Document.from_image_ocr_via_doctr
    pages: list[OcrPage | None] = []
    for image, source_identifier in zip(images, identifiers, strict=True):
        doc_result, rotation = from_image(
            image,
            source_identifier=source_identifier,
            predictor=predictor,
        )
        doc_pages = doc_result.pages
        page = doc_pages[0] if doc_pages else None
        if page is not None:
            page.ocr_rotation_degrees = rotation
        pages.append(page)
    return pages


def create_runtime_session(det_path: Path, reco_path: Path) -> RuntimeSession[OcrPage]:
    predictor = load_predictor(det_path, reco_path)
    if predictor is None:
        raise RuntimeError("failed to load models.")
    return DefaultRuntimeSession(
        predictor=predictor,
        device=pick_device(),
        runner=run_doctr_batch,
    )
