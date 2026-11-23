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
from contextlib import ExitStack
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _installed_version
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

# cv2 reads OPENCV_IO_MAX_IMAGE_PIXELS at import time. Set it before any
# import that can pull cv2 in, and keep a caller's own override.
from pdomain_ocr_cli._image_limits import MAX_IMAGE_PIXELS

os.environ["OPENCV_IO_MAX_IMAGE_PIXELS"] = os.environ.get(
    "OPENCV_IO_MAX_IMAGE_PIXELS", str(MAX_IMAGE_PIXELS)
)

from pdomain_ocr_cli import _cli_args, _hf_models, _runtime, _startup_notices
from pdomain_ocr_cli._batch_plan import (
    BatchPlanError,
    build_batch_plan,
)
from pdomain_ocr_cli._batch_plan import (
    collect_images as _collect_images,
)
from pdomain_ocr_cli._batch_run import run_batch_plan
from pdomain_ocr_cli._hf_models import (
    det_source_descriptor,
    prefetch_default_models,
    prefetch_layout_files,
    reco_source_descriptor,
    resolve_layout_source,
    resolve_ocr_models,
)
from pdomain_ocr_cli._model_security import model_security_warnings
from pdomain_ocr_cli._pipeline import validate_extract_illustrations
from pdomain_ocr_cli._policy import build_run_policy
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
_create_runtime_session = _runtime.create_runtime_session
_detect_torch_device = _runtime.detect_torch_device
_env_truthy = _startup_notices.env_truthy
_load_illustration_deps = _runtime.load_illustration_deps
_load_layout_detector = _runtime.load_layout_detector
_load_validate_word_preservation = _runtime.load_validate_word_preservation

if TYPE_CHECKING:
    import threading
    from collections.abc import Callable


class _FormatsModuleLike(Protocol):
    is_image_file: Callable[[Path], bool]


def _load_is_image_file() -> Callable[[Path], bool]:
    module = cast(
        "_FormatsModuleLike",
        cast("object", importlib.import_module("pdomain_book_tools.image_processing.formats")),
    )
    return module.is_image_file


_IS_IMAGE_FILE = _load_is_image_file()


def _start_update_check_thread(disabled: bool) -> threading.Thread | None:
    """Spawn the background GitHub-tag check unless suppressed."""
    return _startup_notices.start_update_check_thread(
        disabled=disabled,
        check_for_update=_check_for_update,
    )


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

    result = run_batch_plan(
        batch_plan,
        args=args,
        policy=policy,
        runtime_session=runtime_session,
        layout_detector=layout_detector,
        illustration_deps=illustration_deps,
        validate_word_preservation=validate_word_preservation,
    )
    if _update_thread is not None:
        _update_thread.join(timeout=3)
    if result.interrupted:
        print(  # noqa: T201  # CLI output
            f"Interrupted after {result.processed}/{len(batch_plan.jobs)} image(s); {result.errors} error(s) so far.",
            file=sys.stderr,
        )
        sys.exit(130)
    if result.errors:
        print(f"Done ({result.errors} error(s)).")  # noqa: T201  # CLI output
        sys.exit(1)
    print("Done.")  # noqa: T201  # CLI output


if __name__ == "__main__":
    main()
