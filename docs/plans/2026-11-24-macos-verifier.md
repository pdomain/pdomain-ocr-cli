---
kind: plan
status: draft
owner: CT
created: 2026-11-24
last_verified: 2026-12-29
---

# macOS Installer and Setup App Verification Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

## Progress as of 2026-12-29

Tasks 1 and 2 are written: `.github/workflows/macos-verifier.yml`,
`scripts/macos-verify.sh`, `scripts/macos-cli-setup-acceptance.sh`, and the
test project in `installer/macos/ui-tests/` (`6af580b`). GitHub shows no run
of the workflow, so nothing is accepted yet. The boxes stay open until a run
passes. Task 3 belongs to the GUI repo and was not checked here.

## Goal

Verify how the CLI and OCR Simple GUI run on macOS. Test CLI file and
folder inputs and compute detection. Test the native installer
and the installed GUI window with downloadable screenshots. The
[install route plan](2026-11-24-macos-install-routes.md) covers the full
installation and removal matrix.

## Architecture

A manual GitHub Actions workflow runs jobs on independent `macos-26`
runners. The candidate job tests the wheel built from the selected commit.
The `gui` job uses XCUITest to click through the CLI's AppKit setup app,
which installs a published wheel. A companion manual workflow in `pdomain-ocr-simple-gui` drives the
installed app window and its native file and folder pickers.

## Tech Stack

GitHub Actions, Apple Silicon macOS, POSIX shell, uv, Python, Swift, AppKit,
and XCUITest.

**Spec:** The [verification contract](#verification-contract) below.

## Global Constraints

- Start from `47ab564` or its descendant. Use the free standard `macos-26`
  runner on this public repo.
- Use `workflow_dispatch`, `contents: read`, and the checkout and upload
  action pins from `.github/workflows/macos-install.yml`.
- Give each job fresh tool, launcher, managed Python, cache, and settings
  directories. Disable automatic update checks.
- Keep the release installer's digest and expected-tag checks. The candidate
  job installs its own wheel directly. The setup worker keeps its existing
  published-release contract.
- Run local CI before committing. Push and dispatch the verifier only after
  the owner authorizes those actions.

## Verification contract

| Job | What it proves | Evidence |
| --- | --- | --- |
| `candidate` | The checkout wheel installs with arm64 managed Python. OCR handles one file, a folder, and a recursive folder. The one-file run also works offline. | Install log, command transcripts, device report, text, and JSON |
| `gui` | The CLI setup app responds to external clicks, installs through its real worker, reaches ready state, and completes native removal. | Window PNGs, XCTest results, and worker log |
| `native-window` in the app repo | The installed OCR Simple GUI window renders its web UI, opens both native pickers, shows Mac-specific compute settings, and can be removed. | Window and picker PNGs, device report, and launcher log |

Upload evidence from each CLI repository job even on failure as
`macos-verifier-<job>-<run-attempt>`. Retain it for 14 days. Include the
checkout SHA and the wheel version or published release tag. Open
**Actions → run → Artifacts** to download the PNGs, or run
`gh run download RUN_ID -n macos-verifier-gui-1` for a first attempt.
[Downloading workflow artifacts](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/download-workflow-artifacts)

## Review Focus

- Reject a launcher or base interpreter outside the job's private root.
- Fail if the installer resolves a published release other than the selected
  tag. Report which artifact each job actually tested.
- Fail on a worker error, missing launcher, missing window, failed capture,
  or timeout. Retain the evidence available at failure.
- Require the fixture's existing 60% word overlap threshold and a valid
  one-page JSON sidecar. The candidate job checks offline output parity.

### Task 1. Verify the candidate CLI on macOS

**Files:** Create `.github/workflows/macos-verifier.yml` and
`scripts/macos-verify.sh`. Reuse `tests/fixtures/known_good_page.png` and
`tests/fixtures/known_good_page.gt.txt`. Use the current installer workflow's
word-overlap calculation.

- [ ] Give the workflow a manual `suite` input with choices `candidate`,
  `gui`, and `all`. Default to `candidate`.
- [ ] Build one wheel from the checkout. Install it with uv from its local
  path, using the same dependency index and index strategy as `install.sh`.
  Select Python 3.13. Set `UV_MANAGED_PYTHON=1` and
  `UV_PYTHON_SEARCH_PATH=/var/empty`. Set `UV_TOOL_DIR`,
  `UV_TOOL_BIN_DIR`, `UV_PYTHON_INSTALL_DIR`, `UV_CACHE_DIR`,
  `HF_HOME`, `XDG_CONFIG_HOME`, and `PD_SUITE_DATA_DIR` inside a new
  root under `RUNNER_TEMP`. Start with empty caches and install directories.
- [ ] Check the installed version against the wheel. Run `--check-runtime`
  on the isolated launcher and confirm its base Python is arm64 and under
  the managed Python directory.
- [ ] Expose `scripts/macos-verify.sh ocr LAUNCHER OUT_DIR` to run
  the existing fixture with `--save-json` and validate its outputs.
  In the candidate job, rerun with a new output directory and
  `HF_HUB_OFFLINE=1` and `TRANSFORMERS_OFFLINE=1`. Require identical text
  after normalizing line endings and trailing whitespace, and the same
  multiset of recognized words in JSON.
- [ ] Stage the same fixture as `Input scans/page.png` and
  `Input scans/Nested pages/page.png`. Add a plain text file beside the
  root image. Run the installed launcher with `--save-json --output-dir`
  and a fresh output directory for each of these cases.

  | Input | Required text and JSON output basenames |
  | --- | --- |
  | `"Input scans/page.png"` | `page` |
  | `"Input scans"` | `page` |
  | `--recursive "Input scans"` | `page` and `Nested pages/page` |

  Check the exact set of text and JSON paths. Each output pair must meet the
  fixture threshold and contain a one-page JSON sidecar. Compare recognized
  words with the one-file result. Confirm the scratch input tree is intact.
- [ ] Probe the installed CLI's Python for `sys.platform`, `platform.machine()`,
  and PyTorch's MPS build and availability flags. Require Darwin arm64.
  Compare the CLI's existing model-load `device=` lines with
  `torch.backends.mps.is_available()`. Expect `mps` when available and
  `cpu` otherwise. Save the probe and each command's exit status, stdout,
  and stderr. CPU is a valid result on the standard runner.
- [ ] Run local CI. Accept the hosted run when the artifact includes the
  candidate commit, expected output files, and matching device evidence.

### Task 2. Click through the running setup app and export screenshots

**Files:** Add the `gui` job and a macOS UI test project and shared scheme
under `installer/macos/ui-tests/`. Keep `installer/macos/build.sh` as the app
build entry point. Add stable accessibility identifiers in
`installer/macos/Setup.swift` where the test needs them.

- [ ] Build the normal signed app bundle for the selected published tag.
  Have the macOS UI test target launch that exact bundle. Use
  `XCUIApplication.launchEnvironment` to pass the isolated paths from Task 1
  to the app and its real worker.
- [ ] Start with a hosted runner proof using
  `xcodebuild test -destination 'platform=macOS'`. Require the app window to
  appear, the Install button to become hittable, and one checkbox click to
  change its state. Save a window PNG and the `.xcresult`. If the runner
  cannot deliver clicks or capture the window, fail the GUI job and upload
  the diagnostics. Keep the CLI job results independent.
- [ ] Find controls by accessibility identifier or visible label. Use
  `XCUIElement.click()` to turn off model download and automatic updates
  when selected, click Install, and click Uninstall… after setup succeeds.
  Verify the checkbox values before installing. Use bounded waits for
  visible states and assert the controls listed below. Verify the launcher
  with `--check-runtime` and the one-image OCR fixture before opening the
  uninstall preview. Use **Back to Install** once and verify the launcher
  is still present. Return to the preview, leave the optional cleanup
  boxes off, and click **Uninstall OCR CLI**. Verify removal completes. [Apple's XCUIElement reference](https://developer.apple.com/documentation/xcuiautomation/xcuielement/)
- [ ] Capture the app window with `XCUIElement.screenshot()` at each state
  below, including completion of removal. Save the PNGs as XCTest
  attachments and export them from the result bundle. Watch for the Installing OCR CLI
  status immediately after clicking Install. Capture the available window
  on failure. Attach the text from the app's log pane and retain the
  `.xcresult`.
  [Apple's screenshot API](https://developer.apple.com/documentation/xcuiautomation/xcuiscreenshot)
- [ ] Verify that all five PNGs decode, have nonzero dimensions, and differ.
  Upload available evidence even on failure. Name the artifact in the job
  summary and review the first hosted run for readable controls and text.
- [ ] Run local CI and document workflow dispatch and screenshot retrieval in
  `DEVELOPMENT.md`.

| PNG | Required app state |
| --- | --- |
| `01-install-options.png` | Review prompt, model and update checkboxes, and enabled Install button. |
| `02-installing.png` | Installing OCR CLI status, visible progress bar, and disabled Install button. |
| `03-ready.png` | OCR CLI is ready status, Copy Terminal Command button, and Show in Finder button. |
| `04-uninstall-preview.png` | Review the paths below status, removal paths in the log, and enabled Uninstall OCR CLI and Back to Install buttons. |
| `05-uninstall-complete.png` | Status confirms OCR CLI is absent and the Done button is available. |

### Task 3. Smoke-test the installed OCR Simple GUI window

**Owner:** `pdomain-ocr-simple-gui`. Extend its existing
`.github/workflows/macos-install.yml` and reuse
`scripts/macos_native_acceptance.py` and
`scripts/macos_native_controls.applescript`. Keep this check in the app
repository's manual workflow.

- [ ] Add a `native-window` workflow mode that runs the window smoke test.
  Reuse the current-source bundle build and install helpers. Launch
  `OCR Simple GUI.app` from the test's isolated Applications directory.
  Let it start its own local server.
- [ ] Require the window titled **OCR Simple GUI** and the rendered source
  controls inside its `WKWebView`. Capture `01-app-window.png`.
- [ ] Use the System Events driver to click **Choose file...**. Require an
  attached native sheet with a **Choose File** button. In a scratch directory
  with a supported file and a subfolder, check that selecting the file enables
  confirmation. Capture `02-file-picker.png` and cancel the sheet.
- [ ] Click **Browse folder...**. Require an attached native sheet with a
  **Choose Folder** button. Check that a regular file cannot be chosen and
  a folder can. Capture `03-folder-picker.png` and cancel the sheet.
- [ ] Open **Settings → Compute** in the app. Read the real backend's
  `/api/config` and require `platform=darwin`. Check that the panel shows
  Metal availability when the app reports MPS or the Mac-specific CPU-only
  message when it reports CPU. Require CUDA setup guidance to be absent.
  Capture `04-compute-settings.png`.
- [ ] Let the smoke mode use normal device detection. Report
  `torch.backends.mps.is_built()` and `torch.backends.mps.is_available()`
  from the installed app's Python, plus the app's detected device. Accept a
  matching CPU result. GitHub lists Apple Silicon for standard runners and
  advertises GPU hardware acceleration for its macOS arm64 XLarge tier.
  [Standard runners](https://docs.github.com/en/actions/reference/runners/github-hosted-runners) ·
  [Larger runners](https://docs.github.com/en/actions/reference/runners/larger-runners)
- [ ] Click the native close button. Confirm the window closes and the
  owned backend exits after its normal idle period. Reuse the existing
  native uninstall test to cancel once, reopen **Uninstall OCR Simple GUI**,
  confirm removal, and verify the app bundles and tool are gone. Keep
  screenshots of the uninstall preview and completion.
- [ ] Require all four window, picker, and settings PNGs. Use the existing
  screenshot helper with the app in front and verify each PNG decodes. Fail if the runner cannot drive
  the controls or capture the window. Upload available screenshots,
  `results.json`, and the launcher log on failure as well as success.
  Browser tests cover uploads, OCR, and exports.
