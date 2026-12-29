---
kind: plan
status: draft
owner: CT
created: 2026-11-24
last_verified: 2026-12-29
---

# macOS Install and Uninstall Route Coverage Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

## Progress as of 2026-12-29

Not started. `.github/workflows/macos-install-routes.yml` and
`scripts/macos-verify-no-tools.sh` do not exist.

## Goal

Verify the missing macOS install and removal paths for the CLI and OCR
Simple GUI. Keep the [app and CLI smoke tests](2026-11-24-macos-verifier.md)
independently runnable.

## Architecture

Add a manual `.github/workflows/macos-install-routes.yml` in each repo.
Use a fresh standard `macos-26` runner per case. Reuse existing release,
native install, and removal helpers and run one launch or runtime check
before removing each installation.

## Tech Stack

GitHub Actions, Apple Silicon macOS, POSIX shell, uv, Python, AppKit,
and the existing GUI click drivers.

## Global Constraints

- Use released wheels for published routes and record the tested tag and
  script SHA. Build candidate native bundles from the selected checkout.
- Give each case fresh tool, launcher, Python, cache, config, and data paths.
  Snapshot user files and shared dependencies before removal.
- Use real supported entry points and retain their integrity checks.
- Run local checks before committing. Push and dispatch only when authorized.

## Coverage audit

| Route | Existing coverage | Add on macOS |
| --- | --- | --- |
| CLI shell installer | Hosted `macos-install.yml` runs `sh install.sh` and real OCR. Unit tests exercise options and wheel verification. | Feed the release script through stdin as documented. Run terminal uninstall preview, cancel, and confirm. Cover default model prefetch versus `--skip-models` across cases. |
| CLI native setup and terminal removal | `tests/installers/test_macos_setup_worker.py` uses fake uv. `test_terminal_uninstall.py` checks dispatch. | Exercise real AppKit default removal, settings removal, and eligible model, uv, and Python cleanup. Reuse the native smoke driver. |
| GUI shell installer and uninstaller | Hosted `published-cli` runs `sh install.sh -y` and browser acceptance. Shell tests cover cancellation and `-y` with test doubles. | Run the documented piped install and shell uninstall. Use a real PTY for interactive cancellation and confirmation. Run unattended `-y` separately. Test shell removal of both terminal installs and native installs with receipts. |
| GUI native setup and uninstaller | Hosted `checkout-native` installs, launches, cancels uninstall, and confirms default removal. It forces user Applications. | Reuse that baseline. Verify automatic user fallback and the writable system Applications path with both bundles, plus opt-in data and dependency removal. |
| Direct uv for either product | CLI wheel smoke uses a venv. Existing macOS workflow definitions exercise installer scripts. | Install the published package directly from the documented index and remove it with `uv tool uninstall`. Check the real launcher and environment. |
| Clean Mac without active developer tools | Standard workflow tests start with a hosted image that includes Xcode tooling. | Prove the missing developer directory and missing Python preconditions for the CLI and for the GUI's separate native installer branch. |
| Rosetta entry | CLI test checks script source markers. Both scripts contain translated-launch branches. | Where available, run both scripts under Rosetta as files and through stdin. Confirm file invocation returns to arm64 and stdin mode reports the supported recovery path. |

### Task 1. Implement the release and direct uv cases

- [ ] Select one named route per case. Run a real terminal launch before
  removal. Check exact version, executable, and uv environment. Validate the
  single-page OCR fixture for CLI installer cases and the local home page
  for GUI installer cases.
- [ ] Verify preview and cancellation leave the installed tool usable.
  Confirm removal and check that the tool and its owned integration entries
  disappear. Direct uv removal tests begin with a direct uv install.
- [ ] Reuse the current GUI default native acceptance. Add a second route
  that removes the native install using `uninstall.sh`. Verify it uses
  the retained receipt helper and cleans the app bundles and receipt.
- [ ] For the native destination cases, verify user Applications with a
  blocked system destination and system Applications when both target paths
  are absent and the directory is writable without elevation. Keep occupied
  entries untouched. Report unavailable host placements explicitly.

### Task 2. Exercise setup with no active developer toolchain

**Files:** Add the `no-tools` job and create
`scripts/macos-verify-no-tools.sh`. Use `install.sh` and
`installer/macos/setup-worker.sh` from the checkout.

- [ ] Before moving tools, require `RUNNER_ENVIRONMENT=github-hosted` and
  `uname -m` equal to `arm64`. Resolve the latest stable tag once. Set up
  the private paths used by the release case and copy
  the two installer scripts and `release-tag` into a private payload
  directory. Prepare any helpers that need Xcode before the change.
- [ ] In the hosted job, move the standalone Command Line Tools directory
  and the installed Xcode bundles outside developer tool discovery paths.
  Clear `DEVELOPER_DIR`, reset the active selection, and record what
  moved. Register a cleanup trap to restore tool paths and the selection
  before job teardown. Use bounded paths and leave `/usr/bin` intact.
- [ ] Require `/usr/bin/xcode-select -p` to fail immediately before setup.
  Confirm uv starts, then require
  `uv python find --no-project --no-python-downloads -- 3.13` to fail with
  no compatible Python, using the worker's isolated managed-Python settings.
  Record both probes. Run the copied worker with `install skip disabled`.
  Verify the published tag, isolated launcher, arm64 managed interpreter,
  and successful runtime probe.
- [ ] Run the shared one-image OCR check against that launcher. Add a focused regression
  in `tests/installers/test_install_sh.py` with fake uv and an unavailable
  toolchain predicate. Isolate the predicate in the test harness without
  giving release installs an environment override. Verify the install uses
  `PATH=/var/empty` and a uv failure reports its output and fails setup.
- [ ] Run local CI. Accept the authorized hosted run only if the observed
  toolchain probe fails and the installer, runtime, and OCR checks pass.

- [ ] Repeat the no-tools preflight for GUI with the native bundle built
  before moving tools. Drive the actual installer so it supplies the native
  ownership directory. Require managed arm64 Python, launch the installed
  app, and use its matching uninstaller. Keep the shell-only route separate.
- [ ] Complete the CLI route with confirmed terminal removal. Seed a real
  saved preference before testing `--remove-settings`.

### Task 3. Verify cleanup and report coverage

- [ ] Run fresh opt-in ownership cases for both products. Verify CLI saved
  settings removal and GUI app data removal. Verify eligible models, owned
  uv, and the exact owned Python build disappear only when selected.
  Use real installer-created ownership. Verify shared assets and unrelated
  files survive and the preview shows shared dependencies as ineligible.
- [ ] Check default removal preserves OCR inputs and outputs, settings,
  models, shared uv, and shared Python. For GUI also compare saved app data.
- [ ] Record routes, expected and actual install locations, kept and removed
  paths, logs, and screenshots. Give missing host capabilities an explicit
  result. Upload the report even on failure.
