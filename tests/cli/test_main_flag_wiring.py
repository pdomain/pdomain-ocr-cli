"""Flag-wiring tests for ocr_to_txt.main() with heavy deps mocked."""

from __future__ import annotations

from typing import TYPE_CHECKING

from _fakes import FakePage

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path
    from types import SimpleNamespace


def test_main_no_reorganization_writes_raw_text(
    mock_heavy_deps: Callable[..., SimpleNamespace],
    run_main: Callable[..., None],
    single_image: tuple[Path, Path],
) -> None:
    mock_heavy_deps(page=FakePage(text="RAW OCR TEXT", body="REORGANIZED TEXT"))
    img, out = single_image

    run_main(
        "--no-auto-update-check",
        "--layout-backend",
        "none",
        "--no-reorganization",
        "-o",
        str(out),
        str(img),
    )

    assert (out / "page.txt").read_text(encoding="utf-8") == "RAW OCR TEXT"


def test_main_default_keeps_layout_word_in_output(mock_heavy_deps, run_main, single_image):
    """Default invocation preserves layout words in output (not relabeled).

    By default the CLI must preserve all words — layout words appear inline,
    not as [layout: ...] role-labels.
    """
    img, out = single_image
    mock_heavy_deps(page=FakePage(body="BODY", layout_word="FOOTNOTE"))

    run_main("--no-auto-update-check", "--layout-backend", "none", "-o", str(out), str(img))

    text = (out / "page.txt").read_text()
    assert "FOOTNOTE" in text
    assert "[layout: FOOTNOTE]" not in text


def test_main_experimental_drop_figure_words_preserves_footnote(
    mock_heavy_deps, run_main, single_image
):
    """``--experimental-drop-figure-words`` relabels layout words, never drops them.

    The no-silent-drops invariant: layout words must appear as [layout: ...]
    role-labels, never silently absent from the output.
    """
    img, out = single_image
    mock_heavy_deps(page=FakePage(body="BODY", layout_word="FOOTNOTE"))

    run_main(
        "--no-auto-update-check",
        "--layout-backend",
        "none",
        "--experimental-drop-figure-words",
        "-o",
        str(out),
        str(img),
    )

    text = (out / "page.txt").read_text()
    assert "[layout: FOOTNOTE]" in text  # role-labeled, never silently dropped


def test_main_default_emits_illustration_placeholder(mock_heavy_deps, run_main, single_image):
    """Default invocation emits [Illustration] placeholder and preserves caption.

    The placeholder block stays on by default; caption text is always preserved
    (no-silent-drops invariant).
    """
    img, out = single_image
    mock_heavy_deps(page=FakePage(body="BODY", illustration_caption="A cat"))

    run_main("--no-auto-update-check", "--layout-backend", "none", "-o", str(out), str(img))

    text = (out / "page.txt").read_text()
    assert "[Illustration]" in text
    assert "A cat" in text


def test_main_no_illustration_placeholders_keeps_caption(mock_heavy_deps, run_main, single_image):
    """``--no-illustration-placeholders`` suppresses placeholder but keeps caption.

    The flag suppresses only the [Illustration] block; caption words survive
    in the output (no-silent-drops invariant).
    """
    img, out = single_image
    mock_heavy_deps(page=FakePage(body="BODY", illustration_caption="A cat"))

    run_main(
        "--no-auto-update-check",
        "--layout-backend",
        "none",
        "--no-illustration-placeholders",
        "-o",
        str(out),
        str(img),
    )

    text = (out / "page.txt").read_text()
    assert "[Illustration]" not in text
    assert "A cat" in text  # caption survives (no-silent-drops)
