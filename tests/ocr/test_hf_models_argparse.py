"""Argparse-adapter coverage for :mod:`pdomain_ocr_cli._ocr._hf_models`.

These exercise the partial-input validation in ``resolve_ocr_models``
and the source-descriptor formatting that backs the
"Detection model loaded: …" / "Recognition model loaded: …" CLI lines.

The HF-download path itself lives in :mod:`pdomain_book_tools.hf` and is
tested there; here we only confirm the CLI wrapper passes the right
shape through and formats output the way the user sees it.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from _fakes import hf_args

from pdomain_ocr_cli._ocr import _hf_models
from pdomain_ocr_cli._ocr._hf_models import (
    DEFAULT_DET_FILENAME,
    DEFAULT_HF_REPO,
    det_source_descriptor,
    reco_source_descriptor,
    resolve_layout_source,
    resolve_ocr_models,
)

# --- resolve_ocr_models: partial-input rejection -----------------------------


@pytest.mark.parametrize(
    ("detection", "recognition", "expected_flag"),
    [
        ("det.pt", None, "--local-detection-file"),
        (None, "rec.pt", "--local-recognition-file"),
    ],
    ids=["detection_only", "recognition_only"],
)
def test_resolve_ocr_models_partial_input_exits(
    capsys: pytest.CaptureFixture[str],
    detection: str | None,
    recognition: str | None,
    expected_flag: str,
) -> None:
    with pytest.raises(SystemExit) as exc_info:
        resolve_ocr_models(hf_args(detection=detection, recognition=recognition))
    assert exc_info.value.code == 1
    assert capsys.readouterr().err == (
        f"ERROR: {expected_flag} requires its counterpart. "
        "Provide both --local-detection-file and --local-recognition-file.\n"
    )


def test_resolve_ocr_models_local_pair_passes_through(monkeypatch):
    captured = {}

    def fake_kwargs(**kwargs):
        captured.update(kwargs)
        return Path(kwargs["detection_path"]), Path(kwargs["recognition_path"])

    monkeypatch.setattr(_hf_models, "_resolve_ocr_models_kwargs", fake_kwargs)
    args = hf_args(detection="det.pt", recognition="rec.pt")
    det, reco = resolve_ocr_models(args)
    assert det == Path("det.pt")
    assert reco == Path("rec.pt")
    # The CLI hands paths in as Path() and forwards the repo/version too.
    assert captured["detection_path"] == Path("det.pt")
    assert captured["recognition_path"] == Path("rec.pt")
    assert captured["repo"] == DEFAULT_HF_REPO


def test_resolve_ocr_models_hf_path_forwards_revision(monkeypatch):
    captured = {}

    def fake_kwargs(**kwargs):
        captured.update(kwargs)
        return Path("/cache/det.pt"), Path("/cache/rec.pt")

    monkeypatch.setattr(_hf_models, "_resolve_ocr_models_kwargs", fake_kwargs)
    args = hf_args(model_version="v0.6")
    det, reco = resolve_ocr_models(args)
    assert det == Path("/cache/det.pt")
    assert reco == Path("/cache/rec.pt")
    assert captured["revision"] == "v0.6"
    assert captured["detection_path"] is None
    assert captured["recognition_path"] is None


def test_resolve_ocr_models_translates_filenotfound(monkeypatch, capsys):
    def fake_kwargs(**kwargs):
        raise FileNotFoundError("no such revision: bogus")

    monkeypatch.setattr(_hf_models, "_resolve_ocr_models_kwargs", fake_kwargs)
    args = hf_args(model_version="bogus")
    with pytest.raises(SystemExit) as exc_info:
        resolve_ocr_models(args)
    assert exc_info.value.code == 1
    err = capsys.readouterr().err
    assert "no such revision: bogus" in err


# --- source descriptors ------------------------------------------------------


def test_det_descriptor_local_path_is_passthrough():
    args = hf_args(detection="local/det.pt")
    assert det_source_descriptor(args, Path("local/det.pt")) == "local/det.pt"


def test_det_descriptor_hf_path_includes_repo_and_revision():
    args = hf_args(model_version="v0.6")
    out = det_source_descriptor(args, Path("/cache/det.pt"))
    assert out == f"{DEFAULT_HF_REPO}/{DEFAULT_DET_FILENAME}@v0.6"


def test_det_descriptor_hf_path_default_revision_renders_as_latest():
    args = hf_args()
    out = det_source_descriptor(args, Path("/cache/det.pt"))
    assert out == f"{DEFAULT_HF_REPO}/{DEFAULT_DET_FILENAME}@latest"


def test_reco_descriptor_local_path_is_passthrough():
    args = hf_args(recognition="local/rec.pt")
    assert reco_source_descriptor(args, Path("local/rec.pt")) == "local/rec.pt"


def test_reco_descriptor_hf_path_with_custom_filename():
    args = hf_args(reco_filename="alt/rec.pt", model_version="v0.6")
    out = reco_source_descriptor(args, Path("/cache/rec.pt"))
    assert out == f"{DEFAULT_HF_REPO}/alt/rec.pt@v0.6"


# --- resolve_layout_source ---------------------------------------------------


def test_resolve_default_layout_source_is_pinned() -> None:
    import pdomain_book_tools.hf as upstream_hf

    assert _hf_models.DEFAULT_HF_REPO == upstream_hf.DEFAULT_HF_REPO
    assert _hf_models.DEFAULT_DET_FILENAME == upstream_hf.DEFAULT_DET_FILENAME
    assert _hf_models.DEFAULT_RECO_FILENAME == upstream_hf.DEFAULT_RECO_FILENAME
    assert _hf_models.LAYOUT_MODEL_FILES == upstream_hf.LAYOUT_MODEL_FILES
    assert _hf_models.OCR_MODEL_SIDECARS == upstream_hf.OCR_MODEL_SIDECARS
    for rev in (None, "", "v0.6", "a" * 40):
        assert _hf_models.short_revision(rev) == upstream_hf.short_revision(rev)
    assert resolve_layout_source(hf_args()) == (
        "CT2534/PP-DocLayout_plus-L",
        "32d3ea36944213ce46f157e9255852620e30eeca",
        "CT2534/PP-DocLayout_plus-L@32d3ea36",
    )


@pytest.mark.parametrize(
    ("backend", "descriptor"), [("none", ""), ("contour", "contour (built-in)")]
)
def test_resolve_builtin_layout_source(backend: str, descriptor: str) -> None:
    assert resolve_layout_source(hf_args(layout_model=backend)) == (None, None, descriptor)


def test_resolve_local_layout_source_has_no_hub_repo(tmp_path: Path) -> None:
    assert resolve_layout_source(hf_args(local_layout_dir=tmp_path)) == (None, None, str(tmp_path))


def test_resolve_missing_local_layout_source_raises(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="local layout directory"):
        resolve_layout_source(hf_args(local_layout_dir=tmp_path / "missing"))


def test_resolve_hf_layout_source_uses_latest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert resolve_layout_source(hf_args(hf_layout_repo="owner/model")) == (
        "owner/model",
        None,
        "owner/model@latest",
    )


def test_lazy_hf_delegates_and_constants(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace

    from pdomain_ocr_cli import ocr_to_txt

    calls: list[tuple[str, object]] = []
    fake_hf = SimpleNamespace(
        hf_download=lambda *a, **kw: calls.append(("hf_download", (a, kw))) or Path("dl"),
        silence_transformers_load_chatter=lambda *a, **kw: calls.append(("silence", (a, kw))),
        suppress_hf_unauth_warning=lambda: calls.append(("suppress", None)),
        resolve_ocr_models=lambda **kw: (
            calls.append(("resolve_ocr", kw)) or (Path("d.pt"), Path("r.pt"))
        ),
    )
    monkeypatch.setattr(_hf_models, "_load_hf_module", lambda: fake_hf)

    assert _hf_models.short_revision("a" * 40) == "aaaaaaaa"
    assert _hf_models.hf_download("repo", "file") == Path("dl")
    _hf_models.silence_transformers_load_chatter()
    _hf_models.suppress_hf_unauth_warning()
    assert _hf_models._resolve_ocr_models_kwargs(repo="r") == (Path("d.pt"), Path("r.pt"))
    assert [name for name, _ in calls] == ["hf_download", "silence", "suppress", "resolve_ocr"]

    missing = "definitely_missing_attr"
    with pytest.raises(AttributeError):
        _ = getattr(_hf_models, missing)
    with pytest.raises(AttributeError):
        _ = getattr(ocr_to_txt, missing)
