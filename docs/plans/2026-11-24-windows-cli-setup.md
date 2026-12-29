---
kind: plan
status: draft
owner: CT
created: 2026-11-24
last_verified: 2026-12-29
---

# Windows CLI Setup Executable Plan

## Progress as of 2026-12-29

The setup app and its test script exist: `installer/windows/` and
`scripts/windows_native_acceptance.ps1` (`d4d66ba` to `eee1c15`). Runs on a
Windows guest on 2026-11-24 and 2026-11-25 passed with v0.10.0. They covered
install, cancel, default removal, removal of owned uv files, and installing and
removing the Visual C++ runtime. The recorded results say `elevated: true`, so
the standard-user check is still open. No release includes the setup app. The
boxes were not matched one by one to the results.

The results are outside git, on omarchy-main, in
`/mnt/work/projects/pdomain/.artifacts/ocr-cli-dist-evidence-20261229`. Start with
`windows-install-uninstall-evidence/index.html`.

## Goal

Give Windows users an x64 setup executable for OCR CLI and an uninstall
entry in Windows Installed apps. Keep the terminal installer available.

## Architecture

A small .NET Framework WinForms executable embeds the setup worker, the
existing PowerShell installer, and a release tag. The worker calls the
existing installer and registers a per-user removal entry after it gets the
exact uv executable, tool directory, and launcher. The removal entry uses
retained PowerShell files, so users can delete the downloaded setup EXE.

## Tech Stack

C#, WinForms, Windows PowerShell 5.1, uv, and the user registry.

## Global Constraints

- Install for the current user. Reuse the existing Visual C++ runtime
  prompt and verified wheel download. Keep OCR data and shared dependencies
  by default.
- Use the existing CLI command installer on Linux.
- Build and test a local unsigned candidate before adding signing or release
  automation. Test the native flow on a disposable standard-user Windows VM.

### Build and verify

- [ ] Build `OCR-CLI-Setup.exe` from a selected stable release tag. Verify
  the embedded installer targets that tag even when a newer release exists.
- [ ] Drive the setup window, verify a new terminal finds the launcher,
  and run the one-image OCR fixture.
- [ ] Delete the downloaded EXE. Open the Windows Installed apps entry,
  cancel once, then confirm. Check that the launcher, uv tool environment,
  and owned registration disappear while input, output, and shared files
  remain.
- [ ] Verify native setup checks Visual C++ before enabling Install. Decline
  the separate runtime install and confirm no OCR wheel, tool, or launcher
  appears. Verify a restart-required response keeps OCR installation
  disabled. Confirm that an already adequate runtime needs no changes.
- [ ] Verify that a runtime installed by setup is eligible for removal only
  after its exact registration is recorded and still matches.
- [ ] Check the native uninstall preview with owned and shared dependencies.
  Eligible choices start off. Shared and unverified dependencies cannot be
  selected. Declining the extra Visual C++ warning keeps the runtime.
- [ ] Run `scripts/windows_native_acceptance.ps1` with `-InstallerPath` and
  a fresh `-OutDir`. Review numbered screenshots of the setup, runtime, and
  removal steps along with the result and diagnostic logs. The script uses
  the registered uninstall command directly. Keep the Installed apps UI
  and runtime prompts in the [Windows verification plan](2026-11-24-windows-verifier.md).
