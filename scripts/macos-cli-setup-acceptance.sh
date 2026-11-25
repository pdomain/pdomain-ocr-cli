#!/bin/sh
set -eu

if [ "$#" -ne 2 ] || ! printf '%s\n' "$1" | grep -Eq '^v[0-9]+\.[0-9]+\.[0-9]+$'; then
    printf '%s\n' 'Usage: macos-cli-setup-acceptance.sh vMAJOR.MINOR.PATCH EVIDENCE_DIR' >&2
    exit 2
fi
release=$1
repo=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd -P)
mkdir -p -- "$2"
output=$(CDPATH='' cd -- "$2" && pwd -P)
entries=$(ls -A "$output")
if [ -n "$entries" ]; then
    printf '%s\n' 'Choose an empty evidence directory.' >&2
    exit 2
fi

if [ "$(uname -s)" != Darwin ] || [ "$(uname -m)" != arm64 ]; then
    printf '%s\n' 'OCR CLI native setup acceptance requires Apple Silicon macOS.' >&2
    exit 1
fi

console_user=$(/usr/bin/stat -f '%Su' /dev/console)
runner_user=$(id -un)
{
    /usr/bin/sw_vers
    /usr/bin/xcodebuild -version
    printf 'Release %s\n' "$release"
} >"$output/runner.log" 2>&1
if [ "$console_user" != "$runner_user" ]; then
    printf '%s\n' 'Native setup tests need a logged-in desktop session for the runner user.' | tee -a "$output/runner.log" >&2
    exit 1
fi

scratch=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/ocr-cli-setup.XXXXXX")
trap 'rm -rf -- "$scratch"' EXIT
trap 'exit 1' HUP INT TERM
scratch=$(CDPATH='' cd -- "$scratch" && pwd -P)
if ! /bin/sh "$repo/installer/macos/build.sh" "$release" "$scratch/build" >"$output/build.log" 2>&1; then
    cat "$output/build.log" >&2
    exit 1
fi

project="$repo/installer/macos/ui-tests/SetupAcceptance.xcodeproj"
if ! TEST_RUNNER_OCR_SETUP_APP="$scratch/build/Install OCR CLI.app" \
    TEST_RUNNER_OCR_SETUP_SCRATCH="$scratch/storage" \
    TEST_RUNNER_OCR_SETUP_EVIDENCE="$output" \
    TEST_RUNNER_OCR_SETUP_VERIFIER="$repo/scripts/macos-verify.sh" \
    TEST_RUNNER_OCR_SETUP_VERSION="${release#v}" \
    /usr/bin/xcodebuild test -project "$project" -scheme SetupAcceptance \
    -destination 'platform=macOS,arch=arm64' -parallel-testing-enabled NO \
    -derivedDataPath "$scratch/derived" -resultBundlePath "$output/SetupAcceptance.xcresult" \
    -test-timeouts-enabled YES -default-test-execution-time-allowance 2400 \
    >"$output/xcodebuild.log" 2>&1; then
    tail -n 80 "$output/xcodebuild.log" >&2
    printf '%s\n' 'Native setup acceptance failed. See xcodebuild.log and the available result bundle.' >&2
    exit 1
fi

[ -d "$output/SetupAcceptance.xcresult" ] || exit 1
set -- "$output/01-install-options.png" "$output/02-installing.png" "$output/03-ready.png" \
    "$output/04-uninstall-preview.png" "$output/05-uninstall-complete.png"
for snapshot; do
    if [ ! -s "$snapshot" ]; then
        printf 'Missing setup screenshot: %s\n' "$snapshot" >&2
        exit 1
    fi
done
checksums=$(/usr/bin/shasum -a 256 "$@")
distinct=$(printf '%s\n' "$checksums" | /usr/bin/awk '{ print $1 }' | sort -u | wc -l)
if [ "$distinct" -ne "$#" ]; then
    printf '%s\n' 'Setup checkpoints produced duplicate window PNGs.' >&2
    exit 1
fi
printf 'Native setup install and removal passed. Evidence: %s\n' "$output"
