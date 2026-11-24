"""CLI reorganization validation and diagnostic snapshot tests."""

from __future__ import annotations

from unittest.mock import MagicMock

from _fakes import FakePage

from pdomain_ocr_cli._ocr import _runtime


def test_main_save_reorganize_diagnostics_writes_all_six_outputs(
    mock_heavy_deps, monkeypatch, run_main, single_image
):
    """``--save-json --save-reorganization-diagnostics`` writes the post-reorg
    .txt + .json *and* both diagnostic snapshots (pure-OCR + post-noise) as
    JSON and TXT siblings — six files total per page.
    """
    mock_heavy_deps(
        page=FakePage(
            text="POST-REORG TEXT",
            pure_ocr_text="PURE OCR TEXT",
            post_noise_text="POST NOISE TEXT",
        )
    )
    img, out = single_image

    run_main(
        "--no-auto-update-check",
        "--layout-backend",
        "none",
        "--save-json",
        "--save-reorganization-diagnostics",
        "-o",
        str(out),
        str(img),
    )

    # Post-reorganize pair (existing behavior).
    assert (out / "page.txt").read_text() == "POST-REORG TEXT"
    assert (out / "page.json").exists()
    # Pure-OCR snapshot pair (new).
    assert (out / "page.pure-ocr.json").exists()
    assert (out / "page.pure-ocr.txt").read_text() == "PURE OCR TEXT"
    # Post-noise-removal snapshot pair (new).
    assert (out / "page.post-noise.json").exists()
    assert (out / "page.post-noise.txt").read_text() == "POST NOISE TEXT"


def test_main_save_diagnostics_skips_missing_snapshots(
    mock_heavy_deps, monkeypatch, run_main, single_image, capsys
):
    """When the library returns ``None`` snapshots (capture_diagnostics=False),
    the CLI must skip the pure-OCR / post-noise files and emit a clear note,
    not crash.
    """
    # No pure_ocr_text / post_noise_text → snapshots stay None.
    mock_heavy_deps(page=FakePage(text="POST-REORG"))
    img, out = single_image

    run_main(
        "--no-auto-update-check",
        "--layout-backend",
        "none",
        "--save-json",
        "--save-reorganization-diagnostics",
        "-o",
        str(out),
        str(img),
    )

    err = capsys.readouterr().err
    assert "diagnostic_pure_ocr unavailable" in err
    assert "diagnostic_post_noise_removal unavailable" in err
    assert (out / "page.json").exists()
    assert not (out / "page.pure-ocr.json").exists()
    assert not (out / "page.post-noise.json").exists()


def test_main_validate_reorg_invokes_validator(
    mock_heavy_deps, monkeypatch, run_main, single_image
):
    mock_heavy_deps()
    img, out = single_image

    validator = MagicMock(return_value=[])
    monkeypatch.setattr(_runtime, "load_validate_word_preservation", lambda: validator)

    run_main(
        "--no-auto-update-check",
        "--layout-backend",
        "none",
        "--validate-reorganization",
        "-o",
        str(out),
        str(img),
    )

    assert validator.called


def test_main_validate_reorg_loader_called_once_across_images(
    mock_heavy_deps, monkeypatch, run_main, make_images
):
    """The ``_load_validate_word_preservation`` loader must be invoked once
    before the per-image loop — same contract as the other ``_load_*``
    helpers — so monkeypatched test fakes are honored uniformly across all
    images in a multi-image run.
    """
    mock_heavy_deps()
    imgs = make_images(2)
    out = imgs[0].parent / "out"

    loader = MagicMock(return_value=MagicMock(return_value=[]))
    monkeypatch.setattr(_runtime, "load_validate_word_preservation", loader)

    run_main(
        "--no-auto-update-check",
        "--layout-backend",
        "none",
        "--validate-reorganization",
        "-o",
        str(out),
        str(imgs[0]),
        str(imgs[1]),
    )

    assert loader.call_count == 1, (
        f"loader should be hoisted out of the per-image loop "
        f"(called {loader.call_count} times for 2 images)"
    )


def test_main_validate_reorg_warns_on_drops(
    mock_heavy_deps, monkeypatch, run_main, single_image, capsys
):
    mock_heavy_deps()
    img, out = single_image

    monkeypatch.setattr(
        _runtime,
        "load_validate_word_preservation",
        lambda: MagicMock(return_value=["dropped-word [10,20]"]),
    )

    run_main(
        "--no-auto-update-check",
        "--layout-backend",
        "none",
        "--validate-reorganization",
        "-o",
        str(out),
        str(img),
    )

    err = capsys.readouterr().err
    assert "reorganize dropped 1 word(s)" in err
    assert "dropped-word [10,20]" in err
