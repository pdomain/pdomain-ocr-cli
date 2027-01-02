"""Argparse coverage beyond ``test_update_check_bypass``.

Confirms defaults, accepted choices, alias handling, and required-input
behavior for the ``pdomain-ocr`` CLI.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest

from pdomain_ocr_cli._ocr._hf_models import (
    DEFAULT_DET_FILENAME,
    DEFAULT_HF_REPO,
    DEFAULT_RECO_FILENAME,
)
from pdomain_ocr_cli.ocr_to_txt import DEFAULT_MODEL_REVISION, parse_args

if TYPE_CHECKING:
    from contextlib import AbstractContextManager


def _argv(*args: str) -> AbstractContextManager[object]:
    return patch("sys.argv", ["pdomain-ocr", *args])


_HELP_OPTIONS = {
    "Inputs and outputs": {
        "--recursive",
        "-r",
        "--output-dir",
        "-o",
        "--save-json",
        "--extract-illustrations",
    },
    "Text normalization": {"--straight-quotes", "--em-dash-to-double-hyphen"},
    "OCR models and batching": {
        "--hf-repo",
        "--hf-revision",
        "--hf-detection-file",
        "--hf-recognition-file",
        "--local-detection-file",
        "--local-recognition-file",
        "--batch-pages",
    },
    "Page layout and reading order": {
        "--layout-backend",
        "--local-layout-dir",
        "--hf-layout-repo",
        "--layout-confidence",
        "--no-reorganization",
        "--no-illustration-placeholders",
    },
    "Diagnostics and experiments": {
        "--validate-reorganization",
        "--save-reorganization-diagnostics",
        "--layout-debug",
        "--layout-debug-dir",
        "--experimental-drop-figure-words",
    },
    "General": {"-h", "--help", "--version", "--no-auto-update-check"},
}


@pytest.mark.parametrize("flag", ["--help", "-h"])
def test_help_groups_options_by_task(flag: str, capsys: pytest.CaptureFixture[str]) -> None:
    with _argv(flag), pytest.raises(SystemExit) as exc:
        parse_args()

    assert exc.value.code == 0
    help_text = capsys.readouterr().out
    sections = re.split(r"^([A-Z].*):$", help_text, flags=re.MULTILINE)
    assert sections[1::2] == [*_HELP_OPTIONS, "Maintenance commands"]
    groups = dict(zip(sections[1::2], sections[2::2], strict=True))
    for title, expected in _HELP_OPTIONS.items():
        declarations = re.findall(r"^  (-\S.*)$", groups[title], flags=re.MULTILINE)
        options = {
            option
            for declaration in declarations
            for option in re.split(r"[, ]+", declaration.split("  ", maxsplit=1)[0])
            if option.startswith("-")
        }
        assert options == expected, title
    assert re.search(r"^  IMAGE_OR_DIR\b", groups["Inputs and outputs"], flags=re.MULTILINE)
    assert "opts in" in groups["Page layout and reading order"]
    assert re.findall(r"^  pdomain-ocr (\S+)", groups["Maintenance commands"], re.MULTILINE) == [
        "download-models",
        "update",
        "update",
        "uninstall",
    ]


def test_defaults_with_single_input():
    with _argv("page.png"):
        args = parse_args()

    assert args.inputs == ["page.png"]
    assert args.output_dir is None
    assert args.save_json is False
    assert args.no_reorg is False
    assert args.save_reorganize_diagnostics is False
    assert args.validate_reorg is False
    assert args.experimental_drop_layout_words is False
    assert args.recursive is False
    assert args.straight_quotes is False
    assert args.em_dash_to_double_hyphen is False
    assert args.extract_illustrations is False
    assert args.no_illustration_placeholders is False
    assert args.layout_debug is False
    assert args.layout_debug_dir is None
    assert args.layout_model == "pp-doclayout-plus-l"
    assert args.local_layout_dir is None
    assert args.hf_layout_repo is None
    assert args.layout_confidence == 0.5
    assert args.hf_repo == DEFAULT_HF_REPO
    assert args.model_version == DEFAULT_MODEL_REVISION
    assert DEFAULT_MODEL_REVISION == "8b7f9b31d55015d16febaa99ae1d42960904028c"
    assert args.det_filename == DEFAULT_DET_FILENAME
    assert args.reco_filename == DEFAULT_RECO_FILENAME
    assert args.detection is None
    assert args.recognition is None


def test_inputs_required():
    with _argv(), pytest.raises(SystemExit):
        parse_args()


def test_multiple_inputs_collected():
    with _argv("a.png", "b.png", "dir/"):
        args = parse_args()
    assert args.inputs == ["a.png", "b.png", "dir/"]


@pytest.mark.parametrize("flag", ["-r", "--recursive"])
def test_recursive_aliases(flag: str) -> None:
    with _argv(flag, "imgs/"):
        args = parse_args()
    assert args.recursive is True


def test_straight_quotes_flag() -> None:
    with _argv("--straight-quotes", "page.png"):
        args = parse_args()
    assert args.straight_quotes is True


def test_em_dash_flag() -> None:
    with _argv("--em-dash-to-double-hyphen", "page.png"):
        args = parse_args()
    assert args.em_dash_to_double_hyphen is True


@pytest.mark.parametrize("choice", ["none", "contour", "pp-doclayout-plus-l"])
def test_layout_backend_choices_accepted(choice: str) -> None:
    with _argv("--layout-backend", choice, "page.png"):
        args = parse_args()
    assert args.layout_model == choice


def test_layout_backend_invalid_choice_rejected(capsys: pytest.CaptureFixture[str]) -> None:
    with _argv("--layout-backend", "fancy-model", "page.png"), pytest.raises(SystemExit):
        parse_args()
    assert "argument --layout-backend: invalid choice" in capsys.readouterr().err


def test_layout_directory_expands_home() -> None:
    with _argv("--local-layout-dir", "~/", "page.png"):
        args = parse_args()
    assert args.local_layout_dir == Path.home()
    assert args.hf_layout_repo is None


def test_layout_sources_are_mutually_exclusive(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with (
        _argv("--local-layout-dir", str(tmp_path), "--hf-layout-repo", "owner/model", "page.png"),
        pytest.raises(SystemExit) as exc,
    ):
        parse_args()
    assert exc.value.code == 2
    assert (
        "--hf-layout-repo: not allowed with argument --local-layout-dir" in capsys.readouterr().err
    )


@pytest.mark.parametrize("regular_file", [False, True], ids=["missing", "file"])
def test_local_layout_source_requires_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], *, regular_file: bool
) -> None:
    checkpoint = tmp_path / "weights"
    if regular_file:
        checkpoint.touch()
    with _argv("--local-layout-dir", str(checkpoint), "page.png"), pytest.raises(SystemExit) as exc:
        parse_args()
    assert exc.value.code == 2
    error = capsys.readouterr().err
    assert "argument --local-layout-dir:" in error
    assert "must be an existing directory" in error


@pytest.mark.parametrize("repo_id", ["owner/sub/repo", "https://huggingface.co/owner/repo", "a..b"])
def test_hf_layout_source_requires_valid_repo_id(
    repo_id: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with _argv("--hf-layout-repo", repo_id, "page.png"), pytest.raises(SystemExit) as exc:
        parse_args()
    assert exc.value.code == 2
    assert "argument --hf-layout-repo: invalid Hugging Face repo ID" in capsys.readouterr().err


def test_hf_layout_source_rejects_shadowing_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    checkpoint = tmp_path / "owner" / "model"
    checkpoint.mkdir(parents=True)
    with _argv("--hf-layout-repo", "owner/model", "page.png"), pytest.raises(SystemExit) as exc:
        parse_args()
    assert exc.value.code == 2
    error = capsys.readouterr().err
    assert "owner/model" in error
    assert "--local-layout-dir" in error
    assert "working directory" in error

    with _argv("--local-layout-dir", "owner/model", "page.png"):
        args = parse_args()
    assert args.local_layout_dir == checkpoint


def test_layout_confidence_parsed_as_float():
    with _argv("--layout-confidence", "0.25", "page.png"):
        args = parse_args()
    assert args.layout_confidence == pytest.approx(0.25)


@pytest.mark.parametrize("boundary", ["0", "0.0", "1", "1.0"])
def test_layout_confidence_accepts_inclusive_bounds(boundary):
    with _argv("--layout-confidence", boundary, "page.png"):
        args = parse_args()
    assert args.layout_confidence == pytest.approx(float(boundary))


@pytest.mark.parametrize(
    "bad",
    ["nan", "NaN", "inf", "-inf", "Infinity", "-1", "-0.0001", "1.0001", "50", "not-a-number"],
)
def test_layout_confidence_rejects_out_of_range_or_nonfinite(bad):
    """B21: argparse must reject nan/inf/negative/>1 with a clear error."""
    with _argv("--layout-confidence", bad, "page.png"), pytest.raises(SystemExit):
        parse_args()


def test_output_dir_alias_short():
    with _argv("-o", "out/", "page.png"):
        args = parse_args()
    assert args.output_dir == "out/"


def test_output_dir_alias_long():
    with _argv("--output-dir", "out/", "page.png"):
        args = parse_args()
    assert args.output_dir == "out/"


def test_save_reorganization_diagnostics_flag() -> None:
    with _argv("--save-json", "--save-reorganization-diagnostics", "page.png"):
        args = parse_args()
    assert args.save_json is True
    assert args.save_reorganize_diagnostics is True


def test_reorganization_flags_are_independent() -> None:
    with _argv("--no-reorganization", "--validate-reorganization", "page.png"):
        args = parse_args()
    assert args.no_reorg is True
    assert args.validate_reorg is True


def test_experimental_drop_figure_words_flag() -> None:
    """Parsed when present; defaults False (verified in test_defaults_with_single_input)."""
    with _argv("--experimental-drop-figure-words", "page.png"):
        args = parse_args()
    assert args.experimental_drop_layout_words is True


def test_extract_illustrations_flag():
    with _argv("--extract-illustrations", "page.png"):
        args = parse_args()
    assert args.extract_illustrations is True


def test_no_illustration_placeholders_flag():
    """``--no-illustration-placeholders`` parses and flips the attribute."""
    with _argv("--no-illustration-placeholders", "page.png"):
        args = parse_args()
    assert args.no_illustration_placeholders is True
    # The flag only flips its own attribute.
    assert args.no_reorg is False
    assert args.extract_illustrations is False


def test_layout_debug_with_explicit_dir():
    with _argv("--layout-debug", "--layout-debug-dir", "dbg/", "page.png"):
        args = parse_args()
    assert args.layout_debug is True
    assert args.layout_debug_dir == "dbg/"


def test_local_pt_model_paths() -> None:
    with _argv(
        "--local-detection-file", "det.pt", "--local-recognition-file", "rec.pt", "page.png"
    ):
        args = parse_args()
    assert args.detection == "det.pt"
    assert args.recognition == "rec.pt"


@pytest.mark.parametrize(
    "option",
    [
        "-R",
        "-d",
        "-g",
        "-sq",
        "-ed",
        "--edl",
        "--save-pre-reorg-json",
        "--model-version",
        "--det-filename",
        "--reco-filename",
        "--detection",
        "--recognition",
        "--layout-model",
        "--layout-checkpoint",
        "--no-reorg",
        "--validate-reorg",
        "--save-reorganize-diagnostics",
        "--experimental-drop-layout-words",
        "--no-update-check",
    ],
)
def test_removed_options_are_rejected(option: str, capsys: pytest.CaptureFixture[str]) -> None:
    with _argv("page.png", option), pytest.raises(SystemExit) as exc:
        parse_args()

    assert exc.value.code == 2
    assert f"unrecognized arguments: {option}" in capsys.readouterr().err


@pytest.mark.parametrize(
    "prefix",
    sorted(
        option[:-1]
        for group in _HELP_OPTIONS.values()
        for option in group
        if option.startswith("--")
    ),
)
def test_long_option_abbreviations_are_rejected(
    prefix: str, capsys: pytest.CaptureFixture[str]
) -> None:
    with _argv("page.png", prefix), pytest.raises(SystemExit) as exc:
        parse_args()

    assert exc.value.code == 2
    assert f"unrecognized arguments: {prefix}" in capsys.readouterr().err


def test_hf_repo_and_revision() -> None:
    with _argv("--hf-repo", "user/repo", "--hf-revision", "v1.2.3", "page.png"):
        args = parse_args()
    assert args.hf_repo == "user/repo"
    assert args.model_version == "v1.2.3"


def test_custom_hf_model_files() -> None:
    with _argv(
        "--hf-detection-file",
        "alt/det.pt",
        "--hf-recognition-file",
        "alt/rec.pt",
        "page.png",
    ):
        args = parse_args()
    assert args.det_filename == "alt/det.pt"
    assert args.reco_filename == "alt/rec.pt"


@pytest.mark.parametrize("bad", ["0", "-1", "not-an-int"])
def test_batch_pages_rejects_non_positive_values(bad, capsys):
    with _argv("--batch-pages", bad, "page.png"), pytest.raises(SystemExit):
        parse_args()

    err = capsys.readouterr().err
    assert "positive integer" in err


def test_version_flag_prints_installed_version(capsys: pytest.CaptureFixture[str]) -> None:
    from pdomain_ocr_cli._updates._update_check import VERSION

    with _argv("--version"), pytest.raises(SystemExit) as exc:
        parse_args()

    assert exc.value.code == 0
    assert capsys.readouterr().out == f"pdomain-ocr {VERSION}\n"
