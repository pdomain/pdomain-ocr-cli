---
kind: plan
status: draft
owner: CT
created: 2026-11-23
last_verified: 2026-11-23
---

# CLI Option Standardization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

## Goal

Make per-run OCR and layout options explicit while keeping `pdomain-ocr pages/`
as the shortest way to run OCR.

## Architecture

The parser owns flag names, mutually exclusive choices, and input validation.
The existing layout resolver and runtime adapter own source selection and
loading. The launcher keeps OCR as its default action and dispatches
`download-models`, `update`, and `uninstall` as separate tasks.

## Tech Stack

Python 3.11 through 3.13, argparse, pdomain-book-tools, Hugging Face Hub,
pytest, Ruff, basedpyright, and Docgraph.

**Spec:** The [proposed command contract](#proposed-command-contract) below.

## Global Constraints

- Start from `7dc664d` on `feat/ocr-cli-help-groups` or its descendant.
- Preserve `pdomain_ocr_cli.ocr_to_txt:main`, `--check-runtime`, and the existing
  maintenance command names and behavior.
- Keep `pdomain-book-tools>=0.31.3,<0.32`. Reuse its layout loader and the
  CLI's existing model cache and prefetch helpers.
- Keep the default OCR and PP-DocLayout model pins, output formats, and
  update preference and environment-variable behavior.
- Preserve OCR words and caption text under the existing policy. The
  experimental flag may remove only the same figure-internal words it can
  remove today.
- Keep configuration files, named profiles, new subcommands, and package
  moves outside this change. Run `AI=1 just ci` before each implementation
  commit.

## Proposed command contract

Keep page files and directories as positional inputs. Use named options for
choices on that run. Reserve one-letter options for help, recursion, and
output directory. Tesseract uses `-l` for language, and OCRmyPDF uses
`-j` for jobs. Keep `--layout-backend` and `--save-json` as long options.
[CLI Guidelines on flags](https://clig.dev/#arguments-and-flags) ·
[Tesseract CLI usage](https://tesseract-ocr.github.io/tessdoc/Command-Line-Usage.html) ·
[OCRmyPDF option definitions](https://github.com/ocrmypdf/OCRmyPDF/blob/main/src/ocrmypdf/cli.py)

| Area | Public spellings |
| --- | --- |
| Inputs and outputs | `IMAGE_OR_DIR …`, `--recursive/-r`, `--output-dir/-o DIR`, `--save-json`, `--extract-illustrations` |
| Hugging Face OCR models | `--hf-repo REPO_ID`, `--hf-revision REVISION`, `--hf-detection-file PATH`, `--hf-recognition-file PATH` |
| Local OCR models | `--local-detection-file PT_FILE`, `--local-recognition-file PT_FILE` |
| Layout | `--layout-backend {none,contour,pp-doclayout-plus-l}`, `--local-layout-dir DIR`, `--hf-layout-repo REPO_ID`, `--layout-confidence THRESHOLD` |
| Reading order | `--no-reorganization`, `--no-illustration-placeholders` |
| Text normalization | `--straight-quotes`, `--em-dash-to-double-hyphen` |
| Diagnostics and experiments | `--validate-reorganization`, `--save-reorganization-diagnostics`, `--layout-debug`, `--layout-debug-dir DIR`, `--experimental-drop-figure-words` |
| General and performance | `--help/-h`, `--version`, `--batch-pages N`, `--no-auto-update-check` |

Replace `--layout-checkpoint` with the two source options. A local checkpoint
is a directory of PP-DocLayout files. A remote checkpoint is a Hugging Face
model repository. The flags are mutually exclusive and require the
`pp-doclayout-plus-l` backend, which is already the default.

| Existing spelling | Replacement |
| --- | --- |
| `--no-reorg` | `--no-reorganization` |
| `--validate-reorg` | `--validate-reorganization` |
| `--save-reorganize-diagnostics` | `--save-reorganization-diagnostics` |
| `--experimental-drop-layout-words` | `--experimental-drop-figure-words` |
| `--no-update-check` | `--no-auto-update-check` |

Require full long-option names for OCR. Remove the hidden `-R`, `-sq`, `-ed`,
`--edl`, and `--save-pre-reorg-json` aliases before publishing the new CLI
interface. Keep `-r`, `-o`, and `-h`.

## Review Focus

- Two explicit layout sources, a missing local directory, an invalid Hub
  ID, a directory that shadows a Hub ID, and a non-model layout backend
  fail before downloads or device initialization. Task 1 covers these cases.
- Explicit local weights load offline. The same path never falls through
  to Hub resolution if it is missing. Task 1 covers both outcomes.
- An explicit remote repo uses the Hub, carries the existing trust warning,
  and supplies the upstream adapter's remote-checkpoint opt-in. Task 1
  covers dispatch and error reporting.
- Renamed flags keep the behavior of raw JSON, layout-assisted crops,
  diagnostic export, word preservation, and per-run update suppression.
  Task 2 covers those paths and rejects old spellings.
- The built launcher still accepts the common invocation and all maintenance
  help commands. Task 2 checks the entry point and the real model paths.

## Task 1: Separate local and Hub layout sources

**Files:** `pdomain_ocr_cli/_cli_args.py`, `pdomain_ocr_cli/_ocr/_hf_models.py`,
`pdomain_ocr_cli/_ocr/_runtime.py`, `pdomain_ocr_cli/_ocr/_model_security.py`,
`pdomain_ocr_cli/_ocr/_ocr_startup.py`, `tests/test_parse_args.py`,
`tests/test_hf_models_argparse.py`, `tests/test_runtime.py`,
`tests/test_model_security.py`, `tests/test_main_errors.py`, and
`tests/_fakes.py`.
Update the layout examples in `docs/usage/cli-usage.md` and
`docs/architecture/layout-aware-ocr.md` in this task.

**Interface:** `CliArgs.local_layout_dir: Path | None` and
`CliArgs.hf_layout_repo: str | None` replace the ambiguous
`layout_checkpoint` field. Keep the existing
`resolve_layout_source(args) -> tuple[str | None, str | None, str]`
result for repository ID, revision, and display text.

- [ ] Add parser tests for mutual exclusion, missing directories, regular
  files in place of directories, invalid Hub IDs, and the old option.
  Assert that either source flag with `none` or `contour` fails before
  model prefetch or device setup. Add source and runtime tests for
  local-only load, remote prefetch and opt-in, a cwd directory that shadows
  a Hub ID, a local directory that disappears after parsing, the pinned
  default, and skipped layout with reorganization off.
- [ ] Run the focused tests and confirm failures against the old CLI.
- [ ] Add a mutually exclusive argparse group. Reject either source flag
  unless the backend is `pp-doclayout-plus-l`. Expand a local directory to
  an absolute path and verify it is a directory before startup. Validate
  Hub IDs with the Hub library. The locked adapter recognizes existing
  paths as local, so reject a Hub ID that resolves to such a path with an
  error that explains how to choose the intended source.
- [ ] Use the upstream resolver for the existing defaults when neither
  source flag is set. Build explicit source results in the CLI resolver.
  For a local source, recheck that the directory exists and return
  `(None, None, str(path))`. Pass `path.as_posix()` to the detector with
  `local_files_only=True` so it recognizes absolute paths, including Windows
  network paths. Report a missing directory as a local error and skip
  layout Hub prefetch. Keep the trust warning for custom local weights.
  For a Hub source, return
  `(repo_id, None, f"{repo_id}@latest")` and keep the existing prefetch and
  trust warning. Treat the explicit
  `--hf-layout-repo` selection as the opt-in required by the upstream adapter
  and pass `trust_remote_checkpoint=True` only for that source. Document it
  in help and usage. If run policy skips layout, skip layout prefetch and
  detector loading.
- [ ] Run the focused checks below. Update the help and layout reference for
  the two source choices. Run `AI=1 just ci` and commit locally.

```sh
uv run pytest -n auto --no-cov tests/test_parse_args.py tests/test_hf_models_argparse.py \
  tests/test_model_security.py tests/test_runtime.py tests/test_main_errors.py
```

## Task 2: Apply the remaining option names and verify the CLI

**Files:** `pdomain_ocr_cli/_cli_args.py`, `pdomain_ocr_cli/_ocr/_policy.py`,
`pdomain_ocr_cli/_ocr/_batch_run.py`, `pdomain_ocr_cli/_ocr/_page_processing.py`,
`pdomain_ocr_cli/_ocr/_ocr_startup.py`, `pdomain_ocr_cli/_startup_notices.py`,
`tests/test_parse_args.py`, `tests/test_main_flag_wiring.py`,
`tests/test_update_check_bypass.py`, `tests/test_pipeline_integration.py`,
and the CLI usage and layout references.
Search source, tests, installer scripts, and active docs for every old name
before finalizing the change.

**Interface:** The spellings in the command contract become the accepted
public names. Keep internal fields where they already express the right
behavior. The update preference file and the `PD_OCR_NO_UPDATE_CHECK`
environment variable retain their meaning.

- [ ] Add a parser test for the complete public help and alias contract.
  Test exit code 2 for each removed spelling and for abbreviated long
  flags. Update existing CLI behavior tests to use the new names and
  confirm they fail against the old parser.
- [ ] Apply the name table, remove the hidden aliases, and update error
  messages, warnings, tests, and examples. Test raw text and JSON, the
  illustration-only layout exception, diagnostic files, no silent word
  loss, and the per-run update-check override through the public entry
  point.
- [ ] Run `AI=1 just ci` and `AI=1 just test-integration`. Run the offline
  fixture below with the pinned OCR weights already cached. Check
  `pdomain-ocr --help` and each maintenance command's help from the built
  wheel.
- [ ] Commit locally after the gates. Record the final CLI contract in the
  usage and architecture docs, then apply the repository's Docgraph
  plan-completion workflow.

Set `layout_snapshot` to the local snapshot directory for
`CT2534/PP-DocLayout_plus-L` at revision
`32d3ea36944213ce46f157e9255852620e30eeca`. Run the fixture through the
public entry point.

```sh
out_dir=$(mktemp -d)
HF_HUB_OFFLINE=1 uv run pdomain-ocr --no-auto-update-check \
  --local-layout-dir "$layout_snapshot" --save-json -o "$out_dir" \
  tests/fixtures/title_page_001.png
```

Check `$out_dir/title_page_001.txt` against
`tests/fixtures/title_page_001.expected.txt` using the integration test's
normalization. Verify that `$out_dir/title_page_001.json` contains the
reorganized OCR output.
