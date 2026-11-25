"""Exercise model caching through the CLI entry point."""

from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import Mock, call

import pytest
from pdomain_ops.suite import model_components

from pdomain_ocr_cli import ocr_to_txt
from pdomain_ocr_cli._ocr import _hf_models


@pytest.mark.parametrize("layout_repo", ["pdomain/layout", None])
def test_download_models_caches_active_defaults(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], layout_repo: str | None
) -> None:
    fetch = Mock(return_value=Path("model"))
    factory = Mock(return_value=fetch)
    layout = Mock(return_value=(layout_repo, "layout-revision", "layout"))
    prefetch = Mock()
    monkeypatch.setattr(model_components, "make_model_file_fetcher", factory)
    monkeypatch.setattr(_hf_models, "_resolve_layout_source_kwargs", layout)
    monkeypatch.setattr(_hf_models, "prefetch_layout_files", prefetch)
    monkeypatch.setattr(sys, "argv", ["pdomain-ocr", "download-models"])

    with pytest.raises(SystemExit) as result:
        ocr_to_txt.main()

    assert result.value.code == 0
    factory.assert_called_once_with("pdomain-ocr-cli", "runtime")
    assert fetch.call_args_list[:2] == [
        call(ocr_to_txt.DEFAULT_HF_REPO, name, ocr_to_txt.DEFAULT_MODEL_REVISION)
        for name in (ocr_to_txt.DEFAULT_DET_FILENAME, ocr_to_txt.DEFAULT_RECO_FILENAME)
    ]
    layout.assert_called_once_with("pp-doclayout-plus-l")
    if layout_repo is None:
        prefetch.assert_not_called()
    else:
        prefetch.assert_called_once_with(layout_repo, "layout-revision")
    assert "cached" in capsys.readouterr().out


def test_download_models_reports_failure(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fetch = Mock(side_effect=OSError("network unavailable"))
    monkeypatch.setattr(model_components, "make_model_file_fetcher", Mock(return_value=fetch))
    monkeypatch.setattr(sys, "argv", ["pdomain-ocr", "download-models"])

    with pytest.raises(SystemExit) as result:
        ocr_to_txt.main()

    assert result.value.code == 1
    assert "network unavailable" in capsys.readouterr().err
