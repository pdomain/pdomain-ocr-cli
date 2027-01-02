"""Deterministic import-count budget for lazy ``pdomain-ocr`` CLI startup."""

from __future__ import annotations

import json
import subprocess
import sys
from typing import cast

_HEAVY_HELP = (
    "PIL",
    "cv2",
    "huggingface_hub",
    "importlib.metadata",
    "numpy",
    "pdomain_book_contracts",
    "pdomain_book_tools",
    "pdomain_ops",
    "shapely",
    "tomllib",
    "torch",
)
_HEAVY_VERSION = (
    "PIL",
    "cv2",
    "huggingface_hub",
    "numpy",
    "pdomain_book_contracts",
    "pdomain_book_tools",
    "pdomain_ops",
    "shapely",
    "torch",
)
_MAX_HELP_MODULES = 150

_PROBE_SCRIPT = """
import builtins, contextlib, io, json, sys

argv = json.loads(sys.argv[1])
heavy = tuple(json.loads(sys.argv[2]))
expected_text = sys.argv[3]

real_import = builtins.__import__
seen = set()


def hook(name, globs=None, locs=None, fromlist=(), level=0):
    seen.add(name)
    mod = real_import(name, globs, locs, fromlist, level)
    if getattr(mod, "__name__", None):
        seen.add(mod.__name__)
    return mod


builtins.__import__ = hook
buf = io.StringIO()
sys.argv = ["pdomain-ocr", *argv]
code = None
with contextlib.redirect_stdout(buf):
    try:
        import pdomain_ocr_cli.ocr_to_txt as entry

        entry.main()
    except SystemExit as exc:
        code = exc.code
builtins.__import__ = real_import

output = buf.getvalue()
assert code == 0 and expected_text in output, (code, output)
all_mods = seen | set(sys.modules)
counts = {
    f"import_{pkg}": int(any(m == pkg or m.startswith(pkg + ".") for m in all_mods))
    for pkg in heavy
}
counts["total_modules"] = len(sys.modules)
sys.stdout.write(json.dumps(counts, sort_keys=True))
"""


def _measure(argv: list[str], heavy: tuple[str, ...], expected_text: str) -> dict[str, int]:
    proc = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            _PROBE_SCRIPT,
            json.dumps(argv),
            json.dumps(list(heavy)),
            expected_text,
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"CLI startup probe failed: {proc.stderr.strip()}")
    return dict(sorted(cast("dict[str, int]", json.loads(proc.stdout)).items()))


def test_cli_help_avoids_heavy_imports() -> None:
    counts = _measure(["--help"], _HEAVY_HELP, "--batch-pages")
    assert counts["total_modules"] <= _MAX_HELP_MODULES, counts
    for pkg in _HEAVY_HELP:
        assert counts[f"import_{pkg}"] == 0, (pkg, counts)


def test_cli_version_avoids_heavy_imports() -> None:
    counts = _measure(["--version"], _HEAVY_VERSION, "pdomain-ocr ")
    for pkg in _HEAVY_VERSION:
        assert counts[f"import_{pkg}"] == 0, (pkg, counts)
