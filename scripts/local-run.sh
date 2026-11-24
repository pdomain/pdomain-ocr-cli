#!/usr/bin/env bash
# Run this checkout with the shared local-dev environment.
#
# Requires local-dev mode. Forward all arguments to the OCR CLI.
set -euo pipefail

# uv installs into UV_PROJECT_ENVIRONMENT when that is set and into .venv
# otherwise, so mirror the same rule instead of hardcoding either name. The
# pd-suite devcontainer sets ".venv-container" because the workspace is a bind
# mount shared with the host; a plain checkout outside a container gets .venv.
venv_under() {
    case "${UV_PROJECT_ENVIRONMENT:-}" in
    "") printf '%s/.venv' "$1" ;;
    /*) printf '%s' "$UV_PROJECT_ENVIRONMENT" ;;
    *) printf '%s/%s' "$1" "$UV_PROJECT_ENVIRONMENT" ;;
    esac
}

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
GIT_COMMON_DIR="$(git -C "$REPO_ROOT" rev-parse --path-format=absolute --git-common-dir)"
CANONICAL_REPO_ROOT="$(dirname "$GIT_COMMON_DIR")"
PROJECT_VENV="$(venv_under "$CANONICAL_REPO_ROOT")"
MARKER="$PROJECT_VENV/.pdomain-local-mode"

if [[ ! -f "$MARKER" ]]; then
    echo "ERROR: not in local-dev mode. Run 'just local-dev' first." >&2
    exit 1
fi

# Use the current source with the shared editable dependencies.
cd "$REPO_ROOT"
exec env VIRTUAL_ENV="$PROJECT_VENV" uv run --active --no-sync python -m pdomain_ocr_cli.ocr_to_txt "$@"
