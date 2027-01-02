"""Argument parsing and typed options for ``pdomain-ocr``."""

from __future__ import annotations

import argparse
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar, cast

from pdomain_ocr_cli._ocr._batch_plan import positive_int
from pdomain_ocr_cli._ocr._hf_models import (
    DEFAULT_DET_FILENAME,
    DEFAULT_HF_REPO,
    DEFAULT_RECO_FILENAME,
    validate_hf_layout_repo,
    validate_local_layout_dir,
)

_FuncT = TypeVar("_FuncT")

if TYPE_CHECKING:
    from typing import override
else:

    def override(func: _FuncT) -> _FuncT:
        return func


class _LazyVersionAction(argparse.Action):
    """Resolve package version only when ``--version`` is passed."""

    def __init__(
        self,
        option_strings: list[str],
        dest: str = argparse.SUPPRESS,
        default: str = argparse.SUPPRESS,
        help: str | None = None,
    ) -> None:
        super().__init__(
            option_strings=option_strings,
            dest=dest,
            default=default,
            nargs=0,
            help=help,
        )

    @override
    def __call__(
        self,
        parser: argparse.ArgumentParser,
        namespace: argparse.Namespace,
        values: object,
        option_string: str | None = None,
    ) -> None:
        _ = (namespace, values, option_string)
        from pdomain_ocr_cli._updates._update_check import VERSION

        _ = sys.stdout.write(f"{parser.prog} {VERSION}\n")
        parser.exit()


# The commit behind the Hugging Face tag v0.7. A tag can be moved; a commit cannot.
DEFAULT_MODEL_REVISION = "8b7f9b31d55015d16febaa99ae1d42960904028c"
DEFAULT_LAYOUT_MODEL = "pp-doclayout-plus-l"


@dataclass
class CliArgs:
    detection: str | None
    recognition: str | None
    hf_repo: str
    model_version: str | None
    det_filename: str
    reco_filename: str
    output_dir: str | None
    save_json: bool
    no_reorg: bool
    save_reorganize_diagnostics: bool
    validate_reorg: bool
    experimental_drop_layout_words: bool
    recursive: bool
    straight_quotes: bool
    em_dash_to_double_hyphen: bool
    extract_illustrations: bool
    no_illustration_placeholders: bool
    layout_debug: bool
    layout_debug_dir: str | None
    layout_model: str
    local_layout_dir: Path | None
    hf_layout_repo: str | None
    layout_confidence: float
    no_update_check: bool
    batch_pages: int
    inputs: list[str]


class ParsedCliArgs(argparse.Namespace):
    def __init__(self) -> None:
        super().__init__()
        self.layout_model: str = DEFAULT_LAYOUT_MODEL
        self.local_layout_dir: Path | None = None
        self.hf_layout_repo: str | None = None


def coerce_cli_args(args: ParsedCliArgs) -> CliArgs:
    return CliArgs(
        detection=cast("str | None", args.detection),
        recognition=cast("str | None", args.recognition),
        hf_repo=cast("str", args.hf_repo),
        model_version=cast("str | None", args.model_version),
        det_filename=cast("str", args.det_filename),
        reco_filename=cast("str", args.reco_filename),
        output_dir=cast("str | None", args.output_dir),
        save_json=cast("bool", args.save_json),
        no_reorg=cast("bool", args.no_reorg),
        save_reorganize_diagnostics=cast("bool", args.save_reorganize_diagnostics),
        validate_reorg=cast("bool", args.validate_reorg),
        experimental_drop_layout_words=cast("bool", args.experimental_drop_layout_words),
        recursive=cast("bool", args.recursive),
        straight_quotes=cast("bool", args.straight_quotes),
        em_dash_to_double_hyphen=cast("bool", args.em_dash_to_double_hyphen),
        extract_illustrations=cast("bool", args.extract_illustrations),
        no_illustration_placeholders=cast("bool", args.no_illustration_placeholders),
        layout_debug=cast("bool", args.layout_debug),
        layout_debug_dir=cast("str | None", args.layout_debug_dir),
        layout_model=args.layout_model,
        local_layout_dir=args.local_layout_dir,
        hf_layout_repo=args.hf_layout_repo,
        layout_confidence=cast("float", args.layout_confidence),
        no_update_check=cast("bool", args.no_update_check),
        batch_pages=cast("int", args.batch_pages),
        inputs=cast("list[str]", args.inputs),
    )


def _confidence_threshold(s: str) -> float:
    """Argparse type for --layout-confidence: finite float in [0.0, 1.0].

    Plain ``type=float`` happily accepts ``nan``, ``inf``, ``-inf``,
    negatives, and values >1. ``nan`` silently disables the crop
    filter (every ``x < nan`` is False, so every region passes);
    ``inf`` / out-of-range values silently produce zero crops. Reject
    these at the CLI boundary with a clear message rather than letting
    them propagate into the layout backend. (B21)
    """
    try:
        v = float(s)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"--layout-confidence must be a finite number in [0, 1]; got {s!r}"
        ) from exc
    if not math.isfinite(v) or not 0.0 <= v <= 1.0:
        raise argparse.ArgumentTypeError(
            f"--layout-confidence must be a finite number in [0, 1]; got {s!r}"
        )
    return v


def _positive_batch_pages(s: str) -> int:
    try:
        return positive_int(s)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _local_layout_dir(value: str) -> Path:
    try:
        path = Path(value).expanduser().absolute()
        validate_local_layout_dir(path)
    except (OSError, RuntimeError, ValueError) as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc
    return path


def _hf_layout_repo(value: str) -> str:
    try:
        validate_hf_layout_repo(value)
    except (OSError, ValueError) as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc
    return value


def parse_args() -> ParsedCliArgs:
    """Parse and return the CLI arguments for ``pdomain-ocr``."""
    p = argparse.ArgumentParser(
        usage="%(prog)s [options] IMAGE_OR_DIR [IMAGE_OR_DIR ...]",
        description="Convert scanned page images to text using OCR.",
        add_help=False,
        allow_abbrev=False,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Maintenance commands:\n"
            "  pdomain-ocr download-models  Cache the default OCR and layout models.\n"
            "  pdomain-ocr update --check   Check for a CLI update.\n"
            "  pdomain-ocr update           Install an update on supported installations.\n"
            "  pdomain-ocr uninstall        Remove a uv tool install on macOS or Linux."
        ),
    )

    input_output = p.add_argument_group("Inputs and outputs")
    _ = input_output.add_argument(
        "inputs",
        nargs="+",
        metavar="IMAGE_OR_DIR",
        help="One or more image files or directories to process.",
    )
    _ = input_output.add_argument(
        "--recursive",
        "-r",
        action="store_true",
        default=False,
        help="Process images in subdirectories too.",
    )
    _ = input_output.add_argument(
        "--output-dir",
        "-o",
        metavar="DIR",
        default=None,
        help="Write output to DIR. By default, write alongside each image.",
    )
    _ = input_output.add_argument(
        "--save-json",
        action="store_true",
        default=False,
        help="Save reorganized OCR as JSON alongside the text. With --no-reorganization, save raw OCR.",
    )
    _ = input_output.add_argument(
        "--extract-illustrations",
        action="store_true",
        default=False,
        help=(
            "Save figure, decoration, and table crops as i_<stem>_<n>.jpg. "
            "Requires an enabled layout backend."
        ),
    )

    normalization = p.add_argument_group("Text normalization")
    _ = normalization.add_argument(
        "--straight-quotes",
        action="store_true",
        default=False,
        help="Convert curly quotes to straight ASCII quotes in the text output.",
    )
    _ = normalization.add_argument(
        "--em-dash-to-double-hyphen",
        action="store_true",
        default=False,
        help="Convert em dashes to double hyphens (--) in the text output.",
    )

    models = p.add_argument_group("OCR models and batching")
    _ = models.add_argument(
        "--hf-repo",
        metavar="REPO_ID",
        default=DEFAULT_HF_REPO,
        help=f"Hugging Face repo to download models from (default: {DEFAULT_HF_REPO}).",
    )
    _ = models.add_argument(
        "--hf-revision",
        dest="model_version",
        metavar="REVISION",
        default=DEFAULT_MODEL_REVISION,
        help=(
            "Revision for the default Hugging Face repo or the one set by --hf-repo. "
            f"Defaults to commit {DEFAULT_MODEL_REVISION}."
        ),
    )
    _ = models.add_argument(
        "--hf-detection-file",
        dest="det_filename",
        metavar="PATH",
        default=DEFAULT_DET_FILENAME,
        help=f"Detection model file in the Hugging Face repo (default: {DEFAULT_DET_FILENAME}).",
    )
    _ = models.add_argument(
        "--hf-recognition-file",
        dest="reco_filename",
        metavar="PATH",
        default=DEFAULT_RECO_FILENAME,
        help=f"Recognition model file in the Hugging Face repo (default: {DEFAULT_RECO_FILENAME}).",
    )
    _ = models.add_argument(
        "--local-detection-file",
        dest="detection",
        metavar="PT_FILE",
        default=None,
        help="Local detection .pt file. Supply both local model files.",
    )
    _ = models.add_argument(
        "--local-recognition-file",
        dest="recognition",
        metavar="PT_FILE",
        default=None,
        help="Local recognition .pt file. Supply both local model files.",
    )
    _ = models.add_argument(
        "--batch-pages",
        type=_positive_batch_pages,
        default=4,
        metavar="N",
        help=(
            "Pages per OCR batch, at least 1 (default: 4). Lower values reduce peak GPU memory use."
        ),
    )

    layout = p.add_argument_group("Page layout and reading order")
    _ = layout.add_argument(
        "--layout-backend",
        dest="layout_model",
        default=DEFAULT_LAYOUT_MODEL,
        choices=["none", "contour", DEFAULT_LAYOUT_MODEL],
        help=(
            f"Layout detector (default: {DEFAULT_LAYOUT_MODEL}). "
            "Choose none to skip layout detection."
        ),
    )
    layout_source = layout.add_mutually_exclusive_group()
    _ = layout_source.add_argument(
        "--local-layout-dir",
        type=_local_layout_dir,
        default=None,
        metavar="DIR",
        help=(
            "Load PP-DocLayout weights from an existing local directory without downloading. "
            f"Requires --layout-backend {DEFAULT_LAYOUT_MODEL}."
        ),
    )
    _ = layout_source.add_argument(
        "--hf-layout-repo",
        type=_hf_layout_repo,
        default=None,
        metavar="REPO_ID",
        help=(
            "Load the latest PP-DocLayout weights from a Hugging Face repo. "
            "Selecting this option opts in to trusting the remote checkpoint. "
            f"Requires --layout-backend {DEFAULT_LAYOUT_MODEL}."
        ),
    )
    _ = layout.add_argument(
        "--layout-confidence",
        type=_confidence_threshold,
        default=0.5,
        metavar="THRESHOLD",
        help="Minimum layout detection confidence, from 0 to 1 (default: 0.5).",
    )
    _ = layout.add_argument(
        "--no-reorganization",
        dest="no_reorg",
        action="store_true",
        default=False,
        help=(
            "Keep the OCR engine's reading order and skip page reorganization. "
            "Layout detection runs only when --extract-illustrations needs it."
        ),
    )
    _ = layout.add_argument(
        "--no-illustration-placeholders",
        action="store_true",
        default=False,
        help=(
            "Omit empty illustration placeholders during reorganization. "
            "Caption text stays in the output."
        ),
    )

    diagnostics = p.add_argument_group("Diagnostics and experiments")
    _ = diagnostics.add_argument(
        "--validate-reorganization",
        dest="validate_reorg",
        action="store_true",
        default=False,
        help="Warn if reorganization drops OCR words. Output is still written.",
    )
    _ = diagnostics.add_argument(
        "--save-reorganization-diagnostics",
        dest="save_reorganize_diagnostics",
        action="store_true",
        default=False,
        help=(
            "Save pure-OCR and post-noise-removal snapshots as JSON and text. "
            "Requires --save-json and reorganization."
        ),
    )
    _ = diagnostics.add_argument(
        "--layout-debug",
        action="store_true",
        default=False,
        help="Write layout debug reports. Requires an enabled layout backend and reorganization.",
    )
    _ = diagnostics.add_argument(
        "--layout-debug-dir",
        metavar="DIR",
        default=None,
        help="Write --layout-debug reports to DIR. Defaults to each image's output directory.",
    )
    _ = diagnostics.add_argument(
        "--experimental-drop-figure-words",
        dest="experimental_drop_layout_words",
        action="store_true",
        default=False,
        help=(
            "Experimental. Allow reorganization to discard OCR words inside figures. "
            "By default, those words are preserved."
        ),
    )

    general = p.add_argument_group("General")
    _ = general.add_argument("-h", "--help", action="help", help="Show this help and exit.")
    _ = general.add_argument(
        "--version",
        action=_LazyVersionAction,
        help="Show the installed version and exit.",
    )
    _ = general.add_argument(
        "--no-auto-update-check",
        dest="no_update_check",
        action="store_true",
        default=False,
        help="Skip automatic update checks for this run. Also set by PD_OCR_NO_UPDATE_CHECK=1.",
    )
    args = ParsedCliArgs()
    _ = p.parse_args(namespace=args)
    if args.layout_model != DEFAULT_LAYOUT_MODEL:
        if args.local_layout_dir is not None:
            p.error(f"--local-layout-dir requires --layout-backend {DEFAULT_LAYOUT_MODEL}")
        if args.hf_layout_repo is not None:
            p.error(f"--hf-layout-repo requires --layout-backend {DEFAULT_LAYOUT_MODEL}")
    return args
