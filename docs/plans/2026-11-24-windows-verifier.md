---
kind: plan
status: draft
owner: CT
created: 2026-11-24
last_verified: 2026-12-29
---

# Local Windows CLI and GUI Verification Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

## Progress as of 2026-12-29

`scripts/windows-verify.ps1` does not exist. Many of the routes were run by
hand on a Windows guest on 2026-11-24 and 2026-11-25, with v0.10.0. The
[setup plan](2026-11-24-windows-cli-setup.md) says where the results are.
The boxes were not matched one by one to them.

## Goal

Verify the installed CLI and OCR Simple GUI on local Windows. Run the
installer and uninstaller route checks independently of the product smoke
tests.

## Architecture

Use a disposable Windows 11 x64 VM with a standard user and an interactive
desktop. Run the test scripts locally. Use a fresh snapshot for each
installer route and another snapshot for Visual C++ runtime tests.
Keep the current hosted smoke workflows available. In each repo, add
`scripts/windows-verify.ps1` with `-Mode smoke|routes`, `-Case`, and `-OutDir`.
Reuse the existing acceptance and installer drivers.

## Tech Stack

Windows PowerShell 5.1, uv, Python, Edge, Playwright for browser tests,
and Windows UI Automation for native installer controls and screenshots.

## Global Constraints

- Test the documented entry points as a standard user. Use a VM snapshot
  for any runtime changes. Record approval for UAC manually when required.
- Use separate local modes for `smoke` and `routes`. Keep the CPU path
  required. Report CUDA as untested without suitable local GPU hardware.
- Record candidate SHA or release version. Store outputs, screenshots and
  logs locally in a run-specific directory outside the target install.

## Coverage audit

Both `.github/workflows/windows-install.yml` files pipe the checked-out
PowerShell script into Windows PowerShell 5.1. The CLI workflow runs real
OCR. The GUI workflow drives the installed web app in Edge. These jobs
leave removal untested and use images with the Visual C++ runtime present.
GUI `docs/runbooks/windows-acceptance.md` records a standard-user proof
and identifies the remaining folder and GPU gaps. CLI installer tests
exercise runtime and uninstall logic with test doubles. The GUI native
installer tests use scratch paths and registry substitutes.

### Task 1. Run CLI and installed-app smoke tests

- [ ] Run CLI one-file, folder, and recursive cases with the macOS
  fixture tree. Verify text and JSON paths, normalize CRLF for text
  checks, and record the actual device.
- [ ] Launch the installed GUI from its Start menu entry. Require the
  expected local page, open the browser's file and folder pickers,
  and capture the window and Compute settings. Check Windows CUDA
  guidance on the CPU snapshot. Close and verify the backend exits.
- [ ] Reuse `scripts/windows_acceptance.py` for real OCR, edits and
  exports when running browser acceptance.

### Task 2. Test the missing installer and uninstaller routes

| Product | Install | Remove and verify |
| --- | --- | --- |
| CLI | Piped release PowerShell, then script-file invocation on a fresh snapshot | Run `-UninstallPreview`. Decline once, then confirm `-Uninstall`. Verify launcher and tool disappear while settings, OCR files and shared dependencies survive. |
| CLI | Double-click the candidate `OCR-CLI-Setup.exe` | Run OCR from a fresh terminal, then cancel and confirm via Windows Installed apps. Verify the launcher, uv environment, and registration are gone. |
| CLI and GUI | Direct indexed `uv tool install` | Run the installed launcher and `uv tool uninstall`. Check the launcher and tool environment are gone. |
| GUI | Piped release PowerShell, then script-file invocation on a fresh snapshot | Use `uv tool uninstall pdomain-ocr-simple-gui` for terminal-only installs. Verify the launcher and tool environment disappear. |
| GUI | Build and click `OCR-Simple-GUI-Setup.exe` | Verify installed launch and cancel once. Confirm removal through the Start menu on one snapshot and Windows Installed apps on another. Verify both shortcuts, owned program files and the HKCU registration disappear. |

- [ ] With a missing runtime, exercise CLI and GUI installer decline and
  approval of UAC on separate snapshots. Verify approved setup can run
  OCR. Require the CLI setup EXE to block OCR installation until the runtime
  is ready. On decline, confirm it left no CLI tool or registration. For the
  terminal installers, record and clean any residual uv tool.
  With a preinstalled runtime, assert setup preserves it. Exercise optional runtime removal
  only for a runtime the installer installed and can prove it owns.
- [ ] On a separate native GUI install, run the receipt-backed
  `uninstall.ps1` with `-Yes -KeepVcRuntime`. Check the same owned paths
  and registry entry as the interactive uninstall.
- [ ] Test eligible opt-in model, uv, and managed Python removal through
  each product's cleanup controls. Verify shared or pre-existing assets
  remain ineligible. Confirm GUI user data stays by default and remove
  the app data only when explicitly selected. Cover the GUI last-app suite
  selection and the sibling-present case separately. Clear suite removal
  for the retention test. For CLI runtime removal, decline the second
  `REMOVE RUNTIME` prompt once and verify the CLI is still removed.
- [ ] Record device, preview and confirmation outcomes, before and after
  paths and registry entries, and screenshots for native controls. Report
  any unsupported or unavailable route separately.
