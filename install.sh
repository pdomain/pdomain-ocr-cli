#!/bin/sh
set -e

# A Rosetta terminal reports x86_64 on Apple Silicon. Current PyTorch has no
# macOS Intel wheel, so switch to arm64 before any download.
if [ "$(uname -s)" = "Darwin" ]; then
    _translated=$(/usr/sbin/sysctl -n sysctl.proc_translated 2>/dev/null || true)
    if [ "$_translated" = "1" ]; then
        if [ "${PD_OCR_NATIVE_ARM64:-}" = "1" ]; then
            echo "Could not switch this Apple Silicon Mac out of Rosetta." >&2
            exit 1
        fi
        PD_OCR_NATIVE_ARM64=1
        export PD_OCR_NATIVE_ARM64
        if [ -f "$0" ]; then
            exec /usr/bin/arch -arm64 /bin/sh "$0" "$@"
        fi
        echo "This terminal is running under Rosetta. Open Terminal and run the installer again." >&2
        exit 1
    fi
fi

# Install pdomain-ocr as a standalone tool using uv.
#
# Pulls the wheel from the latest non-prerelease GitHub Release of
# pdomain/pdomain-ocr-cli and installs it via `uv tool install`. Uses
# `gh` if available (and authenticated); otherwise falls back to the
# public GitHub Releases API via curl.
#
# GPU auto-enable:
#   When nvidia-smi reports a CUDA version, the install passes
#   `--torch-backend auto`, so uv picks the PyTorch CUDA build that matches
#   the driver. OCR runs on that PyTorch build. This app does not install
#   CuPy.
#
#   Do not add download.pytorch.org/whl/cuXXX as an --index instead. That
#   index also serves old copies of common packages (packaging 24.1 at most),
#   and under first-index uv then takes `packaging` from it alone, so the
#   resolve fails (pdomain-ops needs packaging>=26). `--torch-backend` sends
#   only PyTorch packages to the PyTorch index.
#
# pdomain-book-tools is published on a self-hosted PEP 503 index (pdomain-index-pip) so
# the wheel's Requires-Dist entry resolves automatically when we bind that
# index to uv via a named --index — no manual git-pin fetch needed.
#
# Usage:
#   curl -sSL https://raw.githubusercontent.com/pdomain/pdomain-ocr-cli/master/install.sh | sh

REPO="pdomain/pdomain-ocr-cli"
PYTHON_VERSION="${PD_OCR_INSTALL_PYTHON:-3.13}"
AUTO_UPDATE_CHECK=""
AUTO_UPDATE_SETTING=${PD_OCR_INSTALL_AUTO_UPDATE_CHECK:-}
SKIP_MODELS=0
PREPARE_UPDATE=""
while [ "$#" -gt 0 ]; do
    case "$1" in
        --auto-update-check) AUTO_UPDATE_SETTING=1 ;;
        --skip-models) SKIP_MODELS=1 ;;
        --prepare-update)
            if [ "$#" -lt 2 ] || [ -z "$2" ]; then
                echo "--prepare-update requires a new staging directory." >&2
                exit 1
            fi
            PREPARE_UPDATE=$2
            shift
            ;;
    esac
    shift
done
case "$AUTO_UPDATE_SETTING" in
    1) AUTO_UPDATE_CHECK=on ;;
    0) AUTO_UPDATE_CHECK=off ;;
    "") ;;
    *)
        echo "PD_OCR_INSTALL_AUTO_UPDATE_CHECK must be 0 or 1." >&2
        exit 1
        ;;
esac

UV_STAGE=
WHEEL_DIR=
cleanup_install() {
    [ -z "$UV_STAGE" ] || rm -rf "$UV_STAGE"
    [ -z "$WHEEL_DIR" ] || rm -rf "$WHEEL_DIR"
}
trap cleanup_install EXIT
trap 'exit 1' HUP INT TERM

# Stage a missing uv privately. Publish it after the tool can write its receipt.
if ! command -v uv >/dev/null 2>&1; then
    echo "uv not found — installing uv..."
    UV_DESTINATION=${UV_UNMANAGED_INSTALL:-${UV_INSTALL_DIR:-${XDG_BIN_HOME:-${XDG_DATA_HOME:+$XDG_DATA_HOME/../bin}}}}
    UV_DESTINATION=${UV_DESTINATION:-$HOME/.local/bin}
    if ! mkdir -p "$UV_DESTINATION" ||
        ! UV_STAGE=$(mktemp -d "$UV_DESTINATION/.ocr-uv.XXXXXX") ||
        ! curl -LsSf https://astral.sh/uv/install.sh -o "$UV_STAGE/install.sh" ||
        ! UV_UNMANAGED_INSTALL="$UV_STAGE" /bin/sh "$UV_STAGE/install.sh" ||
        [ ! -x "$UV_STAGE/uv" ]; then
        echo "❌ uv could not be installed; see the message above." >&2
        echo "   Install it yourself: https://docs.astral.sh/uv/getting-started/installation/" >&2
        exit 1
    fi
    export PATH="$UV_STAGE:$PATH"
fi

TORCH_BACKEND=""
PD_INDEX_URL="https://pdomain.github.io/pdomain-index-pip/simple/"
# "first-index" makes uv stop looking once a package name resolves on an
# index, in index-URL order. The pdomain index is always passed first (see
# `set --` below) via a named `--index`, not the deprecated
# `--extra-index-url`: uv ranks --index/UV_INDEX strictly above
# --extra-index-url, and passing --index explicitly on the CLI replaces
# (rather than merges with) any UV_INDEX the environment supplies — so a
# hostile UV_INDEX env var, a same-named package on PyPI, or a later
# user-supplied index can never shadow the pdomain one. Verified against
# real uv 0.11.32 with local decoy indexes; --extra-index-url does not have
# this property (a hostile UV_INDEX beats it).
UV_INDEX_STRATEGY="first-index"

# Printed when this run will not download the CUDA build of PyTorch.
print_gpu_setup_hint() {
    echo "This installer does not install the NVIDIA driver. OCR still works on CPU."
    echo "To use an NVIDIA GPU:"
    echo "  1. Install driver 525 or newer: https://www.nvidia.com/en-us/drivers/"
    echo "  2. Reboot if the driver installer asks you to."
    echo "  3. Run nvidia-smi and confirm it lists the GPU."
    echo "  4. Run this installer again. It downloads the CUDA build of PyTorch."
    echo "Step-by-step: https://github.com/pdomain/pdomain-ocr-simple-gui/blob/master/docs/usage/nvidia-gpu-setup.md"
}

# Auto-detect NVIDIA CUDA
if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi >/dev/null 2>&1; then
    CUDA_VER=$(nvidia-smi 2>/dev/null | sed -n 's/.*CUDA \(UMD \)\{0,1\}Version: \([0-9]*\.[0-9]*\).*/\2/p' | head -1)
    if [ -n "$CUDA_VER" ]; then
        TORCH_BACKEND="auto"
        echo "Detected CUDA ${CUDA_VER} — uv will pick the matching PyTorch CUDA build."
    else
        echo "nvidia-smi found but could not detect CUDA version — falling back to CPU."
        print_gpu_setup_hint
    fi
# Detect Apple Silicon (MPS)
elif [ "$(uname)" = "Darwin" ] && [ "$(uname -m)" = "arm64" ]; then
    echo "Detected Apple Silicon — MPS acceleration will be used automatically."
else
    echo "No GPU detected — installing CPU-only PyTorch."
    print_gpu_setup_hint
fi

# ---------------------------------------------------------------------------
# Resolve the latest non-prerelease GitHub Release and find the wheel asset.
# ---------------------------------------------------------------------------
# We pin to the asset URL of the .whl on the "latest" Release. The local
# release recipe (`just release-*`) attaches both .whl and .tar.gz; we
# install the .whl directly so end users don't need a build toolchain.

# Extract the value from a single grep -Eo match shaped like
# `"key"  :  "value"` (whitespace optional). Structural, not positional, so
# it's safe even when the value itself contains a colon (e.g. "sha256:...").
# Always emits exactly one line — including an empty line for empty/absent
# input — so callers can rely on positional `sed -n 'Np'` extraction.
_json_string_value() {
    printf '%s\n' "$1" | sed 's/^"[^"]*"[ \t]*:[ \t]*"//; s/"$//'
}

# Scan a JSON asset list (pretty-printed or compact) for the first *.whl
# asset and print its digest then its download URL, one per line.
# Handles both `gh release view --json` asset shape (key "url") and the raw
# GitHub REST API shape (key "browser_download_url").
#
# Splits the input into one chunk per asset object *before* looking at any
# field, so "digest" is only ever read from the SAME asset object as the
# winning .whl URL — never carried over from a sibling asset (e.g. the
# .tar.gz, or any asset ahead of the wheel in the array) that happens to
# have its own digest. This also makes extraction independent of field
# order within the object.
select_whl_digest() {
    # The trailing `printf '\n'` guarantees the LAST chunk is newline
    # terminated even when the input JSON has no trailing newline of its
    # own (the common case for compact single-line JSON): POSIX `read`
    # returns non-zero — and skips the loop body entirely — for a final
    # line with no terminating newline, which would otherwise silently
    # drop a single-asset (or last-asset) match.
    { printf '%s' "$1" | tr '\n\r' '  ' | sed 's/}[ \t]*,[ \t]*{/}\n{/g'; printf '\n'; } \
        | while IFS= read -r asset; do
            if printf '%s' "$asset" | grep -Eq '"(url|browser_download_url)"[ \t]*:[ \t]*"[^"]*\.whl"'; then
                digest_match=$(printf '%s' "$asset" | grep -Eo '"digest"[ \t]*:[ \t]*"[^"]*"' | head -1)
                url_match=$(printf '%s' "$asset" | grep -Eo '"(url|browser_download_url)"[ \t]*:[ \t]*"[^"]*\.whl"' | head -1)
                _json_string_value "$digest_match"
                _json_string_value "$url_match"
                break
            fi
        done
}

WHEEL_URL=""
WHEEL_DIGEST=""
RELEASE_TAG=""

# `command` skips a shell function named gh. Bash exports functions into
# this script, and that function would hide the gh binary on PATH.
if command -v gh >/dev/null 2>&1 && command gh auth status >/dev/null 2>&1; then
    echo "Resolving latest release via gh..."
    # `gh release view --json` returns assets with their download URLs.
    RELEASE_JSON=$(command gh release view --repo "$REPO" --json tagName,assets 2>/dev/null || true)
    if [ -n "$RELEASE_JSON" ]; then
        RELEASE_TAG=$(printf '%s' "$RELEASE_JSON" | grep -o '"tagName":"[^"]*"' | head -1 | sed 's/.*"tagName":"\([^"]*\)".*/\1/')
        SELECTED=$(select_whl_digest "$RELEASE_JSON")
        WHEEL_DIGEST=$(printf '%s\n' "$SELECTED" | sed -n '1p')
        WHEEL_URL=$(printf '%s\n' "$SELECTED" | sed -n '2p')
    fi
fi

# A gh build whose asset JSON has no digest would otherwise fail closed below;
# the REST API reports one.
if [ -z "$WHEEL_URL" ] || [ -z "$WHEEL_DIGEST" ]; then
    echo "Resolving latest release via GitHub API..."
    RELEASE_JSON=$(curl -sSfL "https://api.github.com/repos/${REPO}/releases/latest" 2>/dev/null || true)
    if [ -z "$RELEASE_JSON" ]; then
        echo "❌ Could not query the GitHub Releases API for ${REPO}." >&2
        echo "   Check your network, or install manually with:" >&2
        echo "     uv tool install git+https://github.com/${REPO}" >&2
        exit 1
    fi
    RELEASE_TAG=$(printf '%s' "$RELEASE_JSON" \
        | grep '"tag_name"' | head -1 \
        | sed 's/.*"tag_name": *"\([^"]*\)".*/\1/')
    SELECTED=$(select_whl_digest "$RELEASE_JSON")
    WHEEL_DIGEST=$(printf '%s\n' "$SELECTED" | sed -n '1p')
    WHEEL_URL=$(printf '%s\n' "$SELECTED" | sed -n '2p')
fi

EXPECTED_RELEASE_TAG=${PDOMAIN_OCR_EXPECTED_RELEASE_TAG:-}
if [ -n "$EXPECTED_RELEASE_TAG" ] && [ "$RELEASE_TAG" != "$EXPECTED_RELEASE_TAG" ]; then
    printf 'Expected release %s but found %s. Check for updates again.\n' \
        "$EXPECTED_RELEASE_TAG" "${RELEASE_TAG:-<unknown>}" >&2
    exit 1
fi

if [ -z "$WHEEL_URL" ]; then
    echo "❌ Latest release ${RELEASE_TAG:-?} has no wheel asset attached." >&2
    echo "   Cannot install. Please check https://github.com/${REPO}/releases" >&2
    echo "   and report the missing wheel — or install from source with:" >&2
    echo "     uv tool install git+https://github.com/${REPO}" >&2
    exit 1
fi

# ---------------------------------------------------------------------------
# Fail closed on any missing or malformed digest, before downloading.
# ---------------------------------------------------------------------------
if [ -z "$WHEEL_DIGEST" ]; then
    echo "❌ GitHub did not report a digest for ${WHEEL_URL}." >&2
    echo "   Refusing to install an unverified wheel." >&2
    exit 1
fi

case "$WHEEL_DIGEST" in
    sha256:*) WHEEL_DIGEST_HEX=${WHEEL_DIGEST#sha256:} ;;
    *)
        echo "❌ Unsupported digest algorithm for ${WHEEL_URL}: ${WHEEL_DIGEST}" >&2
        echo "   Expected sha256:<64 lowercase hex characters>." >&2
        exit 1
        ;;
esac

if ! printf '%s' "$WHEEL_DIGEST_HEX" | grep -Eq '^[0-9a-f]{64}$'; then
    echo "❌ Malformed sha256 digest for ${WHEEL_URL}: ${WHEEL_DIGEST}" >&2
    echo "   Expected sha256:<64 lowercase hex characters>." >&2
    exit 1
fi

echo "Latest release: ${RELEASE_TAG:-(unknown tag)}"
echo "Wheel asset:    ${WHEEL_URL}"
echo "Wheel digest:   ${WHEEL_DIGEST}"
echo "pdomain-index-pip:       ${PD_INDEX_URL}"

# ---------------------------------------------------------------------------
# Download the wheel to a temp dir and install.
# ---------------------------------------------------------------------------
WHEEL_DIR=$(mktemp -d)

WHEEL_FILE="$WHEEL_DIR/$(basename "$WHEEL_URL")"
echo "Downloading wheel..."
# `gh release view --json assets` asset objects carry two different URLs:
# `apiUrl` (api.github.com/repos/.../assets/<id>, needs an Accept header to
# receive the binary) and `url` (the public browser_download_url form, no
# header needed). select_whl_digest reads the `url` field, so this Accept
# header isn't strictly required for the gh path — but it's harmless to
# send for both forms, so we always send it.
if ! curl -sSfL \
        -H "Accept: application/octet-stream" \
        -o "$WHEEL_FILE" "$WHEEL_URL"; then
    echo "❌ Failed to download wheel from ${WHEEL_URL}" >&2
    exit 1
fi

# ---------------------------------------------------------------------------
# Verify the downloaded wheel against the digest GitHub reported for it,
# BEFORE calling `uv tool install`. A digest that doesn't match the bytes we
# actually fetched means the download was tampered with or corrupted; either
# way, installing it would be worse than failing here.
# ---------------------------------------------------------------------------
if command -v sha256sum >/dev/null 2>&1; then
    WHEEL_ACTUAL_HEX=$(sha256sum "$WHEEL_FILE" | awk '{print $1}')
elif command -v shasum >/dev/null 2>&1; then
    WHEEL_ACTUAL_HEX=$(shasum -a 256 "$WHEEL_FILE" | awk '{print $1}')
else
    echo "❌ Neither sha256sum nor shasum is available to verify the wheel digest." >&2
    exit 1
fi

if [ "$WHEEL_ACTUAL_HEX" != "$WHEEL_DIGEST_HEX" ]; then
    echo "❌ Wheel digest mismatch for ${WHEEL_URL}." >&2
    echo "   expected: sha256:${WHEEL_DIGEST_HEX}" >&2
    echo "   actual:   sha256:${WHEEL_ACTUAL_HEX}" >&2
    exit 1
fi
echo "Digest verified: sha256:${WHEEL_ACTUAL_HEX}"

if [ -n "$PREPARE_UPDATE" ]; then
    mkdir -m 700 -- "$PREPARE_UPDATE"
    wheel_name=$(basename "$WHEEL_FILE")
    cp "$WHEEL_FILE" "$PREPARE_UPDATE/$wheel_name"
    printf '%s\n' "$wheel_name" "$PYTHON_VERSION" "$TORCH_BACKEND" "$WHEEL_ACTUAL_HEX" \
        > "$PREPARE_UPDATE/candidate.tmp"
    mv "$PREPARE_UPDATE/candidate.tmp" "$PREPARE_UPDATE/candidate"
    exit 0
fi

prepare_managed_python() {
    python_log=
    python_proof=
    if uv python find --no-project --no-python-downloads -- "$PYTHON_VERSION" >/dev/null 2>&1; then
        return 0
    fi
    if [ "$(uname -s)" = Darwin ] && ! /usr/bin/xcode-select -p >/dev/null 2>&1; then
        # Skip Apple's install_name_tool placeholder when downloading managed Python.
        python_uv=$(command -v uv)
        case "$python_uv" in
            /*) ;;
            *) printf '%s\n' 'Setup could not locate uv to install Python.' >&2; return 1 ;;
        esac
        if ! python_log=$(PATH=/var/empty "$python_uv" --color never python install --no-bin "$PYTHON_VERSION" 2>&1); then
            printf '%s\n' "$python_log"
            return 1
        fi
    elif ! python_log=$(uv --color never python install --no-bin "$PYTHON_VERSION" 2>&1); then
        printf '%s\n' "$python_log"
        return 0
    fi
    printf '%s\n' "$python_log"
    candidate=$(uv python find --no-project --no-python-downloads -- "$PYTHON_VERSION") || return 0
    if [ -x "$candidate" ]; then
        python_proof=$(
            "$candidate" -I - <<'PY'
import json
import sys
from pathlib import Path

path = Path(sys._base_executable).resolve()
info = path.stat()
print(json.dumps([str(path), info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]))
PY
        ) || python_proof=
    fi
}

record_managed_python() {
    [ -n "$python_log" ] && [ -n "$python_proof" ] || return 0
    tools=$(uv tool dir) || return 0
    case "$tools" in /*) ;; *) return 0 ;; esac
    root=$(uv python dir) || return 0
    "$tools/pdomain-ocr-cli/bin/python" -I - "$root" "$python_log" "$python_proof" <<'PY'
import json
import sys
from pathlib import Path

try:
    from pdomain_ops.suite.components import ComponentProbe, ComponentRegistry
    from pdomain_ops.suite.python_components import ManagedPython, uv_installed_build
except ModuleNotFoundError:
    raise SystemExit(0)

root = Path(sys.argv[1])
key = uv_installed_build(sys.argv[2])
if key is None or not root.is_absolute():
    raise SystemExit(0)
path = Path(sys._base_executable).resolve()
info = path.stat()
proof = [str(path), info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]
if proof != json.loads(sys.argv[3]) or not path.is_relative_to(root.resolve() / key):
    raise SystemExit(0)
item = ManagedPython(root, key, path)
fingerprint = item.fingerprint()
if fingerprint is not None:
    ComponentRegistry().record_created(
        "pdomain-ocr-cli", "installer", ComponentProbe("python", item.identity, item.fingerprint), fingerprint,
    )
PY
}

prepare_managed_python

echo "Installing pdomain-ocr ${RELEASE_TAG:-} from $(basename "$WHEEL_FILE")..."
# Build the install command incrementally so we only emit flags when relevant.
# POSIX sh has no arrays — use `set --` to manage args.
#
# pdomain-book-tools is published on the self-hosted pdomain-index-pip
# (GitHub Pages PEP 503 index); bind it via a named `--index` (not the
# deprecated --extra-index-url) so uv can resolve the Requires-Dist entry
# that the wheel's METADATA carries, and so a hostile UV_INDEX env var can't
# outrank it (see the UV_INDEX_STRATEGY comment above). When any CUDA
# version was detected, --torch-backend auto lets uv choose the PyTorch
# CUDA build. OCR does not use CuPy, so this command never passes
# --with pdomain-book-tools[gpu].
set -- --reinstall "$WHEEL_FILE" --index-strategy "$UV_INDEX_STRATEGY" --index "pdomain=${PD_INDEX_URL}"
if [ -n "$TORCH_BACKEND" ]; then
    set -- "$@" --torch-backend "$TORCH_BACKEND"
fi
# Run `uv tool install`, retrying only uv-reported network failures. uv
# already retried each request three times and then printed "Request failed
# after N retries"; the extra attempts wait longer, for an index that is down
# for a minute rather than a moment. A resolver failure ("No solution
# found"), including one caused by a 401/403 index, is never retried.
attempt=1
max_attempts=3
while :; do
    { status=0; uv tool install --python "$PYTHON_VERSION" "$@" 2>&1 || status=$?; echo "$status" > "$WHEEL_DIR/uv.status"; } \
        | tee "$WHEEL_DIR/uv.log"
    status=$(cat "$WHEEL_DIR/uv.status")
    if [ "$status" -eq 0 ]; then
        break
    fi
    # A uv older than the --torch-backend option rejects it. Updating uv is
    # the fix; retrying cannot help.
    if grep -q "torch-backend" "$WHEEL_DIR/uv.log"; then
        echo "❌ uv tool install failed with exit code ${status}. pdomain-ocr was not installed." >&2
        echo "   This uv is too old for the --torch-backend option, which picks the PyTorch CUDA build." >&2
        echo "   Run: uv self update  (or update uv with the package manager that installed it)" >&2
        echo "   Then run the installer again." >&2
        exit "$status"
    fi
    if grep -q "No solution found" "$WHEEL_DIR/uv.log" \
        || ! grep -Eq "Request failed after [0-9]+ retr" "$WHEEL_DIR/uv.log"; then
        echo "❌ uv tool install failed with exit code ${status}. pdomain-ocr was not installed." >&2
        exit "$status"
    fi
    if [ "$attempt" -ge "$max_attempts" ]; then
        echo "❌ uv tool install failed with exit code ${status} after ${max_attempts} attempts because of network errors." >&2
        echo "   pdomain-ocr was not installed. Check your connection, then run the installer again." >&2
        exit "$status"
    fi
    if [ "$attempt" -eq 1 ]; then delay=15; else delay=45; fi
    echo ""
    echo "uv could not reach a package index (attempt ${attempt} of ${max_attempts}). Trying again in ${delay} seconds..."
    sleep "$delay"
    attempt=$((attempt + 1))
done

publish_staged_uv() {
    [ -n "$UV_STAGE" ] || return 0
    tools=$(uv tool dir) || return 1
    case "$tools" in /*) ;; *) return 1 ;; esac
    python="$tools/pdomain-ocr-cli/bin/python"
    result=0
    "$python" -I - "$UV_STAGE" "$UV_DESTINATION" <<'PY' || result=$?
import sys
from pathlib import Path
try:
    from pdomain_ops.suite.components import ComponentRegistry
    from pdomain_ops.suite.component_files import install_staged_uv
except ModuleNotFoundError:
    raise SystemExit(77)
stage, destination = map(Path, sys.argv[1:])
registry = ComponentRegistry()
for name in ("uv", "uvx"):
    if (stage / name).is_file():
        install_staged_uv(registry, "pdomain-ocr-cli", stage / name, destination / name)
PY
    if [ "$result" -eq 77 ]; then
        for file in uv uvx; do
            [ -f "$UV_STAGE/$file" ] || continue
            if [ ! -e "$UV_DESTINATION/$file" ] && [ ! -L "$UV_DESTINATION/$file" ]; then
                ln "$UV_STAGE/$file" "$UV_DESTINATION/$file" || [ -x "$UV_DESTINATION/$file" ] || return 1
            fi
        done
    elif [ "$result" -ne 0 ]; then
        return "$result"
    fi
    [ -x "$UV_DESTINATION/uv" ] || return 1
    export PATH="$UV_DESTINATION:$PATH"
}

publish_staged_uv
if ! record_managed_python; then
    printf '%s\n' 'Setup could not verify ownership of the managed Python build.' >&2
fi

record_tool_claims() {
    tools=$(uv tool dir) || return 0
    case "$tools" in /*) ;; *) return 0 ;; esac
    python="$tools/pdomain-ocr-cli/bin/python"
    [ -x "$python" ] || return 0
    uv_command=$(command -v uv) || return 0
    python_root=$(uv python dir) || return 0
    "$python" -I - "$uv_command" "$python_root" <<'PY'
import sys
from pathlib import Path

try:
    from pdomain_ops.suite.components import ComponentRegistry
    from pdomain_ops.suite.python_components import claim_existing_tools
except ModuleNotFoundError:
    raise SystemExit(0)

claim_existing_tools(
    ComponentRegistry(),
    "pdomain-ocr-cli",
    Path(sys.argv[1]),
    Path(sys.argv[2]),
    Path(sys._base_executable),
)
PY
}

if ! record_tool_claims; then
    printf '%s\n' 'Setup could not verify shared uv and Python ownership. Keep both tools installed.' >&2
fi

LAUNCHER=""
if [ -n "$AUTO_UPDATE_CHECK" ] || [ "$SKIP_MODELS" -eq 0 ]; then
    if ! TOOL_BIN=$(uv tool dir --bin) || [ -z "$TOOL_BIN" ]; then
        if [ -n "$AUTO_UPDATE_CHECK" ]; then
            echo "pdomain-ocr was installed, but uv could not locate its launcher." >&2
            exit 1
        fi
    else
        LAUNCHER="$TOOL_BIN/pdomain-ocr"
    fi
fi
if [ -n "$AUTO_UPDATE_CHECK" ]; then
    if ! "$LAUNCHER" update --auto-check "$AUTO_UPDATE_CHECK"; then
        printf 'pdomain-ocr was installed, but the update preference could not be saved. Run: pdomain-ocr update --auto-check %s\n' \
            "$AUTO_UPDATE_CHECK" >&2
        exit 1
    fi
fi
if [ "$SKIP_MODELS" -eq 0 ]; then
    echo "DocTR is the included OCR engine. Its models find and read text on scanned pages."
    echo "Separate machine-learning layout files help identify page regions and their reading order."
    echo "Checking the DocTR OCR and page layout model files."
    if [ -z "$LAUNCHER" ] || ! HELP=$("$LAUNCHER" --help 2>/dev/null) \
        || ! printf '%s\n' "$HELP" | grep -Fq download-models; then
        echo "This CLI version does not support downloading the model files during setup." >&2
    elif ! PDOMAIN_OCR_MODEL_SOURCE=installer "$LAUNCHER" download-models; then
        echo "Setup could not download the model files. Retry with: pdomain-ocr download-models" >&2
    fi
fi

echo ""
echo "Done! Run: pdomain-ocr page.png"
echo "If 'pdomain-ocr' is not found, add uv's tool bin to your PATH:"
echo "  export PATH=\"\$HOME/.local/bin:\$PATH\""
