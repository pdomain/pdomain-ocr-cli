"""OCR command-line entry point. See `pdomain-ocr --help` for options."""

from __future__ import annotations

import importlib
import os
import sys
from contextlib import ExitStack
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

# cv2 reads OPENCV_IO_MAX_IMAGE_PIXELS at import time. Set it before any
# import that can pull cv2 in, and keep a caller's own override.
from pdomain_ocr_cli._ocr._image_limits import MAX_IMAGE_PIXELS

os.environ["OPENCV_IO_MAX_IMAGE_PIXELS"] = os.environ.get(
    "OPENCV_IO_MAX_IMAGE_PIXELS", str(MAX_IMAGE_PIXELS)
)

from pdomain_ocr_cli import _cli_args, _startup_notices
from pdomain_ocr_cli._ocr import _hf_models

# Existing imports and patch points for installers, tests, and downstream callers.
DEFAULT_DET_FILENAME = _hf_models.DEFAULT_DET_FILENAME
DEFAULT_HF_REPO = _hf_models.DEFAULT_HF_REPO
DEFAULT_RECO_FILENAME = _hf_models.DEFAULT_RECO_FILENAME
DEFAULT_LAYOUT_MODEL = _cli_args.DEFAULT_LAYOUT_MODEL
DEFAULT_MODEL_REVISION = _cli_args.DEFAULT_MODEL_REVISION
parse_args = _cli_args.parse_args
resolve_layout_source = _hf_models.resolve_layout_source
resolve_ocr_models = _hf_models.resolve_ocr_models
_env_truthy = _startup_notices.env_truthy

_LAZY_ATTRS: dict[str, tuple[str, str | None]] = {
    "_VERSION": ("pdomain_ocr_cli._updates._update_check", "VERSION"),
    "_check_for_update": ("pdomain_ocr_cli._updates._update_check", "check_for_update"),
    "_installed_version": ("importlib.metadata", "version"),
    "shutil": ("shutil", None),
    "subprocess": ("subprocess", None),
}

if TYPE_CHECKING:
    import threading
    from collections.abc import Callable
    from types import ModuleType

    _VERSION: str
    _check_for_update: Callable[[], None]
    _installed_version: Callable[[str], str]
    shutil: ModuleType
    subprocess: ModuleType


def __getattr__(name: str) -> object:
    target = _LAZY_ATTRS.get(name)
    if target is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr_name = target
    module = importlib.import_module(module_name)
    return module if attr_name is None else cast("object", getattr(module, attr_name))


def _module_attr(name: str) -> object:
    return cast("object", getattr(sys.modules[__name__], name))


class _FormatsModuleLike(Protocol):
    is_image_file: Callable[[Path], bool]


_IS_IMAGE_FILE_CACHE: list[Callable[[Path], bool]] = []


def _load_is_image_file() -> Callable[[Path], bool]:
    if not _IS_IMAGE_FILE_CACHE:
        module = cast(
            "_FormatsModuleLike",
            cast("object", importlib.import_module("pdomain_book_tools.image_processing.formats")),
        )
        _IS_IMAGE_FILE_CACHE.append(module.is_image_file)
    return _IS_IMAGE_FILE_CACHE[0]


def _default_is_image_file(path: Path) -> bool:
    return _load_is_image_file()(path)


_IS_IMAGE_FILE: Callable[[Path], bool] = _default_is_image_file


def _start_update_check_thread(disabled: bool) -> threading.Thread | None:
    """Spawn the background GitHub-tag check unless suppressed."""
    check_for_update = cast("Callable[[], None]", _module_attr("_check_for_update"))
    return _startup_notices.start_update_check_thread(
        disabled=disabled,
        check_for_update=check_for_update,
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
    from pdomain_ocr_cli._ocr._batch_plan import collect_images as _collect_images

    return _collect_images(inputs, recursive, is_image_file=_IS_IMAGE_FILE)


def _download_models(argv: list[str]) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="pdomain-ocr download-models",
        description="Cache the default detection, recognition, and layout files.",
    )
    _ = parser.parse_args(argv)
    try:
        _hf_models.prefetch_default_models(
            revision=DEFAULT_MODEL_REVISION, layout_model=DEFAULT_LAYOUT_MODEL
        )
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
        from pdomain_ocr_cli._updates._self_update import check_runtime

        raise SystemExit(check_runtime())
    if sys.argv[1:2] == ["update"] and (
        not Path("update").exists()
        or sys.argv[2:3] in (["--check"], ["--yes"], ["--auto-check"], ["--help"], ["-h"])
    ):
        from pdomain_ocr_cli._updates._self_update import run_update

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
            from importlib.metadata import PackageNotFoundError

            from pdomain_ocr_cli._updates._update_worker import hold_installation

            try:
                _ = installation.enter_context(hold_installation(live))
                installed_version_fn = cast(
                    "Callable[[str], str]", _module_attr("_installed_version")
                )
                installed_version = installed_version_fn("pdomain-ocr-cli")
            except (OSError, PackageNotFoundError, ValueError) as error:
                print(f"ERROR: {error}", file=sys.stderr)  # noqa: T201  # CLI output
                raise SystemExit(1) from error
            current_version = cast("str", _module_attr("_VERSION"))
            if installed_version != current_version:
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

    from pdomain_ocr_cli._ocr._batch_plan import BatchPlanError, build_batch_plan
    from pdomain_ocr_cli._ocr._batch_run import run_batch_plan
    from pdomain_ocr_cli._ocr._model_security import model_security_warnings
    from pdomain_ocr_cli._ocr._ocr_startup import load_ocr_startup
    from pdomain_ocr_cli._ocr._pipeline import validate_extract_illustrations
    from pdomain_ocr_cli._ocr._policy import build_run_policy
    from pdomain_ocr_cli._ocr._runtime import RuntimeSetupError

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
        startup = load_ocr_startup(args, policy)
    except RuntimeSetupError as exc:
        print(exc, file=sys.stderr)  # noqa: T201  # CLI output
        raise SystemExit(1) from exc

    result = run_batch_plan(
        batch_plan,
        args=args,
        policy=policy,
        runtime_session=startup.runtime_session,
        layout_detector=startup.layout_detector,
        illustration_deps=startup.illustration_deps,
        validate_word_preservation=startup.validate_word_preservation,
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
