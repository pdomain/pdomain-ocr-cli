---
Status: active
Owner: CT
Created: 2026-07-13
Last verified: 2026-11-13
Kind: architecture
Supersedes:
  - docs/plans/2026-05-29-pdomain-ocr-cli-review-remediation.md
---

# CLI orchestration

## Agent Index

- **Kind:** architecture
- **Status:** active
- **Read when:** changing CLI execution flow, batching, runtime setup, output planning, artifact writes, image limits, model pins, installers, dependency bounds, startup notices, releases, or the boundary with sibling repositories.
- **Search terms:** CLI orchestration, RunPolicy, BatchPlan, RuntimeSession, PageOutputTransaction, batch errors, output collisions, rollback, image limits, installer digest, first-index, dependency bounds, release preflight, repository boundary.

## Ownership and data flow

`pdomain_ocr_cli.ocr_to_txt.main()` is the console entry point that the updater
verifies. The launcher dispatches commands, prepares the OCR run, and reports
its final status. Positional page inputs start OCR. Flags choose options for
that run. The launcher dispatches `download-models`, `update`, and `uninstall`
as separate maintenance commands. Prefix an input named after a command with
`./` to route it to OCR. The private `_ocr` package contains the model, batch,
page, and artifact modules described below.

1. `_cli_args` defines the command-line options, validates their values, and
   converts parsed arguments to typed settings. OCR and `download-models`
   use the same model defaults.
2. `RunPolicy` converts arguments into effective layout, reorganization,
   diagnostic, and warning behavior.
3. `BatchPlan` expands inputs into page jobs and planned artifact paths before
   model startup.
4. `_ocr_startup` resolves and loads the OCR models after planning succeeds.
   It also loads layout, illustration, and validation tools when the run
   needs them. `_runtime` adapts the backends. Its `RuntimeSession` owns the
   predictor, device, and batch runner. It normalizes batch exceptions and
   validates result counts.
5. `_batch_run` builds each batch, tracks progress and errors, and returns
   the run totals to the launcher. It calls `_image_decode` to check and
   decode each image. Images that would exceed the batch pixel budget wait
   for the next batch.
6. `_page_processing` applies layout and reorganization to one OCR result,
   normalizes its text, and prepares the requested artifacts.
7. `PageOutputTransaction` stages JSON, illustration crops, and the final
   text file, then promotes the text file last. A failed promotion rolls
   those files back.

The CLI builds the fine-tuned DocTR predictor through the two-checkpoint-path
`get_finetuned_torch_doctr_predictor` call. `pdomain-book-tools` owns the
predictor's internal detection and recognition batch sizes. Its defaults are
`det_bs=2` and `reco_bs=128`; the CLI does not expose overrides.

## Execution invariants

`BatchPlan` expands inputs and rejects output collisions **before** model
resolution or load. Invalid inputs and plan failures exit with a clear
`ERROR:` line and never start OCR. Model or layout resolve/load failures also
exit as clean CLI errors (not raw stack traces for expected resolve paths).

A backend exception becomes `BatchRuntimeError`, and a batch must return
exactly one result per submitted image.

Batch planning uses the upstream image format check. It reads 16 bytes from
the file and accepts a recognized suffix or header. Unreadable files and
files shorter than 16 bytes are skipped.
Every candidate image passes an admission check before it joins a batch.
Files over 100 MiB or 100,000,000 decoded pixels are rejected as a per-image
error, and the rest of the batch continues. The size and image-header checks
report the observed value. Pillow and OpenCV decoder-limit messages report
the limit. `ocr_to_txt` sets
`OPENCV_IO_MAX_IMAGE_PIXELS` on import, before anything loads cv2, unless the
caller already set it. A cv2 error that names `CV_IO_MAX_IMAGE_PIXELS` becomes
`ImageLimitError`, which names the path and the limit. The byte limit is
checked again on the bytes actually read, and the read stops one byte past the
limit, so a file that grew after the `stat` is rejected without loading it all.

A chunk holds at most 400,000,000 decoded pixels, about 1.2 GB. That is what
the default `--batch-pages 4` could already hold at the per-image limit, so
only larger `--batch-pages` values change. An image that would overrun the
chunk starts the next chunk instead. The first image in a chunk is always
admitted. The CLI does not time out a page. Stopping native OCR mid-call
would need a separate process, and this command does not do that.

The CLI sets the internal `PD_OCR_LAYOUT_DEBUG` and
`PD_OCR_LAYOUT_DEBUG_FILE` settings from its layout-debug options.

`PageOutputTransaction` stages the JSON sidecar, illustration crops, and the
final text file as exclusive temporary files, then promotes them. The text
file is promoted last, after the other successfully staged artifacts. Crop
source or encoding failures can warn and omit an illustration while text still
commits. Text presence alone does not prove that every requested crop exists. If
promotion fails, the transaction removes new files and restores the ones it
replaced. Files staged before a failed commit are removed. When rollback also
fails, the CLI reports the affected paths. A `KeyboardInterrupt` during commit
stays a `KeyboardInterrupt`, and its rollback notes print before the interrupt
summary. Diagnostic snapshots and the layout-debug report stay outside the
transaction.

A crash, `SIGKILL`, or power loss mid-commit can leave hidden `.bak` and
`.stage` files next to the outputs. A later run scans each output directory
once, before it stages anything, and handles the leftovers for each file it is
about to write. If the destination is missing, recovery prefers the newest nonempty backup.
If every backup is empty, it restores the newest empty backup instead.
Every other leftover is superseded and removed. The run prints a warning for
each file it restores, removes, or cannot clean up. A backup that a successful
commit cannot delete also prints a warning, and the page still counts as
written.

Leftovers for a file the later run does not write stay in place. Stale
sidecars or crops from an earlier run with other flags are not removed.
Concurrent runs writing to the same output directory are not locked against
each other. Two runs writing the same page can remove each other's staged
files.

## Trust and network boundaries

OCR and layout checkpoints are trusted inputs. The default OCR model is
`pdomain/pdomain-ocr-models` at commit
`8b7f9b31d55015d16febaa99ae1d42960904028c`, the commit behind the tag `v0.7`.
The repository owner can move a tag. The commit identifies fixed content.
For the default repository, the CLI warns about a mutable revision such as
`main` or `latest`. It treats commit-like and version-shaped values as
pinned because it cannot distinguish a tag from a branch offline. Custom
checkpoint paths and repositories also print a warning. The CLI
does not sandbox model deserialization itself. `pdomain-book-tools` loads
DocTR checkpoints with `torch.load(..., weights_only=True)` and rejects any
checkpoint that is not a plain state dict of tensors.
`tests/ocr/test_upstream_safe_load.py` guards that upstream behavior: it scans the
installed package for any `torch.load` without `weights_only=True`, checks that
a pickled object is refused at load time, and checks that the CLI passes no
`torch_load` override.

The layout source flags require PP-DocLayout. `--local-layout-dir` loads an
existing checkpoint directory without contacting the Hub for layout files.
The OCR models can still require downloads. A directory that disappears
during startup produces a local error. `--hf-layout-repo`
opts in to trusting a custom Hub checkpoint and prefetches its latest weights.
The parser rejects a Hub ID that also names a local path. See the
[layout options](../usage/cli-usage.md#layout-detection).

The startup notices cover updates and GPU availability. Automatic update
checks run only when enabled through the environment or saved preference.
`--no-auto-update-check` and `PD_OCR_NO_UPDATE_CHECK` can suppress them.
A failed automatic check stays silent unless `PD_OCR_DEBUG` is set. In that
mode, an exception prints `update check failed: {type}: {message}` to stderr
without a traceback. The
message is the exception's own text and is not scrubbed. Three failures print
`update check failed: {reason}` with a fixed reason and no response data: a
response that is not a usable tag list, such as a rate-limit reply; no stable
tag; and an unparseable installed version.

See [installation and updates](installation-and-updates.md) for wheel
verification, dependency sources, retry rules, model prefetch, and the Windows
runtime check.

## Dependency bounds

Every direct runtime dependency has an upper bound or an exact pin.
`pdomain-book-tools` is `>=0.31.3,<0.32`, so a book-tools patch release
reaches users without a CLI release, and a new 0.x minor does not. The build backends are
pinned exactly at `hatchling==1.33.0` and `hatch-vcs==0.5.0`.
`tests/tooling/test_dependency_metadata.py` enforces both rules, including every
optional extra. It parses each requirement, so an environment marker cannot
stand in for a version cap. `pillow` is `>=11.0,<13`. `pdomain-book-contracts`
and `pdomain-ops` are `0.x` packages capped at `<1`. Those three ranges are
wider than one next-major step. No decision records why.

Every external pre-commit hook is pinned to a full commit SHA, with a
`# frozen: vX.Y.Z` comment naming the version. The local
`require-frozen-hook-revs` hook fails any other `rev:`. `just update-hooks`
runs `pre-commit autoupdate --freeze`, which bumps hooks and keeps SHA pins;
plain `autoupdate` would write tags back. The third-party `pre-commit-update`
hook was removed because it can only write tags.

## Repository boundary

This repository owns the `pdomain-ocr` command and the scripts that install
and release that command. `pdomain-book-tools` owns OCR, layout,
reorganization, the rotation angle, and checkpoint loading.
`pdomain-book-contracts` owns the shared curly-quote and em-dash helpers in
`pdomain_book_contracts.text.text_normalize`. `apply_text_normalizations` in
`pdomain_ocr_cli/_ocr/_pipeline.py` calls those helpers before the page text is
written. This repository does not keep a second implementation. The two
flags stay off unless the user passes them. Cleanup changes the text output
only; it does not mutate the page used for JSON. No long-s or ligature map
runs on that path.

`pdomain-index-pip` publishes the wheel. The batch OCR path calls
`pdomain_ops.gpu.doctr_batch.run_doctr_batch`, which sets
`page.ocr_rotation_degrees` from the degree list that
`pdomain-book-tools` returns. The CLI reuses those angles for layout and crops.

If the backend lacks `Document.from_images_ocr_via_doctr`,
`_runtime.run_doctr_batch` retries through
`run_doctr_batch_single_image_compat`. That path retains each page's rotation
degrees. Other backend errors keep their normal error path.

No long-s or ligature normalizer exists in this repository or in
`pdomain-book-tools` 0.31.0. Open work, including a shared installer, is on
the [roadmap](../roadmap.md).

## Task automation

The standalone `justfile` owns the task recipes. `ci` runs these steps in order:

1. Setup and pre-commit.
2. Read-only format and lint checks.
3. Type checking and fast coverage.
4. Installer tests, build, and wheel smoke.
5. Strict agent-practice-docs checks.

Wheel smoke checks Python 3.11, 3.12, and 3.13 by default. `ci-slow` runs
`ci` and then `coverage-slow`; it does not replace coverage with a plain test
run.

`AI=1` writes the full recipe log to `.ci-ai.log` and prints one result line.
Both coverage floors default to 100 and accept environment overrides. The
Makefile shim was removed in `10cbac7`; scripts now call `just` directly.
The existing `local-run` recipe still delegates to a missing `run` recipe.
`UV_NO_SYNC=1 uv run pdomain-ocr …` remains the documented local CLI command.

## Release boundary

Releases run locally, and GitHub runs nothing automatically. The
CI, dependency-refresh, and release workflows were removed on 2026-09-13.
The two remaining install workflows use manual dispatch. Run
`just mac-test` for macOS or `just win-test` for Windows.
`just release-{patch,minor,major}` calls `scripts/do-release.sh`. It runs the
`just ci-slow` preflight, creates and pushes the tag, builds the wheel and
sdist, and creates the GitHub Release with those assets
(`scripts/release-common.sh`). Publishing the pip index is a separate local
command, `./scripts/publish-index.sh`, in `pdomain-index-pip`.

## Evidence

Verified against the repository at `7af73fc` on 2026-11-07, by reading code
and tests. The v0.9.1 release preflight `make ci-slow` passed with 468 tests.
The image-limit, transaction, model-pin, installer, and dependency sections
were re-read on 2026-11-12 against `fix/spec-review-followups` at `211708f`.
That branch's `make ci-slow` passed on 2026-11-10 with 537 tests. This docs
pass did not re-run it. On 2026-11-13 the pin and the batch-rotation boundary
were updated for `pdomain-book-tools` 0.31.0 and `pdomain-ops` 0.12.2.

- Sources: `pdomain_ocr_cli/ocr_to_txt.py`, the policy, planning, runtime,
  artifact, image-limit, and model-security modules under `pdomain_ocr_cli/_ocr/`,
  `_updates/_update_check.py`, `_startup_notices.py`, `install.sh`, `install.ps1`,
  `pyproject.toml`, `scripts/do-release.sh`, and `scripts/release-common.sh`.
- Tests: `tests/ocr/test_policy.py`, `tests/ocr/test_batch_plan.py`,
  `tests/cli/test_main_*.py`, `tests/ocr/test_artifacts.py`,
  `tests/ocr/test_image_limits.py`, `tests/ocr/test_opencv_io_max_image_pixels.py`,
  `tests/ocr/test_model_security.py`, `tests/updates/test_update_check_network.py`,
  `tests/cli/test_startup_notices.py`, `tests/installers/test_install_sh.py`,
  `tests/installers/test_install_ps1.py`, `tests/tooling/test_dependency_metadata.py`, and
  `tests/ocr/test_upstream_safe_load.py` (added 2026-11-07).
- History: commits `87f066a`, `bcf8807`, `a0c2054`, `0287e2c`, `1c3993c`,
  and `9e8b089`; workflow removal `7041179`; installer checks `23f263e`;
  update-check diagnostics `b9e1f02`; dependency bounds `7b0f4f7`; model pin,
  image limits, and rollback `7af73fc`; spec review fixes on branch
  `fix/spec-review-followups` (`ddf6f3f` to `211708f`). Upstream predictor defaults landed in
  `pdomain-book-tools` commit `5585d27`.

The 2026-11-13 architecture pass checked crop failure handling, artifact
recovery ranking in `_artifacts.py`, and rotation propagation. The crop test
`test_main_extract_illustrations_imencode_returns_false_no_tmp_swallows_unlink`
now lives in `tests/cli/test_main_illustrations.py`. The rotation test
`test_single_image_compat_keeps_rotation_degrees` now lives in
`tests/ocr/test_upright_layout.py`. The worktree baseline at `10cbac7` passed
`just test` with 522 tests, 16 skipped, and 100% configured coverage.

At `bb50564`, the layout source change passed `just ci` with 915 tests and
100% configured coverage. `tests/cli/test_parse_args.py` covers incompatible
source flags and invalid paths. `tests/ocr/test_runtime.py` covers source-specific
loader options and paths that disappear during startup. An offline CPU run
of `tests/fixtures/title_page_001.png` produced the same text with the default
layout model and its local snapshot.
