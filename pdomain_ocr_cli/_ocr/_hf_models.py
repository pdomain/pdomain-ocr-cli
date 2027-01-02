"""Argparse-shaped adapters around :mod:`pdomain_book_tools.hf`.

The canonical model-resolution primitives live in ``pdomain_book_tools.hf`` so
pdomain-ocr-cli, pdomain-ocr-labeler, and pdomain-prep-for-pgdp share them. This module keeps
only the argparse-flavoured wrappers that the CLI's ``ocr_to_txt`` driver
needs — the kwargs-shaped functions in ``pdomain_book_tools.hf`` are the right
target for non-CLI callers.
"""

from __future__ import annotations

import importlib
import os
import re
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, TypeVar, cast, runtime_checkable

if TYPE_CHECKING:
    from collections.abc import Callable
    from contextlib import AbstractContextManager

    _ModelFileFetcher = Callable[[str, str, str | None], Path]
    _HF: _PdBookToolsHfModule
    hf_download: Callable[..., object]
    silence_transformers_load_chatter: Callable[..., object]
    suppress_hf_unauth_warning: Callable[[], AbstractContextManager[None]]
    _resolve_layout_source_kwargs: Callable[[str], tuple[str | None, str | None, str]]
    _resolve_ocr_models_kwargs: Callable[..., tuple[Path, Path]]

_Result = TypeVar("_Result")


class _ModelComponents(Protocol):
    ModelCacheEntry: Callable[[Path, str, str, str], object]

    def track_model_download(
        self, app: str, source: str, entries: tuple[object, ...], download: Callable[[], _Result]
    ) -> _Result: ...


@runtime_checkable
class _ModelFetcherFactory(Protocol):
    def make_model_file_fetcher(self, app: str, source: str) -> _ModelFileFetcher: ...


def _track_download(
    repo: str,
    revision: str | None,
    filenames: tuple[str, ...],
    download: Callable[[_ModelFileFetcher | None], _Result],
) -> _Result:
    if revision is None or re.fullmatch(r"[0-9a-f]{40}", revision) is None:
        return download(None)
    module_name = "pdomain_ops.suite.model_components"
    try:
        module = importlib.import_module(module_name)
    except ModuleNotFoundError as exc:
        if exc.name != module_name:
            raise
        # Keep OCR usable with older local-development dependencies.
        return download(None)

    legacy = cast("_ModelComponents", cast("object", module))
    hub = importlib.import_module("huggingface_hub.constants")
    cache_path: object = getattr(hub, "HF_HUB_CACHE", None)
    if not isinstance(cache_path, str):
        raise TypeError("Hugging Face did not report a model cache path")
    cache = Path(cache_path).absolute()
    try:
        entries = tuple(legacy.ModelCacheEntry(cache, repo, revision, name) for name in filenames)
    except ValueError:
        # Keep support for custom names which the ownership adapter cannot verify.
        return download(None)
    source = "installer" if os.environ.get("PDOMAIN_OCR_MODEL_SOURCE") == "installer" else "runtime"
    if isinstance(module, _ModelFetcherFactory):
        return download(module.make_model_file_fetcher("pdomain-ocr-cli", source))
    return legacy.track_model_download("pdomain-ocr-cli", source, entries, lambda: download(None))


def _prepare_remote_files(
    label: str,
    repo: str,
    revision: str | None,
    required: tuple[str, ...],
    download: Callable[[], _Result],
    *,
    guarded_download: Callable[[_ModelFileFetcher], _Result],
    sidecars: tuple[str, ...] = (),
) -> _Result:
    """Announce missing required files immediately before the tracked fetch."""
    from huggingface_hub import try_to_load_from_cache

    def prepare(fetch: _ModelFileFetcher | None) -> _Result:
        try:
            missing = any(
                not isinstance(try_to_load_from_cache(repo, name, revision=revision), str)
                for name in required
            )
        except (OSError, ValueError):
            # The resolver still handles unreadable caches and invalid source arguments.
            missing = False
        if missing:
            print(f"Downloading missing {label} model files...", flush=True)  # noqa: T201
        if fetch is None:
            return download()
        suppress = cast(
            "Callable[[], AbstractContextManager[None]]", _hf_attr("suppress_hf_unauth_warning")
        )
        with suppress():
            return guarded_download(fetch)

    return _track_download(repo, revision, required + sidecars, prepare)


def _ocr_sidecars(detection: str, recognition: str) -> tuple[str, ...]:
    from pathlib import PurePosixPath

    return tuple(
        str(PurePosixPath(name).with_suffix(ext))
        for name in (detection, recognition)
        for ext in OCR_MODEL_SIDECARS
    )


def _prepare_remote_ocr_files(
    repo: str,
    revision: str | None,
    detection: str,
    recognition: str,
    download: Callable[[], tuple[Path, Path]],
) -> tuple[Path, Path]:
    from huggingface_hub.errors import EntryNotFoundError

    sidecars = _ocr_sidecars(detection, recognition)

    def guarded(fetch: _ModelFileFetcher) -> tuple[Path, Path]:
        models = (fetch(repo, detection, revision), fetch(repo, recognition, revision))
        for name in sidecars:
            try:
                _ = fetch(repo, name, revision)
            except EntryNotFoundError:
                continue
        return models

    return _prepare_remote_files(
        "OCR",
        repo,
        revision,
        (detection, recognition),
        download,
        guarded_download=guarded,
        sidecars=sidecars,
    )


class _HfArgs(Protocol):
    detection: str | None
    recognition: str | None
    hf_repo: str
    model_version: str | None
    det_filename: str
    reco_filename: str
    layout_model: str
    local_layout_dir: Path | None
    hf_layout_repo: str | None


class _PdBookToolsHfModule(Protocol):
    DEFAULT_DET_FILENAME: str
    DEFAULT_HF_REPO: str
    DEFAULT_RECO_FILENAME: str
    LAYOUT_MODEL_FILES: tuple[str, ...]
    OCR_MODEL_SIDECARS: tuple[str, ...]

    def hf_download(self, *args: object, **kwargs: object) -> object: ...

    def prefetch_layout_files(self, *args: object, **kwargs: object) -> object: ...

    def resolve_layout_source(self, layout_model: str) -> tuple[str | None, str | None, str]: ...

    def resolve_ocr_models(
        self,
        *,
        repo: str = "pdomain/pdomain-ocr-models",
        revision: str | None = None,
        det_filename: str = "detection/pdomain-all-detection-model-finetuned.pt",
        reco_filename: str = "recognition/pdomain-all-recognition-model-finetuned.pt",
        detection_path: Path | None = None,
        recognition_path: Path | None = None,
    ) -> tuple[Path, Path]: ...

    def short_revision(self, rev: str | None) -> str: ...

    def silence_transformers_load_chatter(self, *args: object, **kwargs: object) -> object: ...

    def suppress_hf_unauth_warning(self) -> AbstractContextManager[None]: ...


DEFAULT_HF_REPO = "pdomain/pdomain-ocr-models"
DEFAULT_DET_FILENAME = "detection/pdomain-all-detection-model-finetuned.pt"
DEFAULT_RECO_FILENAME = "recognition/pdomain-all-recognition-model-finetuned.pt"
LAYOUT_MODEL_FILES: tuple[str, ...] = (
    "config.json",
    "preprocessor_config.json",
    "model.safetensors",
)
OCR_MODEL_SIDECARS: tuple[str, ...] = (".arch", ".vocab")


def short_revision(rev: str | None) -> str:
    """Return ``rev[:8]`` or ``"latest"`` for display."""
    if not rev:
        return "latest"
    return rev[:8] if len(rev) > 8 else rev


def _load_hf_module() -> _PdBookToolsHfModule:
    return cast(
        "_PdBookToolsHfModule",
        cast("object", importlib.import_module("pdomain_book_tools.hf")),
    )


_HF_DELEGATES: dict[str, str | None] = {
    "_HF": None,
    "hf_download": "hf_download",
    "silence_transformers_load_chatter": "silence_transformers_load_chatter",
    "suppress_hf_unauth_warning": "suppress_hf_unauth_warning",
    "_resolve_layout_source_kwargs": "resolve_layout_source",
    "_resolve_ocr_models_kwargs": "resolve_ocr_models",
}


def __getattr__(name: str) -> object:
    if name not in _HF_DELEGATES:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    target = _HF_DELEGATES[name]
    module = _load_hf_module()
    return module if target is None else cast("object", getattr(module, target))


def _hf_attr(name: str) -> object:
    return cast("object", getattr(sys.modules[__name__], name))


def prefetch_layout_files(repo: str, revision: str | None) -> object:
    """Prefetch layout models and track the exact pinned files."""

    def guarded(fetch: _ModelFileFetcher) -> None:
        for name in LAYOUT_MODEL_FILES:
            _ = fetch(repo, name, revision)

    return _prepare_remote_files(
        "layout",
        repo,
        revision,
        LAYOUT_MODEL_FILES,
        lambda: cast("_PdBookToolsHfModule", _hf_attr("_HF")).prefetch_layout_files(repo, revision),
        guarded_download=guarded,
    )


__all__ = [
    "DEFAULT_DET_FILENAME",
    "DEFAULT_HF_REPO",
    "DEFAULT_RECO_FILENAME",
    "LAYOUT_MODEL_FILES",
    "OCR_MODEL_SIDECARS",
    "det_source_descriptor",
    "hf_download",
    "prefetch_default_models",
    "prefetch_layout_files",
    "reco_source_descriptor",
    "resolve_layout_source",
    "resolve_ocr_models",
    "short_revision",
    "silence_transformers_load_chatter",
    "suppress_hf_unauth_warning",
]


# ---------------------------------------------------------------------------
# OCR detection + recognition models — argparse adapter
# ---------------------------------------------------------------------------


def resolve_ocr_models(args: _HfArgs) -> tuple[Path, Path]:
    """Resolve OCR models from a local pair or Hugging Face."""
    if bool(args.detection) != bool(args.recognition):
        which = "--local-detection-file" if args.detection else "--local-recognition-file"
        print(  # noqa: T201  # CLI output
            f"ERROR: {which} requires its counterpart. "
            + "Provide both --local-detection-file and --local-recognition-file.",
            file=sys.stderr,
        )
        sys.exit(1)

    det = Path(args.detection) if args.detection else None
    reco = Path(args.recognition) if args.recognition else None

    try:

        def resolve() -> tuple[Path, Path]:
            resolve_kwargs = cast(
                "Callable[..., tuple[Path, Path]]", _hf_attr("_resolve_ocr_models_kwargs")
            )
            return resolve_kwargs(
                repo=args.hf_repo,
                revision=args.model_version,
                det_filename=args.det_filename,
                reco_filename=args.reco_filename,
                detection_path=det,
                recognition_path=reco,
            )

        if det is not None:
            return resolve()
        return _prepare_remote_ocr_files(
            args.hf_repo,
            args.model_version,
            args.det_filename,
            args.reco_filename,
            resolve,
        )
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)  # noqa: T201  # CLI output
        sys.exit(1)


def det_source_descriptor(args: _HfArgs, det_path: Path) -> str:
    """Human-readable source string for the detection model."""
    if args.detection:
        return str(det_path)
    return f"{args.hf_repo}/{args.det_filename}@{short_revision(args.model_version)}"


def reco_source_descriptor(args: _HfArgs, reco_path: Path) -> str:
    """Human-readable source string for the recognition model."""
    if args.recognition:
        return str(reco_path)
    return f"{args.hf_repo}/{args.reco_filename}@{short_revision(args.model_version)}"


# ---------------------------------------------------------------------------
# Layout model — argparse adapter
# ---------------------------------------------------------------------------


def validate_local_layout_dir(path: Path) -> None:
    if not path.is_dir():
        raise FileNotFoundError(f"local layout directory must be an existing directory: {path}")


def validate_hf_layout_repo(repo_id: str) -> None:
    from huggingface_hub.errors import HFValidationError

    # Hub exposes the public import at runtime but omits its typed re-export.
    if TYPE_CHECKING:
        from huggingface_hub.utils._validators import validate_repo_id
    else:
        from huggingface_hub.utils import validate_repo_id

    try:
        validate_repo_id(repo_id)
    except HFValidationError as exc:
        raise ValueError(f"invalid Hugging Face repo ID: {exc}") from exc
    # The model loader can interpret a repo ID that matches a relative path as local.
    if Path(repo_id).exists():
        raise ValueError(
            f"Hugging Face repo ID {repo_id!r} also names an existing local path. "
            + "Use --local-layout-dir for local weights or run from a different working directory "
            + "to load the Hugging Face repo."
        )


def resolve_layout_source(args: _HfArgs) -> tuple[str | None, str | None, str]:
    """Return ``(repo, revision, descriptor)`` from argparse-shaped args."""
    if args.local_layout_dir is not None:
        validate_local_layout_dir(args.local_layout_dir)
        return None, None, str(args.local_layout_dir)
    if args.hf_layout_repo is not None:
        validate_hf_layout_repo(args.hf_layout_repo)
        return args.hf_layout_repo, None, f"{args.hf_layout_repo}@latest"
    resolve_layout = cast(
        "Callable[[str], tuple[str | None, str | None, str]]",
        _hf_attr("_resolve_layout_source_kwargs"),
    )
    return resolve_layout(args.layout_model)


def prefetch_default_models(*, revision: str, layout_model: str) -> None:
    """Cache the default OCR and layout files without loading the models."""
    resolve_ocr = cast("Callable[..., tuple[Path, Path]]", _hf_attr("_resolve_ocr_models_kwargs"))
    _ = _prepare_remote_ocr_files(
        DEFAULT_HF_REPO,
        revision,
        DEFAULT_DET_FILENAME,
        DEFAULT_RECO_FILENAME,
        lambda: resolve_ocr(
            repo=DEFAULT_HF_REPO,
            revision=revision,
            det_filename=DEFAULT_DET_FILENAME,
            reco_filename=DEFAULT_RECO_FILENAME,
        ),
    )
    resolve_layout = cast(
        "Callable[[str], tuple[str | None, str | None, str]]",
        _hf_attr("_resolve_layout_source_kwargs"),
    )
    layout_repo, layout_revision, _descriptor = resolve_layout(layout_model)
    if layout_repo is not None:
        _ = prefetch_layout_files(layout_repo, layout_revision)
