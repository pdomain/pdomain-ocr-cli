"""CLI text, sidecar, and output transaction tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from _fakes import FakePage

from pdomain_ocr_cli._ocr._artifacts import PageOutputTransaction
from pdomain_ocr_cli._ocr._page_processing import SinglePageDocument


def test_main_save_json_failure_cleans_up_tmp_and_increments_errors(
    mock_heavy_deps, monkeypatch, run_main, single_image, capsys
):
    """If ``SinglePageDocument.to_json_file`` fails mid-write the canonical ``.json``
    must not exist and the sibling tmp must be cleaned up. The error
    counter increments. (B18 atomic-write invariant for the JSON
    sidecar.)
    """
    mock_heavy_deps()
    img, out = single_image

    def partial_write(_document: SinglePageDocument, file_path: str | Path) -> None:
        _ = Path(file_path).write_text("PARTIAL", encoding="utf-8")
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(SinglePageDocument, "to_json_file", partial_write)

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            "--save-json",
            "-o",
            str(out),
            str(img),
        )
    assert exc_info.value.code == 1

    # No canonical JSON, and no leftover stage or temp sibling.
    assert not (out / "page.json").exists()
    assert list(out.glob(".*.stage")) == []
    assert list(out.glob(".*.tmp")) == []
    err = capsys.readouterr().err
    assert "ERROR processing" in err
    assert "No space left on device" in err
    # B19: ``.txt`` is written *after* the json sidecar (and the rest
    # of the per-page artifacts) so a json failure must not leave an
    # orphan ``.txt`` for downstream pipelines that key on its
    # existence to mean "this page completed".
    assert not (out / "page.txt").exists()


def test_main_exception_before_commit_removes_staged_sidecars(
    mock_heavy_deps, monkeypatch, run_main, single_image, capsys
):
    """A failure after a sidecar is staged, and before commit, must not
    leave the ``.stage`` file in the output directory.
    """
    mock_heavy_deps()
    img, out = single_image

    def boom(_self, _path, _text, *, encoding="utf-8"):
        raise RuntimeError("before commit")

    monkeypatch.setattr(PageOutputTransaction, "add_text", boom)

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            "--save-json",
            "-o",
            str(out),
            str(img),
        )
    assert exc_info.value.code == 1
    assert not (out / "page.json").exists()
    assert not (out / "page.txt").exists()
    assert list(out.glob(".*.stage")) == []
    assert "before commit" in capsys.readouterr().err


def test_main_save_json_failure_with_no_tmp_swallows_unlink_error(
    mock_heavy_deps, monkeypatch, run_main, single_image, capsys
):
    """When ``SinglePageDocument.to_json_file`` raises *before* it ever creates
    the sibling tmp, the defensive ``unlink()`` must swallow
    ``FileNotFoundError`` and re-raise the original error. Covers the
    same B18 cleanup branch when no partial tmp ever lands on disk.
    """
    mock_heavy_deps()
    img, out = single_image

    def fail_before_write(_document: SinglePageDocument, _file_path: str | Path) -> None:
        raise RuntimeError("explode before any byte hits disk")

    monkeypatch.setattr(SinglePageDocument, "to_json_file", fail_before_write)

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            "--save-json",
            "-o",
            str(out),
            str(img),
        )
    assert exc_info.value.code == 1
    err = capsys.readouterr().err
    assert "explode before any byte hits disk" in err
    assert not (out / "page.json").exists()


def test_main_txt_promotion_failure_rolls_back_json_sidecar(
    mock_heavy_deps, monkeypatch, run_main, single_image, capsys
):
    """A page's JSON sidecar and final ``.txt`` are promoted through one
    ``PageOutputTransaction``. When the ``.txt`` promotion (the last step)
    fails, the transaction must roll back the already-promoted JSON
    sidecar too, leaving no orphaned sidecar on disk. This drives the real
    ``ocr_to_txt.main()`` write path end to end, not ``PageOutputTransaction``
    in isolation, proving issue #22 is fixed for the shipped CLI.
    """
    mock_heavy_deps()
    img, out = single_image

    real_promote = PageOutputTransaction._promote

    def flaky_promote(self, destination, staged):
        if destination.suffix == ".txt":
            raise OSError("simulated txt promotion failure")
        real_promote(self, destination, staged)

    monkeypatch.setattr(PageOutputTransaction, "_promote", flaky_promote)

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            "--save-json",
            "-o",
            str(out),
            str(img),
        )

    assert exc_info.value.code == 1
    # Neither the (already-promoted) json sidecar nor the failed .txt
    # survive — and no sibling temp/backup file leaks either.
    assert not (out / "page.txt").exists()
    assert not (out / "page.json").exists()
    assert list(out.iterdir()) == []


def test_main_reports_affected_paths_when_rollback_also_fails(
    mock_heavy_deps, monkeypatch, run_main, single_image, capsys
):
    """Spec AC4: when a page's transaction fails *and* its own rollback
    also fails, the operator must see every affected sub-exception on the
    normal ``ERROR processing`` line — not just a bare
    ``artifact promotion and rollback failed (N sub-exceptions)`` summary
    that only expands under ``PD_OCR_DEBUG``.
    """
    mock_heavy_deps()
    img, out = single_image

    real_promote = PageOutputTransaction._promote

    def flaky_promote(self, destination, staged):
        if destination.suffix == ".txt":
            raise OSError("simulated txt promotion failure")
        real_promote(self, destination, staged)

    monkeypatch.setattr(PageOutputTransaction, "_promote", flaky_promote)

    real_unlink = Path.unlink

    def flaky_unlink(self, missing_ok=False):
        if self.suffix == ".json":
            raise OSError("simulated rollback unlink failure")
        real_unlink(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", flaky_unlink)

    with pytest.raises(SystemExit) as exc_info:
        run_main(
            "--no-auto-update-check",
            "--layout-backend",
            "none",
            "--save-json",
            "-o",
            str(out),
            str(img),
        )

    assert exc_info.value.code == 1
    err = capsys.readouterr().err
    assert "ERROR processing" in err
    assert "artifact promotion and rollback failed" in err
    # Both the original failure and the rollback failure are named on the
    # same line, with no PD_OCR_DEBUG needed.
    assert "simulated txt promotion failure" in err
    assert "simulated rollback unlink failure" in err


def test_main_writes_txt_with_layout_disabled(mock_heavy_deps, run_main, single_image):
    ns = mock_heavy_deps()
    img, out = single_image

    run_main(
        "--no-auto-update-check",
        "--layout-backend",
        "none",
        "-o",
        str(out),
        str(img),
    )

    assert (out / "page.txt").read_text() == "FAKE OCR TEXT"
    assert len(ns.captured_docs) == 1


def test_main_save_json_writes_sidecar(mock_heavy_deps, run_main, single_image):
    mock_heavy_deps()
    img, out = single_image

    run_main(
        "--no-auto-update-check",
        "--layout-backend",
        "none",
        "--save-json",
        "-o",
        str(out),
        str(img),
    )

    assert (out / "page.txt").exists()
    payload = json.loads((out / "page.json").read_text(encoding="utf-8"))
    assert set(payload) == {"source_lib", "source_identifier", "source_path", "pages"}
    assert payload["source_lib"] == "pdomain_book_tools"
    assert payload["source_identifier"] == "page.png"
    assert payload["source_path"] == str(img)
    assert isinstance(payload["pages"], list)
    assert len(payload["pages"]) == 1


def test_main_straight_quotes_normalizes(mock_heavy_deps, monkeypatch, run_main, single_image):
    mock_heavy_deps(page=FakePage(text="“hello”—world"))
    img, out = single_image

    run_main(
        "--no-auto-update-check",
        "--layout-backend",
        "none",
        "--straight-quotes",
        "--em-dash-to-double-hyphen",
        "-o",
        str(out),
        str(img),
    )

    assert (out / "page.txt").read_text() == '"hello"--world'


def test_main_empty_page_text_warns(mock_heavy_deps, monkeypatch, run_main, single_image, capsys):
    mock_heavy_deps(page=FakePage(text=""))
    img, out = single_image

    run_main(
        "--no-auto-update-check",
        "--layout-backend",
        "none",
        "-o",
        str(out),
        str(img),
    )

    err = capsys.readouterr().err
    assert "empty text result" in err
    # The .txt is still written (empty).
    assert (out / "page.txt").read_text() == ""


def test_main_writes_recomposed_body_and_caption(mock_heavy_deps, run_main, single_image):
    img, out = single_image
    mock_heavy_deps(page=FakePage(body="The quick brown fox", illustration_caption="Fig 1"))
    run_main("--no-auto-update-check", "--layout-backend", "none", "-o", str(out), str(img))
    text = (out / "page.txt").read_text()
    assert text.startswith("The quick brown fox")
    assert "Fig 1" in text


def test_main_directory_input_recursive_mirrors_to_output(
    mock_heavy_deps, monkeypatch, run_main, tmp_path
):
    import shutil
    from pathlib import Path

    fixtures_dir = Path(__file__).parents[1] / "fixtures"
    title_image = fixtures_dir / "title_page_001.png"

    mock_heavy_deps()
    src_root = tmp_path / "src"
    nested = src_root / "ch1"
    nested.mkdir(parents=True)
    a = src_root / "page1.png"
    b = nested / "page2.png"
    shutil.copy(title_image, a)
    shutil.copy(title_image, b)
    out = tmp_path / "out"

    run_main(
        "--no-auto-update-check",
        "--layout-backend",
        "none",
        "--recursive",
        "-o",
        str(out),
        str(src_root),
    )

    assert (out / "page1.txt").read_text() == "FAKE OCR TEXT"
    assert (out / "ch1" / "page2.txt").read_text() == "FAKE OCR TEXT"
