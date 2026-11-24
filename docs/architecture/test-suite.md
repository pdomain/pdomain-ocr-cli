---
Status: active
Owner: CT
Created: 2026-07-13
Last verified: 2026-11-13
Kind: architecture
Supersedes:
  - docs/specs/2026-05-28-test-suite-reorganization-design.md
  - docs/plans/2026-05-28-test-suite-reorganization.md
---

# Test-suite architecture

## Agent Index

- **Kind:** architecture
- **Status:** active
- **Read when:** changing tests, coverage policy, OCR test doubles, installer tests, PowerShell setup, or fast and slow CI gates.
- **Search terms:** test suite, pytest, coverage, FakePage, shared fixtures, slow integration, real OCR, pwsh, installer contract, word preservation.

## Suite structure

Run a subsystem on its own with `uv run pytest --no-cov tests/ocr/`, or choose
another folder from the table.

| Folder | Coverage |
| --- | --- |
| `tests/cli/` | Parsing, startup, command output, and end-to-end CLI behavior with fakes. |
| `tests/ocr/` | Batch planning, image handling, layout, models, and artifacts. |
| `tests/updates/` | Update checks, activation, validation, and rollback. |
| `tests/installers/` | Shell and PowerShell installation and removal. |
| `tests/integration/` | OCR and layout with real models. |
| `tests/tooling/` | Just launchers, dependency metadata, and agent hooks. |

The test suite separates fast, deterministic checks from slow, model-backed
integration tests. The fast suite covers CLI behavior, policy, output planning,
artifact safety, warnings, model resolution, installers, dependency metadata,
and image limits.
It uses controlled fakes in place of heavy OCR and layout dependencies. It still
exercises real CLI orchestration and output-writing paths.

Tests marked `slow` use real OCR and layout models, download pinned model assets
when necessary, and validate recognized text and default-layout behavior. The
fast suite does not claim to validate model inference.

Shared scaffolding lives in `tests/_fakes.py` and `tests/conftest.py`. Slow
integration tests retain a local invocation helper because their real-model
lifecycle differs from the mocked fast path.

## Shared fixtures and fakes

`tests/conftest.py` provides the common CLI harness, dependency replacements,
and repeatable image inputs. `tests/_fakes.py` provides shared document, page,
word, snapshot, array, and argument stand-ins.

`FakePage` records `reorganize_page` calls. It deterministically recomposes output
from seeded body text, layout words, illustration placeholders, and captions.
Fast tests therefore assert written text instead of relying only on mock call
arguments. These fakes validate CLI wiring and output contracts. They do not
replace slow tests of production OCR and reorganization.

## Fast and slow gates

The fast gate runs the default pytest suite without tests marked `slow`. The
slow gate adds model-backed integration tests for real OCR and default layout.
Use `just test-integration` for only the real-model module, or
`just test-layout-integration` for its default-layout cases. Both focused
recipes disable coverage.

The full fast and slow suites use branch coverage. The configured floor is
100%. The `COV_FAIL_UNDER` and `COV_FAIL_UNDER_SLOW` environment variables can
override the respective recipe floors. The percentage applies after the
exclusions in `pyproject.toml`.

Those exclusions include `__main__` guards, `NotImplementedError`, explicit
coverage pragmas, and functions whose names match the configured `_load_*`,
`_pick_device`, or `_run_doctr_batch` patterns. The percentage measures code
coverage. Use the real-model tests for inference checks.

CLI model-registry contract tests supply the optional registry API as a test
double. Tests that exercise the registry itself run when the installed
dependency provides it. The coverage gate runs from the locked dependencies.

## PowerShell and installer coverage

PowerShell is a required test dependency. `scripts/ensure-pwsh.sh` provisions
it through repository setup; missing `pwsh` is a setup failure, not a reason to
skip installer tests.

`tests/installers/test_install_ps1_cuda.py` invokes the real CUDA-detection helpers.
`tests/installers/test_install_ps1.py` and `tests/installers/test_install_sh.py` exercise the installer
entry points with fake release responses and package installs. They cover
piped invocation, package indexes, installer flags, model prefetch, update
preferences, and release selection.

`tests/installers/test_install_ps1_vc_runtime.py` loads the function definitions from
`install.ps1`'s syntax tree without running its main body. It replaces the
download, signature, elevation and file-version calls with PowerShell fakes,
so the Windows-only bootstrap, runtime and main-flow steps run on Linux.
Signer parsing and chain lookup run against real certificates built in the
test. Linux .NET does not enforce Windows file-sharing modes, so the file lock
was checked on Windows instead. The main-flow
tests use a fake `uv` that fails with real uv error text to cover exit codes
and retries.

The installer checks use real PowerShell processes on this Linux test host.
On 2026-11-13 the fixed installer also ran on real Windows PowerShell 5.1 as a
standard user, through install, retry and one-page CPU OCR. The
[Windows proof](../research/2026-11-13-windows-installer-proof.md) lists what
those runs did not cover, mainly the restart-required exit codes.

`tests/updates/test_cli_update.py` uses test doubles to cover approval, install
guards, saved preferences, and platform handoffs.
`tests/cli/test_download_models.py` checks that prefetch uses the OCR defaults
and reports download failures.

Installed-wheel checks on Linux and native Windows verified update activation
through the existing launcher. Separate Linux checks verified fresh model
downloads and offline cache reuse. See the
[update verification record](installation-and-updates.md#update-verification)
for the rollback and recovery cases and the remaining limits.

## Word preservation

Tests enforce the no-silent-word-drop invariant for CLI wiring paths. Caption
handling, illustration-placeholder suppression, and reorganization with
controlled fakes preserve OCR words. A word may move or receive a role label,
but it must not disappear silently. `--no-illustration-placeholders` suppresses
only the placeholder; caption text remains.

A fast test also checks the default layout path with a multiset oracle.
`tests/ocr/test_default_layout_word_preservation.py` mocks DocTR and PP-DocLayout,
runs default reorganization, and asserts that every OCR word survives.
A second test shows that `--experimental-drop-figure-words`
may drop figure-internal words. This is the only exception.

The same module runs overlapping regions, a figure with a caption, and two
columns through the real `Page.reorganize_page` and the real validator under
`--validate-reorganization`. The cases compare each word's text and position
to catch changes, moves, and drops. They use fixed fake layouts. They do not cover words outside every region.

The slow test `test_ocr_default_layout_keeps_every_word_on_two_column_page`
runs real OCR and the real `pp-doclayout-plus-l` model on
`tests/fixtures/two_column_page.png` with `--validate-reorganization`. It
compares word counts by text before and after reorganization.

## Implementation deviations

The implementation took five different directions from the original design:

- Commit `cf36030` expanded scope into production code by reporting corrupt
  inputs per image instead of aborting a batch.
- Commit `d887fc0` centralized PowerShell provisioning in
  `scripts/ensure-pwsh.sh` through `make setup`, instead of separate CI and
  devcontainer changes.
- The fast content oracle uses deterministic `FakePage` recomposition. Real
  recognized text remains the slow suite's responsibility.
- The initial split of `test_main_mocked.py` left two large successor
  modules. The CLI folder now groups those cases by behavior, including
  startup, batch processing, image decoding, output, and interruptions.
- The slow integration suite retained its local invocation helper because its
  real-model lifecycle differs from the mocked fixture.

## Evidence

The original suite was verified on 2026-07-13. The paths below point to
the current files.

- Code and configuration: `tests/_fakes.py`, `tests/conftest.py`, `justfile`,
  and `pyproject.toml`.
- Fast CLI behavior: `tests/cli/test_main_flag_wiring.py` and the focused
  `tests/cli/test_main_*.py` modules.
- Slow behavior: `tests/integration/test_pipeline_integration.py`.
- Default-layout word preservation: `tests/ocr/test_default_layout_word_preservation.py`
  (fast, mocked) and `tests/integration/test_pipeline_integration.py` (slow, real models).
- Installer contracts: `tests/installers/test_install_ps1_cuda.py`,
  `tests/installers/test_install_ps1.py`, and `tests/installers/test_install_sh.py`.
- Dependency metadata: `tests/tooling/test_dependency_metadata.py`.
- History: commits `24c889f`, `8f4b7e8`, `6823f1e`, `47e8653`, `cf36030`,
  and `d887fc0`; multiset word preservation in `c325c13`.
- Re-verified 2026-11-07 against `7af73fc`.

The 2026-11-13 pass checked these coverage boundaries against
`pyproject.toml` and the `coverage`, `coverage-slow`, `ci`, and `ci-slow`
recipes in `justfile`. The baseline `just test` run at `10cbac7` passed
522 tests, skipped 16 slow tests, and reached 100% configured coverage.
That run did not execute real-model slow tests or verify Windows PowerShell 5.1.
