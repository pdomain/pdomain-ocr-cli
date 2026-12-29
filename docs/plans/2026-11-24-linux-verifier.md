---
kind: plan
status: draft
owner: CT
created: 2026-11-24
last_verified: 2026-12-29
---

# Local Linux CLI and GUI Verification Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

## Progress as of 2026-12-29

Not started. `scripts/linux-verify.sh` does not exist. The public `install.sh`
was checked once with v0.11.0, in an isolated prefix with one real scan.

## Goal

Verify the installed CLI and OCR Simple GUI on local Linux. Exercise the
shell, direct uv, and GUI AppImage routes in an independent lifecycle
test.

## Architecture

Run the terminal checks in a disposable x86_64 Linux VM or container.
Use a disposable desktop VM or the project's GUI sandbox for desktop
tests. In each repo, add `scripts/linux-verify.sh MODE CASE OUT_DIR`.
Keep per-run home and XDG paths. Use a desktop with AppImage
support for the actual AppImage test.

## Tech Stack

POSIX sh, a PTY driver, uv, Python, AppImage, Playwright, and desktop
automation with screenshot capture.

## Global Constraints

- Run `smoke` and `routes` independently and export artifacts locally.
- Keep the CPU baseline required. Exercise CUDA only on an available GPU
  runner and record the device. Keep terminal tests out of the host's home.
- Record distribution, architecture, desktop session, release or commit,
  and whether the AppImage came from the release or the checkout.

## Coverage audit

CLI installer tests cover release checks and model options with test
doubles. Its wheel smoke checks a project venv. GUI installer tests cover
AppImage dispatch, missing-asset fallback, and shell uninstall with test
doubles. Its browser suite covers product behavior. The audited workflow
definitions contain no Linux job that pairs a real install with removal.
The GUI README identifies published AppImage releases and a release with
no AppImage asset. Use that distinction to test both download routes.

### Task 1. Run product smoke tests

- [ ] Run the installed CLI against a single file, a flat folder and a
  recursive folder. Require the expected text and JSON paths and record
  the actual compute device.
- [ ] Launch the installed GUI from its desktop entry when the route
  creates one. Confirm the local page loads, open file and folder
  pickers, and check Linux Compute guidance. Capture the installer,
  app window or browser, and relevant settings. Verify clean shutdown.
- [ ] Reuse the existing browser suite for uploads, OCR and exports.

### Task 2. Test the missing installer and uninstaller routes

| Product | Install | Remove and verify |
| --- | --- | --- |
| CLI | Documented `curl … \| sh` in a clean home. Repeat with pre-existing uv and with model download skipped. | Run `pdomain-ocr uninstall --preview`, cancel, then confirm. Check default retention and run separate opt-in cleanup cases. |
| CLI and GUI | Direct `uv tool install` from the package index | Run the installed launcher and direct `uv tool uninstall`. Verify launcher and environment removal. |
| GUI | Piped `install.sh` with `--no-appimage`, then a release without the AppImage asset | Test interactive `uninstall.sh` via PTY and unattended `-y` on separate installations. Check launcher, registration and any owned shortcut. |
| GUI | Piped shell dispatch to a published AppImage when available, plus direct launch of an AppImage built from the checkout | Drive wizard cancel and confirm. Verify app and uninstall desktop entries. Launch each in turn and verify native removal and data retention. |

- [ ] Run GUI shell fallback in the headless environment and desktop
  dispatch in the desktop environment. Test the GUI `--download-models`
  shell route, which forces a uv install and prefetches models. Exercise
  the Wayland-only unattended AppImage dispatch independently. If a
  published AppImage is
  unavailable, record that path as untested and report the local build
  result separately. Record launch, extraction or FUSE failures as such.
- [ ] Snapshot settings, user files, shared runtimes and cached models
  before removal. Test optional cleanup only for installer-owned
  assets. Check that shared assets and unrelated desktop entries survive.
  Confirm shell removal retains the downloaded installer AppImage. Use
  the native uninstaller when verifying removal of both receipt-managed
  desktop entries.
- [ ] Keep per-route stdout, stderr, exit status, before and after path
  checks, and screenshots. Return a failed status for any broken route
  and identify unavailable capabilities in the report.
