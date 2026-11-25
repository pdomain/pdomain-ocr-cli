---
Status: active
Owner: CT
Created: 2026-05-03
Last verified: 2026-11-07
Kind: process
---

# Developing pdomain-ocr-cli

Use `just setup` for development in this repository, or add editable sibling
checkouts when you also need to change upstream code. For end-user installation
and OCR examples, see the [README](README.md).

## Prerequisites

- [`uv`](https://docs.astral.sh/uv/) 0.11.16 or newer
- Python `>=3.11,<3.14` (uv will provision one if needed)
- `git`
- `just` on `PATH`
- For local development with sibling checkouts, use `just local-setup` to
  clone missing `pdomain-book-tools` and `pdomain-ops` repositories. The recipe
  uses the GitHub CLI (`gh`) when cloning is needed.
- For CUDA acceleration, install a compatible NVIDIA driver. See
  [GPU acceleration](docs/architecture/installation-and-updates.md#gpu-acceleration-mechanics).

## Quick start

Two paths depending on what you're doing.

### A. Just developing pdomain-ocr-cli (no pdomain-book-tools edits)

```sh
git clone https://github.com/pdomain/pdomain-ocr-cli.git
cd pdomain-ocr-cli
just setup
```

Setup syncs dependencies from `uv.lock`, provisions PowerShell for installer
tests, installs pre-commit hooks where supported, and refreshes the CLI
version. Run the CLI from the project environment with
`uv run pdomain-ocr page.png`.

### B. Editing pdomain repositories side-by-side

```sh
git clone https://github.com/pdomain/pdomain-ocr-cli.git
cd pdomain-ocr-cli
just setup
just local-dev
```

`local-setup` clones missing `pdomain-book-tools` and `pdomain-ops` sibling
repositories. `local-dev` then:

1. Installs both siblings in editable mode without syncing dependencies.
   It uses the canonical checkout environment created by `just setup`.
2. Writes the `.pdomain-local-mode` marker in that environment. The directory
   defaults to `.venv` and follows `UV_PROJECT_ENVIRONMENT` when set.
3. Prompts you to verify sibling resolution with `just local-check`.

If you also want pdomain-book-tools' own venv (to run its tests):

```sh
(cd ../pdomain-book-tools && just setup)
```

## just recipes

`just --list` is authoritative. Pass recipe variables through the environment:

```sh
AI=1 just ci
COV_FAIL_UNDER=100 just coverage
PYTHON_VERSION=3.13 just wheel-smoke-one
PYTHON_VERSIONS="3.13" just wheel-smoke
```

Both coverage floors default to 100. `PYTHON_VERSIONS` defaults to
`3.11 3.12 3.13`. Highlights:

### General

| Recipe | Purpose |
| --- | --- |
| `setup` | Sync locked dev dependencies, provision PowerShell, install pre-commit hooks and refresh the version. |
| `refresh-version` | Force-reinstall the editable package so `pdomain-ocr --version` re-derives from current git state (hatch-vcs bakes the version at install time, not at runtime — run this after `git pull` / new local tags). |
| `install` | Install `pdomain-ocr` as a `uv tool` from local source, auto-detecting CUDA. |
| `uninstall` | Remove the installed `pdomain-ocr` uv tool. |
| `lint` | Run ruff (with auto-fix). |
| `format` | Run ruff format only. |
| `format-check` | Check formatting without changing files. |
| `lint-check` | Check formatting and lint without changing files. |
| `pre-commit-check` | Run pre-commit on all files. |
| `test` | Run the fast pytest suite. |
| `test-slow` | Run the fast suite and the real-model tests. |
| `test-integration` | Run the real-model integration module without coverage. |
| `test-layout-integration` | Run the default-layout cases from the real-model integration module. |
| `build` | `uv build` — produce sdist + wheel in `dist/`. |
| `wheel-smoke` | Build the wheel, install it into isolated Python 3.11 / 3.12 / 3.13 environments, and run `pdomain-ocr --version`. Override with `PYTHON_VERSIONS="3.13"` for a focused local run. |
| `wheel-smoke-one` | Focused wheel smoke for one interpreter. Set `PYTHON_VERSION=3.11`, `3.12`, or `3.13`. |
| `check-release-deps` | Reject a path source for `pdomain-ops`. Run this separately from the release preflight. |
| `ci` | `setup` → `pre-commit-check` → `lint-check` → `typecheck` → `coverage` → `build` → `wheel-smoke` → `agent-practice-docs check --strict`. Coverage includes the installer tests. |
| `installer-test` | Run the installer contract tests on their own. |
| `ci-slow` | Run `ci`, then `coverage-slow` for full integration coverage. |
| `clean` | Remove caches and `dist/`. |
| `reset` | `clean` + remove `.venv` + `setup`. |
| `upgrade-deps` | Upgrade the lockfile and sync the venv. Refuses in local-dev mode; use `local-upgrade-deps` instead. |
| `local-upgrade-deps` | Upgrade dependencies, sync to the canonical baseline, then restore editable siblings. |
| `update-pdomain-deps` | Raise the `>=` floors of `pdomain-book-tools` and `pdomain-ops` to the latest `pdomain-index-pip` version, keeping any `<` cap. It refuses a release past the cap and skips exact `==` pins; change those by hand. It edits the checkout it runs from. |
| `upgrade-pdomain-book-tools` | Deprecated alias for `update-pdomain-deps`. |
| `release-{patch,minor,major}` | Run release preflight, tag, push `master` and the tag, then build the artifacts and create the GitHub Release. |

Build the Windows CLI setup app from the repository root in Windows
PowerShell. Select a published stable tag whose release has an OCR CLI wheel.

```powershell
.\installer\windows\build.ps1 v0.10.0
```

The executable goes to `dist/windows-setup/OCR-CLI-Setup.exe`. It targets
the tag passed at build time. The build produces an unsigned candidate.
Run `pwsh -NoProfile -File tests/installers/windows_setup_test.ps1` to check
the release selection contract.

Run the native screenshot test in an unlocked desktop session on a
disposable Windows guest with the Visual C++ runtime already installed.
Start with a profile that has no OCR CLI setup registration. Use a fresh
output directory for each run.

```powershell
powershell -NoProfile -STA -ExecutionPolicy Bypass `
  -File .\scripts\windows_native_acceptance.ps1 `
  -InstallerPath .\dist\windows-setup\OCR-CLI-Setup.exe `
  -OutDir .\dist\windows-native-proof
```

Review the numbered PNGs and `result.json` in the output directory. The
script drives setup, checks the installed runtime and user PATH, then
cancels and confirms removal through the registered uninstall command.
It saves diagnostics if a step fails. Run again with `-RemoveOwnedTooling`
and a new `-OutDir` to verify removal of the test's own uv executables,
managed Python, and package cache. Use `-DownloadModels` to exercise
pre-download and `-CaptureSimulatedRuntimePreview` to capture the available
Visual C++ removal option with simulated ownership. Both runs leave the
system runtime unchanged. See the
[Windows CLI setup plan](docs/plans/2026-11-24-windows-cli-setup.md) for
standard-user, UAC, and Installed apps acceptance.

Run `just mac-test` or `just win-test` to dispatch the manual GitHub Actions
install test for the latest published release. The corresponding
`-watch` and `-logs` recipes follow a run or show its failed steps.

The **macOS verifier** workflow offers `candidate`, `gui`, and `all`. The
candidate job builds the checked-out CLI wheel and tests file and folder OCR,
offline reuse, device selection, and terminal uninstall. The GUI job drives
the native CLI Setup app against a published release. Choose `all` to run
both jobs on the standard Apple Silicon runner.

Download command logs, OCR outputs, and native setup screenshots from
**Artifacts** on the run page. The native job fails if the runner cannot
drive the controls or capture a window. CPU is valid when PyTorch reports
MPS unavailable.

### Local-dev

`local-setup` clones missing siblings, and `local-dev` runs it first.
`local-upgrade-deps`, `local-install`, `local-run`, `local-test`, and
`local-test-slow` require the local-dev marker.

The recipes use editable installs in the project environment or the uv tool
environment. `local-upgrade-deps` also refreshes the lockfile before restoring
the editable project dependencies.

| Recipe | Purpose |
| --- | --- |
| `local-setup` | Clone any missing sibling pd-* repositories. |
| `local-dev` | Switch to local-dev mode with editable siblings and the shared marker. |
| `local-check` | Print local-dev mode and per-sibling resolution. |
| `local-upgrade-deps` | Upgrade dependencies, then restore editable siblings. |
| `local-install` | Install `pdomain-ocr` as a `uv tool` with editable `pdomain-book-tools`; direct `pdomain-ops` resolves from the registry. |
| `local-uninstall` | Remove the `uv tool` install. |
| `local-run` | Run this checkout's CLI with the shared local-dev environment. |
| `local-test` | Run the fast suite against editable siblings. |
| `local-test-slow` | Run the full suite, including slow integration tests, against editable siblings. |

Run `just local-dev` to prepare the shared environment in the canonical
checkout. Then run `local-run` from that checkout or from a linked worktree.
Put `--` before the recipe name so Just forwards CLI options.

```sh
just -- local-run page.png --layout-debug
just local-check
```

After `local-install`, run `pdomain-ocr page.png`. The tool tracks this checkout
and editable `pdomain-book-tools`. It resolves `pdomain-ops` from the package index.

To revert to the published version:

```sh
just local-uninstall
curl -sSL https://raw.githubusercontent.com/pdomain/pdomain-ocr-cli/master/install.sh | sh
```

## Project layout

```text
pdomain_ocr_cli/
├── ocr_to_txt.py         # CLI entry point and high-level orchestration
├── _cli_args.py          # argument parsing and model defaults
├── _startup_notices.py   # update-check preferences and GPU notices
├── _terminal_uninstall.py # terminal uninstall command
├── _ocr/
│   ├── _policy.py          # effective flag policy and no-op warnings
│   ├── _batch_plan.py      # image expansion, output planning, collision checks
│   ├── _batch_run.py       # batch execution and per-image status
│   ├── _ocr_startup.py    # OCR and layout model startup
│   ├── _runtime.py        # backend adapters and batch runtime errors
│   ├── _page_processing.py # page layout, reorganization, and output selection
│   ├── _artifacts.py      # atomic page artifact writes and transactions
│   ├── _model_security.py # model trust-boundary warnings
│   ├── _hf_models.py      # model resolution and prefetch via pdomain-book-tools
│   ├── _image_decode.py   # image decoding and batch pixel budget
│   ├── _image_limits.py   # size and pixel-count admission checks
│   └── _pipeline.py       # shared helpers, including quote and dash cleanup
└── _updates/
    ├── _self_update.py   # explicit release checks and updater handoff
    ├── _update_check.py  # background GitHub-tag update notices
    ├── _update_stage.py  # verified wheel and relocatable environment
    └── _update_worker.py # activation, runtime verification, and offline rollback
```

Files prefixed with `_` are package-internal. The single public entry
point is `pdomain_ocr_cli.ocr_to_txt:main` (wired via `[project.scripts]`).

## Release

Releases are driven by `just release-patch`, `just release-minor`, or `just release-major`.
The release script requires a clean `master` that is neither behind nor
diverged from `origin/master`. Local commits ahead of the remote are allowed
and will be pushed. It then runs
`just ci-slow`, creates an annotated `vX.Y.Z` tag, and pushes `master` and the
tag. It then builds the release archives and attaches them to the GitHub
Release. The automated release workflows were removed on 2026-09-13.

`pdomain-ops`, `pdomain-book-tools`, and `pdomain-book-contracts` resolve from
the self-hosted pdomain package index. Keep release dependency sources
index-based and run `just check-release-deps` to check the `pdomain-ops` source.

`install.sh` and `install.ps1` install the
[latest stable GitHub release](https://github.com/pdomain/pdomain-ocr-cli/releases/latest).
Use `pdomain-ocr update` to upgrade a supported uv tool installation.
The [installation and update architecture](docs/architecture/installation-and-updates.md)
describes the release wheel, installer checks, and update handoff.

Publishing to the pip index is a separate, manual step, with no scheduled
fallback:

```bash
(cd ../pdomain-index-pip && ./scripts/publish-index.sh)
```

Versioning is managed by `hatch-vcs` from git tags. `pyproject.toml`
has no hardcoded version.

## Known quirks

- The earlier `Makefile.local` pattern was merged into the task runner.
  The `justfile` now owns the `local-*` recipes, which call
  `scripts/local-*.sh`. The old `*-local` names remain deprecation aliases.
- Pylance / Pyright may flag `pdomain_book_tools.layout.adapters.pp_doclayout`
  and `transformers.utils` as unresolved. Those are intentional lazy
  imports (heavy dependencies loaded only when needed). Point your IDE at
  `.venv/bin/python` to silence them.
- `pyproject.toml`'s pytest `filterwarnings` still ignores the
  `defusedxml.cElementTree is deprecated` `DeprecationWarning` that
  `defusedxml` 0.7.1 raised on import. `defusedxml` is no longer in
  `uv.lock`, so the filter may now be unused.
