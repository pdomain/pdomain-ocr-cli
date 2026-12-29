---
kind: plan
status: active
owner: CT
created: 2026-05-19
last_verified: 2026-12-29
disposition: Standing roadmap for CLI-owned work.
---

<!-- markdownlint-configure-file { "MD024": { "siblings_only": true } } -->

# pdomain-ocr-cli Roadmap

## Agent Index

- **Kind:** plan
- **Status:** active
- **Read when:** deciding what to work on next in `pdomain-ocr-cli`.
- **Search terms:** roadmap, backlog, now next later, open priorities, shared installer, text normalization, batch rotation
- **Last verified:** 2026-12-29

This is the only backlog for work this repository owns.

Shipped behavior is in the architecture docs.

One line here is one open item.

`former GH #NNN` tags are provenance. They record where an item came from.
They are not live tracker links.

The GitHub Issues tracker stays empty. See
[`docs/decisions/2026-07-19-github-issues-cutover.md`](decisions/2026-07-19-github-issues-cutover.md).

## What this repository owns

`pdomain-ocr` owns flags, defaults, help, batching, artifact writes, the
release installers, and the local release that creates the GitHub Release.

OCR, layout, the rotation angle, and checkpoint loading stay in
`pdomain-book-tools`.

Curly-quote and em-dash helpers already live in `pdomain-book-contracts`.

The pip index stays in `pdomain-index-pip`.

## Goal

Keep one list of open work this repository owns.

Shipped behavior stays in the architecture docs.

A library change stays in that library's roadmap.

The line here covers only the flag, the help text, the default, and the
caller-side glue.

## Architecture

The command wraps `pdomain-book-tools` for OCR and layout.

The batch path calls `pdomain_ops.gpu.doctr_batch.run_doctr_batch`.

[CLI orchestration](architecture/cli-orchestration.md) documents the
repository boundary, image limits, and release flow. See
[installation and updates](architecture/installation-and-updates.md) for
the bootstrap scripts, model cache, and updater.

## Tech Stack

Python 3.11 through 3.13.

Hatchling `1.33.0` and hatch-vcs `0.5.0` build the package.

Runtime dependencies are `pdomain-book-tools>=0.31.3,<0.32`,
`pdomain-book-contracts>=0.3.1,<1`, `pdomain-ops>=0.12.8,<1`,
`huggingface_hub`, and `pillow`.

Development uses `uv`, pytest, Ruff, and basedpyright.

## Global Constraints

Never silently drop OCR words.

Output options may change a word's role or suppress a placeholder block.

Caption text survives placeholder suppression. The experimental flag
`--experimental-drop-figure-words` allows dropping words inside figure regions.

Run `AI=1 just ci` before committing.

Where a feature is a thin pass-through, the library work is tracked in
`pdomain-book-tools/docs/plans/roadmap.md`.

## Remaining work

- **Bug.** Build the release files before pushing the tag. Today a failed
  build leaves a public tag with no files.
  [Issue](issues/2026-12-29-release-tags-before-it-builds.md).
- **Built, not run.** The macOS verifier workflow has its CLI and setup app
  jobs (`6af580b`). GitHub shows no run of it as of 2026-12-29. Run it, then
  capture the OCR Simple GUI window.
  [Implementation plan](plans/2026-11-24-macos-verifier.md).
- **Planned.** Verify missing macOS installer and uninstaller routes
  independently of the product smoke tests.
  [macOS route plan](plans/2026-11-24-macos-install-routes.md).
- **Partly done.** Run product smoke tests and dedicated install and removal
  checks for both tools on local Windows and Linux. Many Windows routes ran on
  a local guest on 2026-11-24 and 2026-11-25, with v0.10.0. The shared scripts
  named in the plans do not exist yet. v0.11.0 was tested on Linux only.
  [Windows plan](plans/2026-11-24-windows-verifier.md) ·
  [Linux plan](plans/2026-11-24-linux-verifier.md).
- **Built, not shipped.** The Windows CLI setup executable builds and passed
  native install and removal runs with v0.10.0. No release includes it. Finish
  the remaining checks, then decide on signing and release.
  [Windows CLI setup plan](plans/2026-11-24-windows-cli-setup.md).
- **Next:** benchmark `--batch-pages` on representative scans. Compare
  throughput, peak memory, and OCR output as the number of pages per
  batch changes. Use the results to decide whether to benchmark upstream
  detector and recognizer batch sizes separately. Those defaults are
  `det_bs=2` and `reco_bs=128`.
- **Blocked:** `--normalize-output` for long-s and ligatures needs a
  shared glyph map and API. The proposed transform applies to plain text,
  can expand glyphs, and passes unmapped characters through. The package
  and mode name remain open. The spec records D-025 and the earlier
  labeler probe.
  [Issue](issues/2026-07-19-normalize-output-flag-deferred.md),
  [spec](specs/2026-07-21-normalize-output-design.md),
  [plan](plans/2026-07-21-normalize-output.md).

Low findings from the 2026-11-07 spec reviews that were not in the follow-up
list are not scheduled.

Current behavior from those reviews is in the architecture docs.

The retired specs remain in git history.

## Consider building elsewhere

One shared installer is worth a separate repository.

`install.sh` and `install.ps1` are copied in this repo,
`pdomain-ocr-labeler-spa`, `pdomain-ocr-trainer-spa`,
`pdomain-prep-for-pgdp`, and `pdomain-ocr-simple-gui`.

The [installer trust policy](architecture/installation-and-updates.md)
can drift across those copies. It covers first-index resolution, the wheel
digest, TLS 1.2, and preserving the caller's `TMPDIR`.

A small script repository should own that policy.

Each app would pass its package name and release asset.

`pdomain-ops` is a poor home for shell installers, because it is a Python
library imported by the SPA backends.

Do not start a repository for any of these:

- Long-s and ligature normalization. Put it in `pdomain-book-contracts`,
  next to the quote and dash helpers, once the contract above is settled.
- Image admission for every caller. This CLI caps bytes and pixels because
  it sees the file before decode.

  `pdomain-book-tools` already has open work for strict image validation.
  Extend that. Do not add a third library.
- Training, synthetic pages, labeling, the trainer UI, or the simple GUI.
  Those are `pdomain-ocr-training`, `pdomain-ocr-synth`,
  `pdomain-ocr-labeler-spa`, `pdomain-ocr-trainer-spa`, and
  `pdomain-ocr-simple-gui`.
- Model weights. They live in the Hugging Face repo
  `pdomain/pdomain-ocr-models`.
- The pip index. `pdomain-index-pip` publishes it.
- A second update service. `pdomain-ops` already checks updates for the
  suite.

  Leave this CLI's startup notice here unless another command needs the
  same notice. That notice is a GitHub-tag check for the installed
  command.

## Shipped

v0.11.0 was released on 2026-12-29 and is on the pip index. It carries the
renamed options, grouped `--help`, and `pdomain-ocr uninstall`. Many old option
names were removed with no aliases.

Current behavior, with evidence, lives in these docs:

- The CLI takes page paths directly. Layout weights can come from an existing
  local directory or a Hugging Face repository. The usage guide lists the
  current option names and short forms. [CLI usage](usage/cli-usage.md).
- Curly-quote and em-dash cleanup. The CLI calls
  `pdomain_book_contracts.text.text_normalize` and does not keep a second
  copy. See
  [CLI orchestration](architecture/cli-orchestration.md#repository-boundary).
- Batch OCR rotation. `pdomain-book-tools` 0.31.0 returns one clockwise
  degree per page. `pdomain-ops` 0.12.2 writes it to
  `page.ocr_rotation_degrees`. This CLI reads that field after
  `run_doctr_batch` and does not call `from_images_ocr_via_doctr` again.
  See [layout-aware OCR](architecture/layout-aware-ocr.md#page-rotation).
- Rotation-aligned layout and crops, and the word-preservation tests:
  [layout-aware OCR](architecture/layout-aware-ocr.md),
  [test suite](architecture/test-suite.md).
- The tests are grouped by subsystem. The fast gate runs from the lockfile,
  and each installer case runs once in CI. [Test suite](architecture/test-suite.md).
- Installer index and digest checks, image limits, output rollback, the
  pinned default model, update-check diagnostics, dependency bounds, and
  the local release flow:
  [CLI orchestration](architecture/cli-orchestration.md).
- Retirement records: [decisions](context/decisions.md).

## Owner decisions still open

- The `--normalize-output` mode name. The usage page and the review use
  `ascii`. The spec and plan use `typographic`. The review favors `ascii`.
- Whether the glyph map belongs in `pdomain-book-contracts`, as this
  roadmap recommends, or in `pdomain-book-tools`, as D-025 and the spec say.
- Whether to build the shared installer repository above.
- Whether to sign the Windows and macOS setup apps and add them to releases.
- Whether
  [`docs/decisions/type-suppressions.md`](decisions/type-suppressions.md)
  stays a decision record beside the lint inventory in
  [`docs/conventions/lint-deviations.md`](conventions/lint-deviations.md).
