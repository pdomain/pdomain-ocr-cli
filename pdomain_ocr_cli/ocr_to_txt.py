"""CLI: OCR images to .txt using fine-tuned DocTR detection + recognition models.

Usage
-----
Install and run (models download automatically):
    uv tool install git+https://github.com/pdomain/pdomain-ocr-cli
    pdomain-ocr page.png

Run directly without installing:
    uvx --from git+https://github.com/pdomain/pdomain-ocr-cli pdomain-ocr page.png

Multiple images:
    pdomain-ocr page1.png page2.png page3.png

Process a whole directory:
    pdomain-ocr images/

Process a directory tree recursively:
    pdomain-ocr --recursive images/ -o output/

Write output to a specific directory (mirrors input structure for directories):
    pdomain-ocr -o output/ page.png

Also save the reorganized OCR document as JSON alongside the .txt:
    pdomain-ocr --save-json page.png

Options
-------
--model-version REVISION     Use a specific Hugging Face branch, tag, or commit.
--hf-repo REPO_ID            Use a different Hugging Face repo.
--detection / --recognition  Use local .pt files instead of downloading.
--recursive / -r / -R        Recurse into subdirectories.
--straight-quotes            Convert curly quotes to straight ASCII quotes.
--em-dash-to-double-hyphen   Convert em dash to double hyphen (--).
--no-update-check            Skip the background GitHub-tag upgrade-notice request.
                             Also: PD_OCR_NO_UPDATE_CHECK=1 env var.
--no-reorg                   Skip Page.reorganize_page() (raw OCR output).
--save-reorganize-diagnostics
                             With --save-json: also write the pure-OCR and
                             post-noise-removal snapshots as JSON + TXT
                             siblings (six files total per page when
                             combined with --save-json). Old alias:
                             --save-pre-reorg-json.
--validate-reorg             Warn if reorganize_page drops any OCR words.
--experimental-drop-layout-words / --edl
                             [experimental] Enable drop of figure-
                             internal OCR words during reorganize:
                             lines fully inside detected figure regions
                             with no body-text overlap (Step Layout-2b),
                             and figure-internal heuristic noise
                             (Step B2). Default OFF: all OCR words are
                             preserved. Footnote/header/footer/abandoned
                             regions are NEVER dropped, regardless of
                             this flag.
--layout-model {none,contour,pp-doclayout-plus-l}
                             Layout detector backend (default pp-doclayout-plus-l).
--layout-checkpoint PATH     Fine-tuned PP-DocLayout checkpoint (path or HF repo).
--layout-confidence THRESH   Region confidence threshold (default 0.5).
--extract-illustrations      Crop figure/decoration/table regions to i_<stem>_<n>.jpg.
--no-illustration-placeholders
                             Suppress empty figure/decoration/table placeholder
                             blocks in the reorganized output (caption text is
                             still preserved). No effect with --no-reorg.
--layout-debug[-dir]         Write layout debug text alongside outputs.

Downloaded models are cached in ~/.cache/huggingface/hub and reused on
subsequent runs.
"""

from __future__ import annotations

import argparse
import importlib
import os
import shutil as _shutil
import subprocess as _subprocess
import sys
import warnings
from collections import deque
from contextlib import ExitStack
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _installed_version
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

# cv2 reads OPENCV_IO_MAX_IMAGE_PIXELS at import time. Set it before any
# import that can pull cv2 in, and keep a caller's own override.
from pdomain_ocr_cli._image_limits import (
    MAX_IMAGE_PIXELS,
    ImageLimitError,
    exceeds_chunk_budget,
    read_capped,
    validate_byte_size,
    validate_pixel_count,
)

os.environ["OPENCV_IO_MAX_IMAGE_PIXELS"] = os.environ.get(
    "OPENCV_IO_MAX_IMAGE_PIXELS", str(MAX_IMAGE_PIXELS)
)

from pdomain_ocr_cli import _cli_args, _hf_models, _startup_notices
from pdomain_ocr_cli._artifacts import find_stale_outputs
from pdomain_ocr_cli._batch_plan import (
    BatchPlanError,
    build_batch_plan,
)
from pdomain_ocr_cli._batch_plan import (
    collect_images as _collect_images,
)
from pdomain_ocr_cli._hf_models import (
    det_source_descriptor,
    prefetch_default_models,
    prefetch_layout_files,
    reco_source_descriptor,
    resolve_layout_source,
    resolve_ocr_models,
    silence_transformers_load_chatter,
)
from pdomain_ocr_cli._model_security import model_security_warnings
from pdomain_ocr_cli._page_processing import process_page
from pdomain_ocr_cli._pipeline import (
    clear_layout_debug_env,
    setup_layout_debug_env,
    validate_extract_illustrations,
)
from pdomain_ocr_cli._policy import build_run_policy
from pdomain_ocr_cli._runtime import (
    BatchRuntimeError,
    DefaultRuntimeSession,
    RuntimeSession,
)
from pdomain_ocr_cli._update_check import VERSION as _VERSION
from pdomain_ocr_cli._update_check import check_for_update as _check_for_update

# Existing imports and patch points for installers, tests, and downstream callers.
DEFAULT_DET_FILENAME = _hf_models.DEFAULT_DET_FILENAME
DEFAULT_HF_REPO = _hf_models.DEFAULT_HF_REPO
DEFAULT_RECO_FILENAME = _hf_models.DEFAULT_RECO_FILENAME
DEFAULT_LAYOUT_MODEL = _cli_args.DEFAULT_LAYOUT_MODEL
DEFAULT_MODEL_REVISION = _cli_args.DEFAULT_MODEL_REVISION
parse_args = _cli_args.parse_args
shutil = _shutil
subprocess = _subprocess

if TYPE_CHECKING:
    import threading
    from collections.abc import Callable, Sequence

    from pdomain_ocr_cli._batch_plan import PageJob
    from pdomain_ocr_cli._cli_args import CliArgs
    from pdomain_ocr_cli._page_processing import (
        ImageEncoder,
        LayoutDetector,
        OcrPage,
        ValidateWordPreservation,
    )


class _FormatsModuleLike(Protocol):
    is_image_file: Callable[[Path], bool]


class _DoctrSupportModuleLike(Protocol):
    get_finetuned_torch_doctr_predictor: Callable[[Path, Path], object]


class _LayoutModuleLike(Protocol):
    get_detector: Callable[..., LayoutDetector]


class _ReorganizeUtilsModuleLike(Protocol):
    validate_word_preservation: ValidateWordPreservation


class _RegionTypeLike(Protocol):
    figure: object
    decoration: object
    table: object


class _LayoutTypesModuleLike(Protocol):
    RegionType: _RegionTypeLike


class _DocumentModuleLike(Protocol):
    Document: object


class _SingleImageDocResultLike(Protocol):
    """Minimal surface of the Document returned by from_image_ocr_via_doctr."""

    pages: Sequence[OcrPage]


class _DocumentClassLike(Protocol):
    from_image_ocr_via_doctr: Callable[..., tuple[_SingleImageDocResultLike, int]]


def _load_is_image_file() -> Callable[[Path], bool]:
    module = cast(
        "_FormatsModuleLike",
        cast("object", importlib.import_module("pdomain_book_tools.image_processing.formats")),
    )
    return module.is_image_file


_IS_IMAGE_FILE = _load_is_image_file()


def _detect_torch_device() -> str:
    """Pick the best available torch device for the layout model."""
    try:
        import torch
    except ImportError:
        return "cpu"

    cuda = getattr(torch, "cuda", None)
    cuda_is_available = getattr(cuda, "is_available", None)
    if callable(cuda_is_available) and cast("Callable[[], bool]", cuda_is_available)():
        return "cuda"

    backends = getattr(torch, "backends", None)
    mps = getattr(backends, "mps", None)
    mps_is_available = getattr(mps, "is_available", None)
    if callable(mps_is_available) and cast("Callable[[], bool]", mps_is_available)():
        return "mps"
    return "cpu"


# ---------------------------------------------------------------------------
# Lazy-import indirection — the only purpose of these tiny wrappers is to
# give tests a single attribute to ``monkeypatch`` so ``main()`` can run end
# to end without loading torch / DocTR / pdomain_book_tools / cv2.
# ---------------------------------------------------------------------------


def _load_predictor(det_path: Path, reco_path: Path) -> object:
    """Import doctr support and build the fine-tuned predictor."""
    module = cast(
        "_DoctrSupportModuleLike",
        cast("object", importlib.import_module("pdomain_book_tools.ocr.doctr_support")),
    )
    return module.get_finetuned_torch_doctr_predictor(det_path, reco_path)


def _load_layout_detector(args: CliArgs, device: str) -> LayoutDetector:
    """Import the layout module and instantiate the configured detector."""
    _ = silence_transformers_load_chatter()
    module = cast(
        "_LayoutModuleLike", cast("object", importlib.import_module("pdomain_book_tools.layout"))
    )

    return module.get_detector(
        args.layout_model,
        device=device,
        confidence=args.layout_confidence,
        checkpoint_path=args.layout_checkpoint,
    )


def _load_validate_word_preservation() -> ValidateWordPreservation:
    """Return the ``validate_word_preservation`` reorganize-checker."""
    module = cast(
        "_ReorganizeUtilsModuleLike",
        cast("object", importlib.import_module("pdomain_book_tools.ocr.reorganize_page_utils")),
    )
    return module.validate_word_preservation


def _load_illustration_deps() -> tuple[ImageEncoder, set[object]]:
    """Return ``(cv2_module, crop_types_set)`` used during illustration cropping."""
    cv2_module = cast("ImageEncoder", cast("object", importlib.import_module("cv2")))
    types_module = cast(
        "_LayoutTypesModuleLike",
        cast("object", importlib.import_module("pdomain_book_tools.layout.types")),
    )
    region_type = types_module.RegionType
    figure = region_type.figure
    decoration = region_type.decoration
    table = region_type.table
    return cv2_module, {figure, decoration, table}


def _pick_device() -> str:
    """Return the hardware device string via ``pdomain_ops.gpu.device.pick_device``."""
    module = cast(
        "object",
        importlib.import_module("pdomain_ops.gpu.device"),
    )
    fn = cast("Callable[[], str]", module.pick_device)  # pyright: ignore[reportAttributeAccessIssue]  # module loaded via importlib; attrs not visible to type checker
    return fn()


def _run_doctr_batch(
    images: list[object],
    *,
    predictor: object,
    device: str,
    build_smaller: Callable[[int, int], object] | None = None,
    source_identifiers: list[str] | None = None,
) -> list[OcrPage | None]:
    """Delegate to ``pdomain_ops.gpu.doctr_batch.run_doctr_batch``.

    This thin wrapper is the monkeypatch seam for unit tests: tests replace
    ``_run_doctr_batch`` without needing to touch the ops library.
    """
    module = cast(
        "object",
        importlib.import_module("pdomain_ops.gpu.doctr_batch"),
    )
    fn = cast(
        "Callable[..., list[OcrPage | None]]",
        module.run_doctr_batch,  # pyright: ignore[reportAttributeAccessIssue]  # module loaded via importlib; attrs not visible to type checker
    )
    try:
        return fn(
            images,
            predictor=predictor,
            device=device,
            build_smaller=build_smaller,
            source_identifiers=source_identifiers,
        )
    except AttributeError as exc:
        if "from_images_ocr_via_doctr" not in str(exc):
            raise
        return _run_doctr_batch_single_image_compat(
            images,
            predictor=predictor,
            source_identifiers=source_identifiers,
        )


def _run_doctr_batch_single_image_compat(
    images: Sequence[object],
    *,
    predictor: object,
    source_identifiers: Sequence[str] | None,
) -> list[OcrPage | None]:
    """Single-image fallback path when the batch OCR entry point is unavailable.

    Uses per-image ``Document.from_image_ocr_via_doctr``. book-tools 0.17+ returns
    ``(document, rotation_degrees)``. The angle is stored on the page as
    ``ocr_rotation_degrees`` so layout and crops use the same upright image.
    """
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
    document = cast(
        "_DocumentClassLike",
        module.Document,
    )
    from_image = document.from_image_ocr_via_doctr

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
            setattr(page, "ocr_rotation_degrees", rotation)  # noqa: B010  # protocol has no rotation field; keep the OCR angle for layout
        pages.append(page)
    return pages


def _create_runtime_session(det_path: Path, reco_path: Path) -> RuntimeSession[OcrPage]:
    predictor = _load_predictor(det_path, reco_path)
    if predictor is None:
        raise RuntimeError("failed to load models.")
    return DefaultRuntimeSession(
        predictor=predictor,
        device=_pick_device(),
        runner=_run_doctr_batch,
    )


def _start_update_check_thread(disabled: bool) -> threading.Thread | None:
    """Spawn the background GitHub-tag check unless suppressed."""
    return _startup_notices.start_update_check_thread(
        disabled=disabled,
        check_for_update=_check_for_update,
    )


def _env_truthy(name: str) -> bool:
    """True if the env var is set to a truthy value (1/true/yes/on, case-insensitive)."""
    return _startup_notices.env_truthy(name)


# ---------------------------------------------------------------------------
# GPU-availability nudge
# ---------------------------------------------------------------------------
# Process-cached so a test or a caller invoking ``main()`` repeatedly never
# re-runs the (potentially) blocking ``nvidia-smi`` subprocess. The cache
# is busted across processes (CLI restart) — that's the right granularity
# because hardware doesn't change mid-run.
_GPU_NUDGE_CACHE = _startup_notices.GPU_NUDGE_CACHE


def _should_nudge_gpu_install() -> bool:
    """Return True if a one-line "GPU available, but installed CPU-only" nudge should fire.

    Logic:
    1. ``PD_OCR_NO_GPU_NUDGE=1`` short-circuits to False (user opt-out).
    2. If PyTorch reports CUDA, the OCR GPU build is already installed — no nudge.
    3. Otherwise, check whether ``nvidia-smi`` exists AND exits 0 within 2s.
       If yes, the host has a GPU but PyTorch is the CPU build → nudge.
    4. Any unexpected error in the probe path swallows silently and returns
       False — a printing-helper bug must never break ``pdomain-ocr`` itself.

    The result is cached for the life of the process (see ``_GPU_NUDGE_CACHE``)
    so that callers invoking ``main()`` more than once (e.g. in a test loop)
    do not re-spawn ``nvidia-smi``.
    """
    return _startup_notices.should_nudge_gpu_install(cache=_GPU_NUDGE_CACHE)


def _maybe_print_gpu_nudge() -> None:
    """Print the one-line GPU-install nudge to stderr when applicable.

    Wraps ``_should_nudge_gpu_install`` so the print site is also
    bullet-proof against unexpected errors (it never raises).
    """
    _startup_notices.maybe_print_gpu_nudge(should_nudge=_should_nudge_gpu_install)


def collect_images(inputs: list[str], recursive: bool) -> list[Path]:
    """Expand files and directories into deduplicated image paths."""
    return _collect_images(inputs, recursive, is_image_file=_IS_IMAGE_FILE)


def _format_error_detail(exc: BaseException) -> str:
    """Render a per-image error, including each path in an exception group.

    A commit that fails and then fails to roll back raises a
    ``BaseExceptionGroup`` whose own text omits the affected paths. Each
    sub-exception is an ``OSError`` whose text includes the filename.
    """
    if isinstance(exc, BaseExceptionGroup):
        details = "; ".join(str(sub) for sub in exc.exceptions)
        return f"{exc.message}: {details}"
    return str(exc)


def _download_models(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="pdomain-ocr download-models",
        description="Cache the default detection, recognition, and layout files.",
    )
    _ = parser.parse_args(argv)
    try:
        prefetch_default_models(revision=DEFAULT_MODEL_REVISION, layout_model=DEFAULT_LAYOUT_MODEL)
    except Exception as exc:  # noqa: BLE001  # Report download failures at the CLI boundary.
        print(f"Could not download default models: {exc}", file=sys.stderr)  # noqa: T201
        return 1
    print("Default OCR and layout models are cached.")  # noqa: T201
    return 0


def main() -> None:
    """Entry point for the ``pdomain-ocr`` CLI command."""
    if sys.argv[1:2] == ["uninstall"] and not Path("uninstall").exists():
        from pdomain_ocr_cli._terminal_uninstall import run_terminal_uninstall

        raise SystemExit(run_terminal_uninstall(sys.argv[2:]))
    if sys.argv[1:] == ["--check-runtime"]:
        from pdomain_ocr_cli._self_update import check_runtime

        raise SystemExit(check_runtime())
    if sys.argv[1:2] == ["update"] and (
        not Path("update").exists()
        or sys.argv[2:3] in (["--check"], ["--yes"], ["--auto-check"], ["--help"], ["-h"])
    ):
        from pdomain_ocr_cli._self_update import run_update

        raise SystemExit(run_update(sys.argv[2:]))
    with ExitStack() as installation:
        live = Path(sys.prefix).resolve()
        if (
            not (
                sys.argv[1:] == ["--version"] and os.environ.get("PDOMAIN_OCR_UPDATE_PROBE") == "1"
            )
            and live.name == "pdomain-ocr-cli"
            and (
                (live / "uv-receipt.toml").is_file()
                or (live.parent / ".pdomain-ocr-cli.in-use.lock").exists()
            )
        ):
            from pdomain_ocr_cli._update_worker import hold_installation

            try:
                _ = installation.enter_context(hold_installation(live))
                installed_version = _installed_version("pdomain-ocr-cli")
            except (OSError, PackageNotFoundError, ValueError) as error:
                print(f"ERROR: {error}", file=sys.stderr)  # noqa: T201  # CLI output
                raise SystemExit(1) from error
            if installed_version != _VERSION:
                print(  # noqa: T201  # CLI output
                    "ERROR: pdomain-ocr changed during startup. Run the command again.",
                    file=sys.stderr,
                )
                raise SystemExit(1)
        if sys.argv[1:2] == ["download-models"]:
            raise SystemExit(_download_models(sys.argv[2:]))
        _run_ocr()


def _run_ocr() -> None:
    raw_args = parse_args()
    args = _cli_args.coerce_cli_args(raw_args)

    validate_extract_illustrations(args)
    policy = build_run_policy(args)
    for warning in policy.warnings:
        print(warning, file=sys.stderr)  # noqa: T201  # CLI output
    for warning in model_security_warnings(args):
        print(warning, file=sys.stderr)  # noqa: T201  # CLI output

    output_dir = Path(args.output_dir) if args.output_dir else None
    try:
        batch_plan = build_batch_plan(
            inputs=args.inputs,
            recursive=args.recursive,
            output_dir=output_dir,
            is_image_file=_IS_IMAGE_FILE,
            batch_pages=args.batch_pages,
            layout_debug=policy.layout_debug_announced,
            layout_debug_dir=(
                Path(args.layout_debug_dir)
                if policy.layout_debug_announced and args.layout_debug_dir
                else None
            ),
        )
    except BatchPlanError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)  # noqa: T201  # CLI output
        sys.exit(1)

    # Fire version check in background — result printed before first blocking work.
    # Automatic checks require an opt-in unless explicitly requested.
    _update_thread = _start_update_check_thread(
        disabled=_startup_notices.update_check_disabled(args)
    )

    # One-line nudge when an NVIDIA GPU is present but PyTorch is the CPU
    # build. Suppressible via PD_OCR_NO_GPU_NUDGE=1. The probe swallows
    # errors (missing nvidia-smi, a hung subprocess, a broken torch import)
    # so the nudge never breaks the OCR run.
    _maybe_print_gpu_nudge()

    try:
        det_path, reco_path = resolve_ocr_models(args)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001  # normalize all resolver failures to CLI stderr
        print(f"ERROR resolving OCR model files: {exc}", file=sys.stderr)  # noqa: T201  # CLI output
        print("Check the local model paths or remote model source, then retry.", file=sys.stderr)  # noqa: T201
        sys.exit(1)

    layout_repo: str | None = None
    layout_revision: str | None = None
    layout_descriptor = ""
    if policy.layout_needed:
        try:
            layout_repo, layout_revision, layout_descriptor = resolve_layout_source(args)
            if layout_repo is not None:
                _ = prefetch_layout_files(layout_repo, layout_revision)
        except SystemExit:
            raise
        except Exception as exc:  # noqa: BLE001  # normalize all resolver failures to CLI stderr
            print(f"ERROR resolving layout model files: {exc}", file=sys.stderr)  # noqa: T201  # CLI output
            print("Check the layout model source and your connection, then retry.", file=sys.stderr)  # noqa: T201
            sys.exit(1)

    print("Importing deep-learning runtime (PyTorch + DocTR)...", flush=True)  # noqa: T201  # CLI output
    device = _detect_torch_device()

    print("Loading OCR models (detection + recognition)...", flush=True)  # noqa: T201  # CLI output
    try:
        runtime_session = _create_runtime_session(det_path, reco_path)
    except ImportError as e:
        print(f"ERROR: could not import OCR runtime: {e}", file=sys.stderr)  # noqa: T201  # CLI output
        sys.exit(1)
    except RuntimeError as e:
        print(f"ERROR: {e}", file=sys.stderr)  # noqa: T201  # CLI output
        sys.exit(1)
    print(f"Detection model loaded:   {det_source_descriptor(args, det_path)} (device={device})")  # noqa: T201  # CLI output
    print(f"Recognition model loaded: {reco_source_descriptor(args, reco_path)} (device={device})")  # noqa: T201  # CLI output

    layout_detector = None
    if policy.layout_needed:
        print("Loading layout model...", flush=True)  # noqa: T201  # CLI output
        try:
            layout_detector = _load_layout_detector(args, device)
        except (ImportError, ValueError) as e:
            print(f"ERROR: {e}", file=sys.stderr)  # noqa: T201  # CLI output
            sys.exit(1)
        print(f"Layout model loaded:      {layout_descriptor} (device={device})")  # noqa: T201  # CLI output
    elif policy.layout_configured:
        print("Layout detection skipped (--no-reorg).")  # noqa: T201  # CLI output
    else:
        print("Layout detection disabled (--layout-model none).")  # noqa: T201  # CLI output

    illustration_deps = _load_illustration_deps() if args.extract_illustrations else None

    validate_word_preservation = (
        _load_validate_word_preservation() if policy.validate_reorg else None
    )

    # Lazily OCR images in chunks of ``args.batch_pages``.  Each chunk is
    # fed to the runtime session (which owns batch-size sizing and OOM
    # backoff) and returns one book-tools ``Page`` per image in the chunk.
    # Chunking is interleaved with per-page post-processing (via the inner
    # generator loop) so that a ``KeyboardInterrupt`` during post-processing
    # stops the pipeline at the current chunk boundary — subsequent chunks
    # are never OCR'd.
    chunk_size = batch_plan.chunk_size

    errors = 0
    processed = 0
    interrupted = False

    # Outer loop: one chunk at a time.  A ``break`` or propagated
    # ``KeyboardInterrupt`` from the inner per-page loop exits both loops
    # without OCR'ing the remaining chunks.
    def _record_error(img_path: object, exc: BaseException) -> None:
        """Emit per-image error to stderr (and traceback under PD_OCR_DEBUG)."""
        print()  # noqa: T201  # CLI output — close unterminated "Processing X ..." line
        print(  # noqa: T201  # CLI output
            f"ERROR processing {img_path}: {_format_error_detail(exc)}", file=sys.stderr
        )
        if _env_truthy("PD_OCR_DEBUG"):
            import traceback

            traceback.print_exc(file=sys.stderr)

    # cv2 and numpy ship with python-doctr. Import them once here, lazily,
    # so module import does not pull the imaging stack, and do not
    # re-import them on every chunk.
    import cv2
    import numpy as np
    from PIL import Image, UnidentifiedImageError

    outer_break = False
    jobs = batch_plan.jobs
    pending = deque(jobs)
    batch_number = 0
    # Scanned once, before this run stages anything, so its own files are never
    # mistaken for leftovers and a large directory is not rescanned per page.
    stale_outputs = find_stale_outputs(job.dest_dir for job in jobs)
    while pending and not outer_break:
        batch_number += 1

        # Decode each image in the chunk individually so that a corrupt image
        # is caught here — as a per-image error — rather than inside
        # ``_run_doctr_batch`` where it would abort the entire chunk.

        survivor_jobs: list[PageJob] = []
        survivor_arrays: list[object] = []
        survivor_ids: list[str] = []
        survivor_pixels = 0
        slots = chunk_size
        while pending and slots:
            job = pending.popleft()
            slots -= 1
            img_path = job.image_path
            try:
                # Reject oversized inputs before decode: byte size from stat,
                # then pixel count from the Pillow header. Pillow's
                # decompression-bomb warning is suppressed only for this open.
                # Its hard error is reported as the same per-file limit.
                validate_byte_size(img_path, img_path.stat().st_size)
                dimensions: tuple[int, int] | None
                try:
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore", Image.DecompressionBombWarning)
                        with Image.open(img_path) as header:
                            dimensions = header.size
                except Image.DecompressionBombError as exc:
                    raise ImageLimitError(
                        f"{img_path}: decoded image exceeds the {MAX_IMAGE_PIXELS}-pixel limit "
                        + f"(Pillow decompression-bomb guard: {exc})"
                    ) from exc
                except UnidentifiedImageError:
                    # Pillow does not recognize the format. cv2 may still
                    # decode it; the decoded array is checked below.
                    dimensions = None
                if dimensions is not None:
                    validate_pixel_count(img_path, dimensions)
                    if exceeds_chunk_budget(survivor_pixels, dimensions):
                        pending.appendleft(job)
                        break
                # The file can grow between the stat above and this read.
                raw = read_capped(img_path)
                try:
                    arr = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
                except cv2.error as exc:
                    # cv2 raises, rather than returning None, when the image
                    # exceeds OPENCV_IO_MAX_IMAGE_PIXELS. Name the path and
                    # this CLI's limit. Any other cv2.error stays as-is.
                    if "CV_IO_MAX_IMAGE_PIXELS" not in str(exc):
                        raise
                    raise ImageLimitError(
                        f"{img_path}: decoded image exceeds the {MAX_IMAGE_PIXELS}-pixel limit "
                        + f"(OpenCV decoder cap: {exc})"
                    ) from exc
                if arr is None:
                    raise ValueError(  # noqa: TRY301  # raise inside try is intentional: outer except unifies all decode failures
                        "cv2.imdecode returned None -- image bytes are not a valid image format"
                    )
                if dimensions is None:
                    height, width, _channels = cast("tuple[int, int, int]", arr.shape)
                    dimensions = (width, height)
                    validate_pixel_count(img_path, dimensions)
                    if exceeds_chunk_budget(survivor_pixels, dimensions):
                        pending.appendleft(job)
                        break
            except Exception as e:  # noqa: BLE001  # per-image decode error: catch all, report, continue
                # Print the "Processing X ..." prefix here (for decode failures)
                # so that each failed image's output stays on its own terminated
                # line before the next image is considered.  For successful
                # decodes we defer the print to the post-processing loop below so
                # the ``Processing X ... -> out.txt`` pattern is preserved.
                print(f"Processing {img_path} ...", end=" ", flush=True)  # noqa: T201  # CLI output
                _record_error(img_path, e)
                errors += 1
                continue
            survivor_jobs.append(job)
            survivor_arrays.append(arr)
            survivor_ids.append(img_path.name)
            survivor_pixels += dimensions[0] * dimensions[1]

        if not survivor_arrays:
            # Every image in this chunk failed at decode; skip the batch call.
            continue

        try:
            chunk_pages = runtime_session.run_batch(
                survivor_arrays,
                source_identifiers=survivor_ids,
            )
        except BatchRuntimeError as exc:
            print(  # noqa: T201  # CLI output
                f"ERROR processing batch {batch_number}: {exc}",
                file=sys.stderr,
            )
            errors += len(survivor_jobs)
            continue
        for job, page, source_arr in zip(survivor_jobs, chunk_pages, survivor_arrays, strict=True):
            img_path = job.image_path
            print(f"Processing {img_path} ...", end=" ", flush=True)  # noqa: T201  # CLI output
            try:
                # Directory creation and debug setup failures belong to this page.
                job.dest_dir.mkdir(parents=True, exist_ok=True)
                debug_file = (
                    setup_layout_debug_env(args, job.dest_dir, img_path.stem)
                    if policy.layout_debug_announced
                    else None
                )
                if page is None:
                    # Close the ``Processing X ...`` line (printed with
                    # end=" ") before the warning so subsequent stdout
                    # doesn't concatenate onto it. Tally as a per-image
                    # error so an all-empty batch exits non-zero rather
                    # than misleading shell scripts that branch on $?.
                    print()  # noqa: T201  # CLI output
                    print(f"WARNING: no pages in result for {img_path}", file=sys.stderr)  # noqa: T201  # CLI output
                    errors += 1
                    continue

                extra_paths = process_page(
                    job,
                    page,
                    source_arr,
                    args=args,
                    policy=policy,
                    layout_detector=layout_detector,
                    validate_word_preservation=validate_word_preservation,
                    illustration_deps=illustration_deps,
                    debug_file=debug_file,
                    stale_outputs=stale_outputs,
                )

                out_path = job.txt_path
                tag = " (no-reorg)" if args.no_reorg else ""
                if extra_paths:
                    print(f"-> {out_path}, {', '.join(extra_paths)}{tag}")  # noqa: T201  # CLI output
                else:
                    print(f"-> {out_path}{tag}")  # noqa: T201  # CLI output
                processed += 1
            except KeyboardInterrupt as exc:
                # ``KeyboardInterrupt`` inherits from ``BaseException`` and so
                # is NOT caught by the ``except Exception`` branch below. Without
                # this branch, Ctrl-C mid-batch escapes the for-loop entirely,
                # skipping the end-of-batch summary, the update-thread join, and
                # the deterministic exit code. (B20)
                print()  # close the unterminated ``Processing X ...`` line  # noqa: T201  # CLI output
                # commit() attaches rollback failures as notes. Print them
                # before the summary so a failed restore is not silent.
                # __notes__ exists only after add_note(); reading it earlier
                # raises AttributeError.
                try:
                    interrupt_notes = exc.__notes__
                except AttributeError:
                    interrupt_notes = []
                for note in interrupt_notes:
                    print(note, file=sys.stderr)  # noqa: T201  # CLI output
                interrupted = True
                outer_break = True
                break
            except Exception as e:  # noqa: BLE001  # per-image error: catch all, report, continue batch
                # ``_record_error`` closes the unterminated ``Processing X ...``
                # stdout line (printed with ``end=" "``) before the stderr
                # message so subsequent output starts on its own line. (B17)
                _record_error(img_path, e)
                errors += 1
            finally:
                clear_layout_debug_env()

    if _update_thread is not None:
        _update_thread.join(timeout=3)
    if interrupted:
        print(  # noqa: T201  # CLI output
            f"Interrupted after {processed}/{len(jobs)} image(s); {errors} error(s) so far.",
            file=sys.stderr,
        )
        sys.exit(130)
    if errors:
        print(f"Done ({errors} error(s)).")  # noqa: T201  # CLI output
        sys.exit(1)
    print("Done.")  # noqa: T201  # CLI output


if __name__ == "__main__":
    main()
