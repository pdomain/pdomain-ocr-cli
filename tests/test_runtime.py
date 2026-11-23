from __future__ import annotations

import sys
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import Mock

import pytest

from pdomain_ocr_cli import _cli_args
from pdomain_ocr_cli._ocr import _hf_models, _runtime
from pdomain_ocr_cli._ocr._ocr_startup import load_ocr_startup
from pdomain_ocr_cli._ocr._policy import build_run_policy
from pdomain_ocr_cli._ocr._runtime import (
    BatchRuntimeError,
    DefaultRuntimeSession,
    run_batch_checked,
    validate_batch_result_count,
)

if TYPE_CHECKING:
    from pathlib import Path


def test_run_batch_checked_converts_runner_exception() -> None:
    def runner(images, *, predictor, device, source_identifiers):
        raise RuntimeError("batch backend exploded")

    with pytest.raises(BatchRuntimeError) as exc_info:
        run_batch_checked(
            runner,
            [object()],
            predictor="predictor",
            device="cpu",
            source_identifiers=["a.png"],
        )

    assert "batch backend exploded" in str(exc_info.value)


def test_validate_batch_result_count_rejects_wrong_length() -> None:
    with pytest.raises(BatchRuntimeError) as exc_info:
        validate_batch_result_count([object()], expected=2)

    assert "batch returned 1 page(s) for 2 image(s)" in str(exc_info.value)


def test_default_runtime_session_runs_checked_batch() -> None:
    pages = [SimpleNamespace(text="A"), SimpleNamespace(text="B")]

    def runner(images, *, predictor, device, source_identifiers):
        assert predictor == "predictor"
        assert device == "cpu"
        assert source_identifiers == ["a.png", "b.png"]
        return pages

    session = DefaultRuntimeSession(predictor="predictor", device="cpu", runner=runner)
    result = session.run_batch([object(), object()], source_identifiers=["a.png", "b.png"])

    assert [page.text for page in result] == ["A", "B"]


def test_create_runtime_session_loads_predictor_device_and_runner(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    predictor = object()
    det_path = tmp_path / "det.pt"
    reco_path = tmp_path / "reco.pt"
    load_predictor = Mock(return_value=predictor)
    image = object()
    page = SimpleNamespace(text="OK")
    runner = Mock(return_value=[page])
    modules = {
        "pdomain_ops.gpu.device": SimpleNamespace(pick_device=lambda: "cuda"),
        "pdomain_ops.gpu.doctr_batch": SimpleNamespace(run_doctr_batch=runner),
    }

    monkeypatch.setattr(_runtime, "load_predictor", load_predictor)
    monkeypatch.setattr(_runtime.importlib, "import_module", modules.__getitem__)

    session = _runtime.create_runtime_session(det_path, reco_path)

    load_predictor.assert_called_once_with(det_path, reco_path)
    assert session.predictor is predictor
    assert session.device == "cuda"
    assert session.run_batch([image], source_identifiers=["page.png"]) == [page]
    runner.assert_called_once_with(
        [image],
        predictor=predictor,
        device="cuda",
        build_smaller=None,
        source_identifiers=["page.png"],
    )


def test_create_runtime_session_rejects_none_predictor(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(_runtime, "load_predictor", lambda det, reco: None)

    with pytest.raises(RuntimeError, match="failed to load models"):
        _runtime.create_runtime_session(tmp_path / "det.pt", tmp_path / "reco.pt")


def test_doctr_batch_falls_back_when_book_tools_has_no_batch_ocr(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = SimpleNamespace(text="OCR")
    single_image = Mock(return_value=(SimpleNamespace(pages=[page]), 90))
    batch = Mock(side_effect=AttributeError("Document has no from_images_ocr_via_doctr"))
    modules = {
        "pdomain_ops.gpu.doctr_batch": SimpleNamespace(run_doctr_batch=batch),
        "pdomain_book_tools.ocr.document": SimpleNamespace(
            Document=SimpleNamespace(from_image_ocr_via_doctr=single_image)
        ),
    }
    monkeypatch.setattr(_runtime.importlib, "import_module", modules.__getitem__)

    pages = _runtime.run_doctr_batch(
        ["image"], predictor="predictor", device="cpu", source_identifiers=["page.png"]
    )

    single_image.assert_called_once_with(
        "image", predictor="predictor", source_identifier="page.png"
    )
    assert pages == [page]
    assert page.ocr_rotation_degrees == 90


def test_doctr_batch_propagates_unrelated_attribute_error(monkeypatch: pytest.MonkeyPatch) -> None:
    error = AttributeError("predictor has no metadata")
    modules = {
        "pdomain_ops.gpu.doctr_batch": SimpleNamespace(run_doctr_batch=Mock(side_effect=error))
    }
    monkeypatch.setattr(_runtime.importlib, "import_module", modules.__getitem__)

    with pytest.raises(AttributeError, match="predictor has no metadata") as exc_info:
        _runtime.run_doctr_batch(["image"], predictor="predictor", device="cpu")

    assert exc_info.value is error


@pytest.mark.parametrize("source", ["default", "local", "hub", "skipped"])
def test_startup_loads_layout_from_selected_source(
    source: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    checkpoints = tmp_path / "checkpoints"
    checkpoints.mkdir()
    source_flags = {
        "default": [],
        "local": ["--local-layout-dir", "checkpoints"],
        "hub": ["--hf-layout-repo", "owner/model"],
        "skipped": ["--hf-layout-repo", "owner/model", "--no-reorganization"],
    }
    monkeypatch.setattr(
        sys,
        "argv",
        ["pdomain-ocr", "--layout-confidence", "0.7", *source_flags[source], "page.png"],
    )
    args = _cli_args.coerce_cli_args(_cli_args.parse_args())
    detector = object()
    get_detector = Mock(return_value=detector)
    quiet = Mock()
    events = Mock()
    events.attach_mock(get_detector, "detector")
    prefetch = Mock()
    events.attach_mock(prefetch, "prefetch")
    monkeypatch.setattr(_hf_models, "prefetch_layout_files", prefetch)
    monkeypatch.setattr(
        _hf_models, "resolve_ocr_models", Mock(return_value=(tmp_path / "det", tmp_path / "reco"))
    )
    monkeypatch.setattr(_runtime, "detect_torch_device", Mock(return_value="mps"))
    monkeypatch.setattr(_runtime, "create_runtime_session", Mock())
    modules = {"pdomain_book_tools.layout": SimpleNamespace(get_detector=get_detector)}
    monkeypatch.setattr(_hf_models, "silence_transformers_load_chatter", quiet)
    monkeypatch.setattr(_runtime, "importlib", SimpleNamespace(import_module=modules.__getitem__))

    startup = load_ocr_startup(args, build_run_policy(args))

    if source == "skipped":
        assert startup.layout_detector is None
        assert events.mock_calls == []
        quiet.assert_not_called()
        return

    assert startup.layout_detector is detector
    quiet.assert_called_once_with()
    detector_options: dict[str, str | float | bool | None] = {
        "confidence": 0.7,
        "device": "mps",
        "checkpoint_path": None,
    }
    if source == "local":
        detector_options.update(checkpoint_path=checkpoints.as_posix(), local_files_only=True)
        prefetch.assert_not_called()
    elif source == "hub":
        detector_options.update(checkpoint_path="owner/model", trust_remote_checkpoint=True)
        prefetch.assert_called_once_with("owner/model", None)
    else:
        prefetch.assert_called_once_with(
            "CT2534/PP-DocLayout_plus-L", "32d3ea36944213ce46f157e9255852620e30eeca"
        )
    get_detector.assert_called_once_with("pp-doclayout-plus-l", **detector_options)
    if source != "local":
        assert events.mock_calls[0][0] == "prefetch"


def test_load_layout_detector_rejects_new_shadowing_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["pdomain-ocr", "--hf-layout-repo", "owner/model", "page.png"])
    args = _cli_args.coerce_cli_args(_cli_args.parse_args())
    (tmp_path / "owner" / "model").mkdir(parents=True)
    get_detector = Mock()
    monkeypatch.setattr(_hf_models, "silence_transformers_load_chatter", Mock())
    import_module = Mock(return_value=SimpleNamespace(get_detector=get_detector))
    monkeypatch.setattr(_runtime, "importlib", SimpleNamespace(import_module=import_module))

    with pytest.raises(ValueError, match="--local-layout-dir"):
        _runtime.load_layout_detector(args, "cpu")
    get_detector.assert_not_called()


def test_load_layout_detector_rejects_disappeared_dir(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    checkpoints = tmp_path / "checkpoints"
    checkpoints.mkdir()
    monkeypatch.setattr(
        sys, "argv", ["pdomain-ocr", "--local-layout-dir", str(checkpoints), "page.png"]
    )
    args = _cli_args.coerce_cli_args(_cli_args.parse_args())
    checkpoints.rmdir()
    get_detector = Mock()
    monkeypatch.setattr(_hf_models, "silence_transformers_load_chatter", Mock())
    import_module = Mock(return_value=SimpleNamespace(get_detector=get_detector))
    monkeypatch.setattr(_runtime, "importlib", SimpleNamespace(import_module=import_module))

    with pytest.raises(FileNotFoundError, match="local layout directory"):
        _runtime.load_layout_detector(args, "cpu")
    get_detector.assert_not_called()


def test_load_illustration_deps_selects_only_crop_regions(monkeypatch: pytest.MonkeyPatch) -> None:
    encoder = SimpleNamespace(imencode=Mock())
    regions = SimpleNamespace(figure=object(), decoration=object(), table=object(), text=object())
    modules = {
        "cv2": encoder,
        "pdomain_book_tools.layout.types": SimpleNamespace(RegionType=regions),
    }
    monkeypatch.setattr(_runtime.importlib, "import_module", modules.__getitem__)

    loaded_encoder, crop_regions = _runtime.load_illustration_deps()

    assert loaded_encoder is encoder
    assert crop_regions == {regions.figure, regions.decoration, regions.table}


def test_doctr_batch_single_image_compat_uses_default_identifiers(monkeypatch) -> None:
    calls: list[tuple[object, str, object]] = []
    page_a = SimpleNamespace(text="A")
    page_b = SimpleNamespace(text="B")

    class FakeDocument:
        @staticmethod
        def from_image_ocr_via_doctr(image, *, source_identifier, predictor):
            calls.append((image, source_identifier, predictor))
            page = page_a if source_identifier == "0" else page_b
            return (SimpleNamespace(pages=[page]), 0)

    monkeypatch.setattr(
        _runtime.importlib,
        "import_module",
        lambda name: SimpleNamespace(Document=FakeDocument),
    )

    result = _runtime.run_doctr_batch_single_image_compat(
        ["img-a", "img-b"],
        predictor="predictor",
        source_identifiers=None,
    )

    assert result == [page_a, page_b]
    assert calls == [("img-a", "0", "predictor"), ("img-b", "1", "predictor")]


def test_doctr_batch_single_image_compat_handles_empty_page_docs(monkeypatch) -> None:
    page = SimpleNamespace(text="A")

    class FakeDocument:
        @staticmethod
        def from_image_ocr_via_doctr(image, *, source_identifier, predictor):
            if source_identifier == "empty.png":
                return (SimpleNamespace(pages=[]), 0)
            return (SimpleNamespace(pages=[page]), 0)

    monkeypatch.setattr(
        _runtime.importlib,
        "import_module",
        lambda name: SimpleNamespace(Document=FakeDocument),
    )

    result = _runtime.run_doctr_batch_single_image_compat(
        ["img-a", "img-b"],
        predictor="predictor",
        source_identifiers=["page.png", "empty.png"],
    )

    assert result == [page, None]


def test_doctr_batch_single_image_compat_rejects_identifier_mismatch() -> None:
    with pytest.raises(ValueError, match="source_identifiers length"):
        _runtime.run_doctr_batch_single_image_compat(
            ["img-a", "img-b"],
            predictor="predictor",
            source_identifiers=["only-one.png"],
        )


def test_doctr_batch_single_image_compat_unpacks_0_17_tuple_return(monkeypatch) -> None:
    """book-tools 0.17 from_image_ocr_via_doctr returns (Document, int).

    The compat shim must unpack the tuple; it must NOT try to read .pages on
    the whole tuple (which would raise AttributeError and fall into the wrong
    branch).
    """
    page_a = SimpleNamespace(text="A")
    page_b = SimpleNamespace(text="B")

    class FakeDocument:
        @staticmethod
        def from_image_ocr_via_doctr(image, *, source_identifier, predictor):
            page = page_a if source_identifier == "0" else page_b
            # 0.17 API: returns (Document, rotation_degrees)
            return (SimpleNamespace(pages=[page]), 90)

    monkeypatch.setattr(
        _runtime.importlib,
        "import_module",
        lambda name: SimpleNamespace(Document=FakeDocument),
    )

    result = _runtime.run_doctr_batch_single_image_compat(
        ["img-a", "img-b"],
        predictor="predictor",
        source_identifiers=None,
    )

    assert result == [page_a, page_b]
