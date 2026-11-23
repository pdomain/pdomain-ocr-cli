"""Resolve and load the models and adapters an OCR run needs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from pdomain_ocr_cli._ocr import _hf_models, _runtime
from pdomain_ocr_cli._ocr._runtime import RuntimeSetupError

if TYPE_CHECKING:
    from pdomain_ocr_cli._cli_args import CliArgs
    from pdomain_ocr_cli._ocr._page_processing import (
        ImageEncoder,
        LayoutDetector,
        OcrPage,
        ValidateWordPreservation,
    )
    from pdomain_ocr_cli._ocr._policy import RunPolicy
    from pdomain_ocr_cli._ocr._runtime import RuntimeSession


@dataclass(frozen=True)
class OcrStartup:
    runtime_session: RuntimeSession[OcrPage]
    layout_detector: LayoutDetector | None
    illustration_deps: tuple[ImageEncoder, set[object]] | None
    validate_word_preservation: ValidateWordPreservation | None


def load_ocr_startup(args: CliArgs, policy: RunPolicy) -> OcrStartup:
    try:
        det_path, reco_path = _hf_models.resolve_ocr_models(args)
    except Exception as exc:
        raise RuntimeSetupError(
            f"ERROR resolving OCR model files: {exc}\nCheck the local model paths or remote model source, then retry."
        ) from exc

    layout_descriptor = ""
    if policy.layout_needed:
        try:
            layout_repo, layout_revision, layout_descriptor = _hf_models.resolve_layout_source(args)
            if layout_repo is not None:
                _ = _hf_models.prefetch_layout_files(layout_repo, layout_revision)
        except Exception as exc:
            source = (
                "local layout directory"
                if args.local_layout_dir is not None
                else "layout model source and your connection"
            )
            raise RuntimeSetupError(
                f"ERROR resolving layout model files: {exc}\nCheck the {source}, then retry."
            ) from exc

    print("Importing deep-learning runtime (PyTorch + DocTR)...", flush=True)  # noqa: T201  # CLI output
    device = _runtime.detect_torch_device()

    print("Loading OCR models (detection + recognition)...", flush=True)  # noqa: T201  # CLI output
    try:
        runtime_session = _runtime.create_runtime_session(det_path, reco_path)
    except ImportError as exc:
        raise RuntimeSetupError(f"ERROR: could not import OCR runtime: {exc}") from exc
    except RuntimeError as exc:
        raise RuntimeSetupError(f"ERROR: {exc}") from exc
    print(  # noqa: T201  # CLI output
        f"Detection model loaded:   {_hf_models.det_source_descriptor(args, det_path)} (device={device})"
    )
    print(  # noqa: T201  # CLI output
        f"Recognition model loaded: {_hf_models.reco_source_descriptor(args, reco_path)} (device={device})"
    )

    layout_detector = None
    if policy.layout_needed:
        print("Loading layout model...", flush=True)  # noqa: T201  # CLI output
        try:
            layout_detector = _runtime.load_layout_detector(args, device)
        except (ImportError, OSError, ValueError) as exc:
            raise RuntimeSetupError(f"ERROR: {exc}") from exc
        print(f"Layout model loaded:      {layout_descriptor} (device={device})")  # noqa: T201  # CLI output
    elif policy.layout_configured:
        print("Layout detection skipped (--no-reorganization).")  # noqa: T201  # CLI output
    else:
        print("Layout detection disabled (--layout-backend none).")  # noqa: T201  # CLI output

    illustration_deps = _runtime.load_illustration_deps() if args.extract_illustrations else None
    validate_word_preservation = (
        _runtime.load_validate_word_preservation() if policy.validate_reorg else None
    )
    return OcrStartup(
        runtime_session=runtime_session,
        layout_detector=layout_detector,
        illustration_deps=illustration_deps,
        validate_word_preservation=validate_word_preservation,
    )
