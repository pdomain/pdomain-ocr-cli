#!/bin/sh
set -eu

repo=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd -P)
fixtures=$repo/tests/fixtures

die() {
    printf '%s\n' "$*" >&2
    exit 1
}

record() {
    step=$1
    shift
    printf '%s\n' "$step"
    exit_status=0
    "$@" >"$evidence/$step.stdout" 2>"$evidence/$step.stderr" || exit_status=$?
    printf '%s\n' "$exit_status" >"$evidence/$step.status"
    if [ "$exit_status" -ne 0 ]; then
        cat "$evidence/$step.stdout" "$evidence/$step.stderr" >&2
        return "$exit_status"
    fi
}

ocr() {
    ocr_step=$1
    input=$2
    shift 2
    mkdir "$evidence/$ocr_step"
    record "$ocr_step" "$launcher" --save-json --output-dir "$evidence/$ocr_step" "$@" "$input"
}

validate() {
    "$tool_python" -I - "$evidence" "$fixtures/known_good_page.gt.txt" "$@" <<'PY'
import json
import re
import sys
from collections import Counter
from pathlib import Path

evidence, truth_path = map(Path, sys.argv[1:3])
truth = Counter(re.findall(r"\w+", truth_path.read_text(encoding="utf-8").lower()))


def recognized(node):
    if isinstance(node, list):
        for item in node:
            yield from recognized(item)
    elif isinstance(node, dict):
        if node.get("type") == "Word":
            yield node["text"]
        else:
            for value in node.values():
                yield from recognized(value)


reference = None
device_file = evidence / "device.stdout"
expected_device = None
if device_file.exists():
    expected_device = json.loads(device_file.read_text(encoding="utf-8"))["expected_device"]
for case in sys.argv[3:]:
    output = evidence / case
    stems = ["page"] if case in {"file", "folder", "offline"} else ["known_good_page"]
    if case == "recursive":
        stems = ["page", "Nested pages/page"]
    expected = {f"{stem}.{extension}" for stem in stems for extension in ("txt", "json")}
    actual = {path.relative_to(output).as_posix() for path in output.rglob("*") if path.is_file()}
    if actual != expected:
        sys.exit(f"{case}: expected {sorted(expected)}, got {sorted(actual)}")
    if expected_device is not None:
        log = (evidence / f"{case}.stdout").read_text(encoding="utf-8")
        devices = re.findall(r"model loaded:.*\(device=(\w+)\)", log)
        if not devices or set(devices) != {expected_device}:
            sys.exit(f"{case}: expected OCR to use {expected_device}, got {devices}")
    for stem in stems:
        text = (output / f"{stem}.txt").read_text(encoding="utf-8")
        got = Counter(re.findall(r"\w+", text.lower()))
        overlap = sum((got & truth).values()) / sum(truth.values())
        if overlap < 0.6:
            sys.exit(f"{case}/{stem}: OCR word overlap {overlap:.1%} is below 60%")
        payload = json.loads((output / f"{stem}.json").read_text(encoding="utf-8"))
        pages = payload["pages"]
        if len(pages) != 1 or payload["source_identifier"] != f"{Path(stem).name}.png":
            sys.exit(f"{case}/{stem}: expected one JSON page for the input image")
        words = Counter(recognized(pages[0]["items"]))
        if not words:
            sys.exit(f"{case}/{stem}: JSON has no recognized words")
        normalized = "\n".join(line.rstrip() for line in text.strip().splitlines())
        if reference is None:
            reference = (normalized, words)
        elif words != reference[1] or (case == "offline" and normalized != reference[0]):
            sys.exit(f"{case}/{stem}: OCR output differs from the single-file reference")
        print(f"{case}/{stem}: {overlap:.1%} word overlap, one JSON page")
PY
}

candidate() {
    [ "$(uname -s)" = Darwin ] && [ "$(uname -m)" = arm64 ] ||
        die "The candidate verifier requires an Apple Silicon macOS runner."
    git -C "$repo" rev-parse HEAD >"$evidence/checkout-sha.txt"
    sw_vers >"$evidence/macos.txt"
    workspace=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/ocr-cli-verifier.XXXXXXXX")
    trap 'rm -rf -- "$workspace"' EXIT
    trap 'exit 1' HUP INT TERM
    workspace=$(CDPATH='' cd -- "$workspace" && pwd -P)

    export UV_TOOL_DIR="$workspace/tools" UV_TOOL_BIN_DIR="$workspace/bin"
    export UV_PYTHON_INSTALL_DIR="$workspace/python" UV_CACHE_DIR="$workspace/uv-cache"
    export HF_HOME="$workspace/hf" HF_HUB_CACHE="$workspace/hf/hub"
    export XDG_CONFIG_HOME="$workspace/config" PD_SUITE_DATA_DIR="$workspace/suite"
    export UV_MANAGED_PYTHON=1 UV_PYTHON_SEARCH_PATH=/var/empty UV_NO_MODIFY_PATH=1 UV_NO_CONFIG=1
    record uv-version uv --version
    record build uv build --wheel --python 3.13 --out-dir "$workspace/wheel" "$repo"
    set -- "$workspace"/wheel/pdomain_ocr_cli-*.whl
    [ "$#" -eq 1 ] && [ -f "$1" ] || die "Expected exactly one OCR CLI candidate wheel."
    wheel=$1
    wheel_name=${wheel##*/}
    wheel_version=${wheel_name#pdomain_ocr_cli-}
    wheel_version=${wheel_version%%-*}
    printf '%s\n' "$wheel_name" >"$evidence/wheel.txt"
    shasum -a 256 "$wheel" >>"$evidence/wheel.txt"
    record install uv tool install --python 3.13 --index-strategy first-index \
        --index pdomain=https://pdomain.github.io/pdomain-index-pip/simple/ "$wheel"
    launcher=$UV_TOOL_BIN_DIR/pdomain-ocr
    tool_python=$UV_TOOL_DIR/pdomain-ocr-cli/bin/python
    record version "$launcher" --version
    [ "$(cat "$evidence/version.stdout")" = "pdomain-ocr $wheel_version" ] ||
        die "Installed launcher version does not match the wheel."
    record runtime "$launcher" --check-runtime
    record device "$tool_python" -I - "$UV_PYTHON_INSTALL_DIR" "$UV_TOOL_DIR" "$launcher" "$evidence" <<'PY'
import json
import platform
import sys
from pathlib import Path

import torch

managed_python, tool_dir, launcher, evidence = map(Path, sys.argv[1:])
base = Path(sys._base_executable).resolve()
prefix = Path(sys.prefix).resolve()
tool = (tool_dir / "pdomain-ocr-cli").resolve()
if sys.platform != "darwin" or platform.machine() != "arm64":
    sys.exit("Expected native arm64 Python on macOS")
if not base.is_relative_to(managed_python.resolve()) or prefix != tool:
    sys.exit(f"Expected the isolated uv tool and managed Python, got {prefix} and {base}")
if launcher.is_symlink() and not launcher.resolve().is_relative_to(tool):
    sys.exit("The launcher links outside the isolated uv tool")
available = torch.backends.mps.is_available()
(evidence / "managed-python.txt").write_text(str(base), encoding="utf-8")
print(json.dumps({
    "platform": sys.platform,
    "architecture": platform.machine(),
    "python": platform.python_version(),
    "base_executable": str(base),
    "torch": torch.__version__,
    "mps_built": torch.backends.mps.is_built(),
    "mps_available": available,
    "expected_device": "mps" if available else "cpu",
}, indent=2))
PY

    scans="$workspace/Input scans"
    mkdir -p "$scans/Nested pages"
    cp "$fixtures/known_good_page.png" "$scans/page.png"
    cp "$fixtures/known_good_page.png" "$scans/Nested pages/page.png"
    printf '%s\n' 'Leave this file intact.' >"$scans/notes.txt"
    cp "$scans/notes.txt" "$workspace/expected-notes.txt"
    ocr file "$scans/page.png"
    HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 ocr offline "$scans/page.png"
    ocr folder "$scans"
    ocr recursive "$scans" --recursive
    record validate validate file offline folder recursive
    cmp "$fixtures/known_good_page.png" "$scans/page.png"
    cmp "$fixtures/known_good_page.png" "$scans/Nested pages/page.png"
    cmp "$workspace/expected-notes.txt" "$scans/notes.txt"
    find "$scans" -type f -print >"$evidence/input-files.txt"
    [ "$(wc -l <"$evidence/input-files.txt")" -eq 3 ] ||
        die "OCR created unexpected files in the input tree."

    record update-settings "$launcher" update --auto-check off
    settings=$XDG_CONFIG_HOME/pdomain-ocr/update.toml
    cp "$settings" "$evidence/update-settings.toml"
    find "$HF_HUB_CACHE" -type f -print >"$workspace/model-files-before.txt"
    [ -s "$workspace/model-files-before.txt" ] || die "OCR did not populate the model cache."
    record uninstall-preview "$launcher" uninstall --preview
    grep -F "$UV_TOOL_DIR/pdomain-ocr-cli" "$evidence/uninstall-preview.stdout" >/dev/null
    printf '%s\n' NO >"$workspace/cancel"
    record uninstall-cancel "$launcher" uninstall <"$workspace/cancel"
    grep -F 'Uninstall canceled.' "$evidence/uninstall-cancel.stdout" >/dev/null
    record runtime-after-cancel "$launcher" --check-runtime
    printf '%s\n' REMOVE >"$workspace/confirm"
    record uninstall "$launcher" uninstall <"$workspace/confirm"
    [ ! -e "$launcher" ] && [ ! -L "$launcher" ] && [ ! -e "$UV_TOOL_DIR/pdomain-ocr-cli" ] ||
        die "The OCR launcher or tool remains after uninstall."
    cmp "$settings" "$evidence/update-settings.toml"
    [ -x "$(cat "$evidence/managed-python.txt")" ] || die "Default uninstall removed managed Python."
    while IFS= read -r model_file; do
        [ -f "$model_file" ] || die "Default uninstall removed a model cache file: $model_file"
    done <"$workspace/model-files-before.txt"
    printf '%s\n' 'Candidate OCR and terminal uninstall passed.' >"$evidence/result.txt"
}

export PD_OCR_NO_UPDATE_CHECK=1
case ${1:-} in
    candidate)
        [ "$#" -eq 2 ] || die "Usage: $0 candidate EVIDENCE_DIR"
        mkdir -p "$2"
        evidence=$(CDPATH='' cd -- "$2" && pwd -P)
        candidate
        ;;
    ocr)
        [ "$#" -eq 3 ] || die "Usage: $0 ocr LAUNCHER EVIDENCE_DIR"
        launcher=$2
        : "${UV_TOOL_DIR:?Set the isolated uv tool directory}"
        tool_python=$UV_TOOL_DIR/pdomain-ocr-cli/bin/python
        mkdir -p "$3"
        evidence=$(CDPATH='' cd -- "$3" && pwd -P)
        ocr single "$fixtures/known_good_page.png"
        record validate validate single
        ;;
    *) die "Usage: $0 candidate EVIDENCE_DIR | ocr LAUNCHER EVIDENCE_DIR" ;;
esac
