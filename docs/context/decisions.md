---
Status: active
Owner: CT
Created: 2026-07-13
Last verified: 2026-11-14
Kind: context
---

# Decisions

## Agent Index

- **Kind:** context
- **Status:** active
- **Read when:** checking durable repository decisions or documentation tombstones.
- **Search terms:** decisions, rationale, retirement, tombstone, docgraph.

### 2026-11-14 — Manual macOS and Windows install tests run on GitHub Actions

The owner asked for macOS and Windows checks of the CPU path. GitHub's
standard runners cost nothing for a public repository.
`.github/workflows/macos-install.yml` and `windows-install.yml` have only a
`workflow_dispatch` trigger, so the 2026-09-13 rule that nothing runs on GitHub
automatically still holds. `just mac-test [runner]` and `just win-test [runner]`
start a run on master and follow it, both through `scripts/install-test.sh`.
The macOS runners `macos-26` and `macos-15` are Apple Silicon; the Windows
runners `windows-2025` and `windows-2022` are x64.

Each job installs the latest release the way a user does: `install.sh` on
macOS, and `install.ps1` piped into `Invoke-Expression` in Windows PowerShell
5.1. It checks that `opencv-python` is the only OpenCV distribution, then OCRs
`tests/fixtures/known_good_page.png`, the GUI's 20-word drawn test page. These
runs prove the install works; they are not OCR quality tests. So the job fails
only if the word overlap with `known_good_page.gt.txt` is below 0.6, the GUI
acceptance script's threshold. `known_good_page.release-output.txt` is the
Linux release output; a run that differs from it gets a warning and a diff,
not a failure. The CLI and GUI workflows now OCR the same page.

The runners are virtual machines with no GPU. On macOS 26, PyTorch reported no
MPS, so the run covered the CPU path. The Windows job runs as an administrator
on an image that already has the Visual C++ runtime, so the UAC prompt and the
runtime install still need a real Windows machine.

### 2026-11-13 — Batch OCR rotation degrees are kept

`pdomain-book-tools` 0.31.0 returns `(Document, list[int])` from
`Document.from_images_ocr_via_doctr`. Each integer is one clockwise degree.
It is 0 when that page stayed upright, and 0 for every page when
`auto_rotate` is false. `pdomain-ops` 0.12.2 writes each degree to
`page.ocr_rotation_degrees`. This CLI reads that field after
`run_doctr_batch` and does not call `from_images_ocr_via_doctr` again.
Version 0.12.1 accepted the tuple and discarded the degrees, so this
repository requires `pdomain-ops>=0.12.2`. `pdomain-book-tools` 0.31.0 still has no text-normalize
module. This closes the batch-angle remaining work named in the 2026-11-12
and 2026-11-10 entries below.

### 2026-11-12 Retired: shipped design specs and plans

The owner asked to move shipped design into the architecture docs and to
keep one backlog. These files were deleted. Git history keeps the review
text. Low findings that were not scheduled stay unscheduled. The
normalize-output spec, plan, and issue stay, because that flag is not built.

- Old path: `docs/specs/2026-07-21-rotation-propagation-design.md`
  Outcome: implemented. Superseded by: `docs/architecture/layout-aware-ocr.md`
  (Page rotation). Remaining work: the batch angle, on the roadmap, blocked
  on `pdomain-book-tools`.
- Old path: `docs/specs/2026-07-21-default-layout-word-preservation-design.md`
  Outcome: implemented. Superseded by: `docs/architecture/test-suite.md`
  (Word preservation). Remaining work: none scheduled.
- Old path: `docs/specs/2026-07-21-installer-trust-design.md`
  Outcome: implemented. Superseded by: `docs/architecture/cli-orchestration.md`
  (Trust and network boundaries). Remaining work: a shared installer is a
  roadmap proposal, not a gap in this command.
- Old path: `docs/specs/2026-07-21-image-resource-limits-design.md`
  Outcome: implemented. Superseded by: `docs/architecture/cli-orchestration.md`
  (Execution invariants). Remaining work: none scheduled. Page timeouts stay
  out of scope.
- Old path: `docs/specs/2026-07-21-update-check-diagnostics-design.md`
  Outcome: implemented. Superseded by: `docs/architecture/cli-orchestration.md`
  (Trust and network boundaries). Remaining work: none scheduled.
- Old path: `docs/specs/2026-07-21-output-transaction-design.md`
  Outcome: implemented. Superseded by: `docs/architecture/cli-orchestration.md`
  (Execution invariants). Remaining work: none scheduled.
- Old path: `docs/specs/2026-07-21-model-provenance-design.md` and
  `docs/plans/2026-07-21-model-provenance.md`
  Outcome: implemented. Superseded by: `docs/architecture/cli-orchestration.md`
  (Trust and network boundaries). The 2026-11-07 tombstone below still says
  the remaining work is to pin the commit behind `v0.7`. That closed in
  `ddf6f3f`: the default revision is
  `8b7f9b31d55015d16febaa99ae1d42960904028c`.
- Old path: `docs/specs/2026-07-21-dependency-provenance-design.md` and
  `docs/plans/2026-07-21-dependency-provenance.md`
  Outcome: implemented. Superseded by: `docs/architecture/cli-orchestration.md`
  (Dependency bounds). The parser test landed in `dd6bc95`. The wider
  `pillow`, `pdomain-book-contracts`, and `pdomain-ops` caps are recorded
  there. No decision says why they are wider than one next-major step.
- Removal commit: `637570a`
- Rationale kept: the architecture docs and this entry.

### 2026-11-10 — Spec review follow-ups implemented on a branch

- **Context:** The 2026-11-07 spec reviews listed nine follow-ups in the intent
  map. Each was checked against the code before work started, and all were
  still open, so none needed retiring.
- **Decision:** Implement seven in full and one in part on
  `fix/spec-review-followups`. Leave the normalize-output contract deferred, as
  the owner asked. Pin the default model to commit
  `8b7f9b31d55015d16febaa99ae1d42960904028c`, which the Hugging Face refs API
  and the local cache both report as the target of `v0.7`.
- **Rationale:** A chunk limit of 400,000,000 decoded pixels matches what the
  default `--batch-pages 4` already allowed at the per-image limit. The sweep of
  files left by a killed run restores a backup only when the destination is
  missing, and it warns about every file it touches, so no older artifact goes
  silently.
- **Evidence:** Commits `ddf6f3f` to `211708f`; `make ci-slow` with 537 tests passed
  at 100% coverage on CPU.
- **Remaining work:** The explicit batch rotation angle needs
  `pdomain-book-tools` to report it. The branch is not merged or released.

### 2026-11-07 Retired: Pre-commit hook revisions use mutable version tags

- Old path: `docs/issues/2026-07-19-gh-45-pre-commit-immutable-pins.md`
- Outcome: resolved. The owner chose commit SHAs on 2026-11-07. Every external
  hook is frozen to the commit behind its existing tag, a local `pygrep` hook
  rejects any other `rev:`, the `pre-commit-update` hook is removed, and
  `make update-hooks` runs `pre-commit autoupdate --freeze`. The same change
  went to every pdomain repository.
- Why: a tag can be moved upstream, and pre-commit runs hook code on every
  commit. `pre-commit-update` v0.9.0 has no freeze option, so each bump
  reverted frozen SHAs to tags; `pdomain-ocr-labeler-spa` lost three of its six
  frozen pins that way in `a7965c95`.
- Superseded by: `docs/architecture/cli-orchestration.md` (Dependency bounds)
- Removal commit: `6071bc5`
- Rationale kept: the architecture section and this entry.
- Remaining work: none

### 2026-11-07 Retired: Default OCR model pin and safe-load guard

- Old path: `docs/issues/2026-07-19-gh-15-model-revision-pin-and-safe-load.md`
- Outcome: resolved. The `v0.7` default pin shipped in `7af73fc` (v0.9.1).
  The safe-load guard, `tests/test_upstream_safe_load.py`, landed on
  2026-11-07. It ports the AST scan from the unmerged `fix/issue-backlog`
  commit `e251b40` and adds the behavioral and no-override tests from the
  model provenance plan.
- Superseded by: `docs/architecture/cli-orchestration.md` (Trust and network
  boundaries)
- Removal commit: `8eb7fc2`
- Rationale kept: the plan's Status section and the architecture doc.
- Remaining work: pin the default to the commit SHA behind `v0.7`; see the
  intent map's spec review follow-ups.

### 2026-11-07 Retired: Weekly dep-refresh branches and pull requests accumulate instead of landing

- Old path: `docs/issues/2026-08-08-dep-refresh-cannot-auto-land.md`
- Outcome: resolved. Commit `7041179` removed `dep-refresh.yml` and `ci.yml`
  on 2026-09-13, and branch protection is off. On 2026-11-07 the owner
  approved closing the leftovers: pull requests #58 to #66 were closed and all
  13 `dep-refresh/*` branches on origin were deleted.
- Superseded by: `docs/architecture/cli-orchestration.md` (Release boundary)
- Removal commit: `298b332`
- Rationale kept: GitHub runs no workflows for this repository; the release
  boundary section says so.
- Remaining work: none

### 2026-11-07 — Remaining-work docs pass after v0.9.0 and v0.9.1

- **Context:** v0.9.0 (`c325c13`) and v0.9.1 (`7af73fc`) shipped most of the
  roadmap, but the roadmap, issue index, plans, and architecture still
  described that work as open.
- **Decision:** Promote shipped behavior into architecture with Evidence
  blocks. Retire six implemented plans and nine resolved issues. Mark six
  implemented specs `implemented` and keep them, because they lack the
  `## Adversarial Review` section that spec retirement requires. Replace the
  roadmap narrative with a one-line-per-item remaining-work list.
- **Rationale:** Open-work docs must not list finished work, and present-tense
  architecture must match the code.
- **Evidence:** Code and tests at `7af73fc`; commits `c325c13`, `23f263e`,
  `b9e1f02`, `7b0f4f7`, `7af73fc`, and `7041179`. The v0.9.1 preflight
  `make ci-slow` passed with 468 tests.
- **Remaining work:** See `docs/roadmap.md`.

### 2026-11-07 Retired: Rotation propagation implementation plan

- Old path: `docs/plans/2026-07-21-rotation-propagation.md`
- Outcome: implemented in `c325c13`
- Superseded by: `docs/architecture/layout-aware-ocr.md`
- Removal commit: `a0be36d`
- Rationale kept: The plan proposed a new upstream `PageResult.rotation_degrees` field. The shipped code instead keeps the angle from `from_image_ocr_via_doctr`'s `(document, rotation)` return. The architecture doc records the shipped design.
- Remaining work: none

### 2026-11-07 Retired: Default-layout word-preservation plan

- Old path: `docs/plans/2026-07-21-default-layout-word-preservation.md`
- Outcome: implemented in `c325c13`
- Superseded by: `docs/architecture/test-suite.md`
- Removal commit: `a0be36d`
- Rationale kept: Test scaffolding only; the architecture doc names the shipped test.
- Remaining work: none

### 2026-11-07 Retired: Installer trust implementation plan

- Old path: `docs/plans/2026-07-21-installer-trust.md`
- Outcome: implemented in `23f263e`
- Superseded by: `docs/architecture/cli-orchestration.md`
- Removal commit: `a0be36d`
- Rationale kept: First-index binding and digest rules are in Trust and network boundaries.
- Remaining work: none

### 2026-11-07 Retired: Image resource limits implementation plan

- Old path: `docs/plans/2026-07-21-image-resource-limits.md`
- Outcome: implemented in `7af73fc`
- Superseded by: `docs/architecture/cli-orchestration.md`
- Removal commit: `a0be36d`
- Rationale kept: Limits are in Execution invariants and `docs/usage/cli-usage.md`.
- Remaining work: none

### 2026-11-07 Retired: Update-check diagnostics implementation plan

- Old path: `docs/plans/2026-07-21-update-check-diagnostics.md`
- Outcome: implemented in `b9e1f02`
- Superseded by: `docs/architecture/cli-orchestration.md`
- Removal commit: `a0be36d`
- Rationale kept: Diagnostic format is in Trust and network boundaries.
- Remaining work: none

### 2026-11-07 Retired: Output transaction implementation plan

- Old path: `docs/plans/2026-07-21-output-transaction.md`
- Outcome: implemented in `7af73fc`
- Superseded by: `docs/architecture/cli-orchestration.md`
- Removal commit: `a0be36d`
- Rationale kept: Rollback rules are in Execution invariants.
- Remaining work: none

### 2026-11-07 Retired: Layout detection and illustration crops use the unrotated page image (former GH #18)

- Old path: `docs/issues/2026-07-19-gh-18-layout-crops-ignore-rotation.md`
- Outcome: resolved in `c325c13`; code and tests prove the fix
- Superseded by: `docs/architecture/layout-aware-ocr.md`
- Removal commit: `a0be36d`
- Rationale kept: shipped behavior and its Evidence block in `docs/architecture/layout-aware-ocr.md`
- Remaining work: none

### 2026-11-07 Retired: No multiset default-layout word-preservation test (former GH #41)

- Old path: `docs/issues/2026-07-19-gh-41-default-layout-word-preservation-test.md`
- Outcome: resolved in `c325c13`; code and tests prove the fix
- Superseded by: `docs/architecture/test-suite.md`
- Removal commit: `a0be36d`
- Rationale kept: shipped behavior and its Evidence block in `docs/architecture/test-suite.md`
- Remaining work: none

### 2026-11-07 Retired: Installers do not pin pdomain packages against dependency confusion (former GH #24)

- Old path: `docs/issues/2026-07-19-gh-24-installer-dependency-confusion.md`
- Outcome: resolved in `23f263e`; code and tests prove the fix
- Superseded by: `docs/architecture/cli-orchestration.md`
- Removal commit: `a0be36d`
- Rationale kept: shipped behavior and its Evidence block in `docs/architecture/cli-orchestration.md`
- Remaining work: none

### 2026-11-07 Retired: Installers do not verify downloaded release wheel integrity (former GH #30)

- Old path: `docs/issues/2026-07-19-gh-30-installer-artifact-verification.md`
- Outcome: resolved in `23f263e`; code and tests prove the fix
- Superseded by: `docs/architecture/cli-orchestration.md`
- Removal commit: `a0be36d`
- Rationale kept: shipped behavior and its Evidence block in `docs/architecture/cli-orchestration.md`
- Remaining work: none

### 2026-11-07 Retired: Runtime dependency ranges have no upper bounds (former GH #31)

- Old path: `docs/issues/2026-07-19-gh-31-runtime-dep-upper-bounds.md`
- Outcome: resolved in `7b0f4f7`; code and tests prove the fix
- Superseded by: `docs/architecture/cli-orchestration.md`
- Removal commit: `a0be36d`
- Rationale kept: shipped behavior and its Evidence block in `docs/architecture/cli-orchestration.md`
- Remaining work: none

### 2026-11-07 Retired: Build backend requirements are unpinned (former GH #50)

- Old path: `docs/issues/2026-07-19-gh-50-pin-build-backends.md`
- Outcome: resolved in `7b0f4f7`; code and tests prove the fix
- Superseded by: `docs/architecture/cli-orchestration.md`
- Removal commit: `a0be36d`
- Rationale kept: shipped behavior and its Evidence block in `docs/architecture/cli-orchestration.md`
- Remaining work: none

### 2026-11-07 Retired: No resource limits for untrusted image inputs (former GH #38)

- Old path: `docs/issues/2026-07-19-gh-38-untrusted-image-resource-limits.md`
- Outcome: resolved in `7af73fc`; code and tests prove the fix
- Superseded by: `docs/architecture/cli-orchestration.md`
- Removal commit: `a0be36d`
- Rationale kept: shipped behavior and its Evidence block in `docs/architecture/cli-orchestration.md`
- Remaining work: none

### 2026-11-07 Retired: Update-check failures are swallowed without diagnostics (former GH #35)

- Old path: `docs/issues/2026-07-19-gh-35-update-check-diagnostics.md`
- Outcome: resolved in `b9e1f02`; code and tests prove the fix
- Superseded by: `docs/architecture/cli-orchestration.md`
- Removal commit: `a0be36d`
- Rationale kept: shipped behavior and its Evidence block in `docs/architecture/cli-orchestration.md`
- Remaining work: none

### 2026-11-07 Retired: No rollback of sidecars if final .txt write fails (former GH #22)

- Old path: `docs/issues/2026-07-19-gh-22-sidecar-rollback-on-txt-failure.md`
- Outcome: resolved in `7af73fc`; code and tests prove the fix
- Superseded by: `docs/architecture/cli-orchestration.md`
- Removal commit: `a0be36d`
- Rationale kept: shipped behavior and its Evidence block in `docs/architecture/cli-orchestration.md`
- Remaining work: none

### 2026-07-19 — Roadmap completed-item reconcile

- **Context:** After GitHub issue deletion, `docs/roadmap.md` still listed many
  former issues as open though code, tests, and architecture already shipped
  them (or accepted a superseding design).
- **Decision:** Re-evidence every open checkbox against the tree; move
  implemented items to Shipped; correct architecture overclaims (rotation /
  layout, write-last vs full rollback, word-preservation coverage gap); fix
  usage image suffixes and DEVELOPMENT release branch; close former GH #36 as
  won't-fix per the PATH-probe ADR.
- **Rationale:** A standing roadmap must not re-open finished work. Present-tense
  architecture must match code, including known gaps.
- **Evidence:** Analyzer classification of former GH #15–#51 vs workflows,
  installers, `_artifacts.py`, `_policy.py`, tests, and arch docs; commits on
  this pass.
- **Remaining work:** True open set on the roadmap (Now/Next/Blocked) only.

### 2026-07-19 — GitHub Issues cutover closeout

- **Context:** The July 2026 cutover moved open work into the roadmap and
  deleted GitHub issues, but omitted runbook artifacts (digests, deletion
  journal, `docs/issues/` templates) and needed a clear empty-tracker policy.
- **Decision:** Install `docs/issues/`; keep the roadmap as standing backlog;
  permanently delete all remote issues; keep the Issues **feature enabled** with
  a **zero** issue count; recover closed bodies from git tombstone `9498407`.
- **Rationale:** Product planning belongs in governed docs. An empty enabled
  tracker avoids hiding the Issues UI while preventing a second backlog.
- **Evidence:**
  [`docs/decisions/2026-07-19-github-issues-cutover.md`](../decisions/2026-07-19-github-issues-cutover.md),
  commits `1c5046f` / `b2cfd49`, `9498407`, `165013d`, `a9169ca`.
- **Remaining work:** none for cutover; product items stay on the roadmap.

### 2026-07-13 — Adopt docgraph governance

- **Context:** The repository used a folder taxonomy without declared lifecycle metadata.
- **Decision:** Govern repository Markdown with docgraph, authored context, and explicit lifecycle statuses.
- **Rationale:** Retrieval must distinguish current truth from completed or superseded work.
- **Evidence:** `docgraph.toml`, `DOCGRAPH.md`, and the initial 24-node index.
- **Remaining work:** Complete promotion and retirement of the implemented live plans and spec.

### 2026-07-13 — Retired: Basedpyright Baseline Cleanup Implementation Plan

- **Old path:** `docs/archive/plans/2026-05-23-basedpyright-baseline-cleanup.md`
- **Outcome:** implemented
- **Superseded by:** `docs/conventions/lint-deviations.md` and current type-check configuration
- **Removal commit:** This docgraph migration commit.
- **Rationale kept:** Commit `064a87f`, `.basedpyright/baseline.json`, and the current lint-deviation records preserve the result.
- **Remaining work:** Reconcile the two suppression records.

### 2026-07-13 — Retired: `--no-illustration-placeholders` flag plan

- **Old path:** `docs/archive/plans/no-illustration-placeholders.md`
- **Outcome:** implemented
- **Superseded by:** `docs/usage/cli-usage.md`
- **Removal commit:** This docgraph migration commit.
- **Rationale kept:** CLI policy code, parsing and wiring tests, and the no-silent-drops rule preserve the behavior.
- **Remaining work:** none

### 2026-07-13 — Retired: dev-local-aware `upgrade-deps` plan

- **Old path:** `docs/archive/plans/upgrade-deps-local.md`
- **Outcome:** superseded
- **Superseded by:** `DEVELOPMENT.md`, `CLAUDE.md`, and `scripts/local-upgrade-deps.sh`
- **Removal commit:** This docgraph migration commit.
- **Rationale kept:** Commit `4c175a8` and the current local-dev workflow preserve the durable behavior.
- **Remaining work:** Remove the retired `docs/runbooks/dev-local-upgrade-flow.md` after preserving any unique provenance.

### 2026-07-13 — Retired the 2026-05-22 code and security review

- **Old path:** `docs/research/2026-05-22-pd-ocr-cli-code-security-review.md`
- **Outcome:** Many of its 37 findings drove current orchestration, artifact,
  model-warning, installer, workflow, and test architecture.
- **Superseded by:** `docs/architecture/cli-orchestration.md`,
  `docs/architecture/layout-aware-ocr.md`, `docs/architecture/test-suite.md`,
  current usage documentation, code, tests, and workflows.
- **Implementation direction:** Release verification moved to the pre-tag
  local gate. Model trust is warned rather than eliminated. Image resource
  limits and installer-side artifact verification remain deferred.
- **Evidence:** Commits `87f066a`, `bcf8807`, `a0c2054`, `0287e2c`, `4733780`,
  `1c3993c`, and `9e8b089`.
- **Remaining work:** Safe checkpoint loading, untrusted-image resource limits,
  and installer-side artifact verification remain in current intent.

### 2026-07-13 — Removed historical validation and local-upgrade runbook

- **Context:** Both files were retired but remained in live retrieval with
  point-in-time or superseded instructions.
- **Decision:** Delete the 2026-05-29 validation snapshot and the original
  dev-local upgrade runbook after preserving current behavior and provenance.
- **Rationale:** Current architecture, `DEVELOPMENT.md`, code, tests, and commit
  history are more accurate than the historical documents.
- **Evidence:** Validation commit `9e8b089`; local workflow commits `b84e0fe`
  and `4c175a8`; `docs/architecture/cli-orchestration.md`; current `Makefile`
  and `scripts/local-*.sh`.
- **Remaining work:** none

### 2026-07-13 — Retired: test-suite reorganization plan

- **Old path:** `docs/plans/2026-05-28-test-suite-reorganization.md`
- **Outcome:** implemented
- **Superseded by:** `docs/architecture/test-suite.md`
- **Removal commit:** This docgraph conformance migration commit.
- **Rationale kept:** Current suite structure, deviations, and evidence live in
  the replacement architecture.
- **Remaining work:** Further split the large happy-path and error-path tests
  without weakening their behavior oracles.

### 2026-07-13 — Retired: test-suite reorganization spec

- **Old path:** `docs/specs/2026-05-28-test-suite-reorganization-design.md`
- **Outcome:** implemented
- **Superseded by:** `docs/architecture/test-suite.md`
- **Removal commit:** This docgraph conformance migration commit.
- **Rationale kept:** The replacement records the post-implementation review,
  five implementation deviations, current behavior, and evidence.
- **Remaining work:** Further split the large happy-path and error-path tests.

### 2026-07-13 — Retired: CLI review-remediation plan

- **Old path:** `docs/plans/2026-05-29-pdomain-ocr-cli-review-remediation.md`
- **Outcome:** implemented
- **Superseded by:** `docs/architecture/cli-orchestration.md`
- **Removal commit:** This docgraph conformance migration commit.
- **Rationale kept:** Current seam ownership, invariants, release direction,
  and evidence live in the replacement architecture.
- **Remaining work:** none

### 2026-07-13 — Accepted bounded PATH and URL probes

- **Context:** The retired security review flagged PATH-resolved
  `nvidia-smi` and generic `urlopen` use.
- **Decision:** Keep both probes with narrow boundaries and inline lint
  rationale.
- **Rationale:** NVIDIA tools are intentionally discovered through `PATH`. The
  update check uses a hardcoded HTTPS endpoint and accepts no user-controlled
  scheme.
- **Evidence:** `pdomain_ocr_cli/_startup_notices.py`,
  `pdomain_ocr_cli/_update_check.py`, and
  `docs/conventions/lint-deviations.md`.
- **Remaining work:** none

### 2026-07-15 — Remove repository-local archives and writing rules

- **Context:** The archive tree contained only nine empty `.gitkeep` files. The
  local writing-style document's general readability guidance duplicated the
  installed writing-docs plugin. Its repository-specific rules belonged
  in `CONVENTIONS.md` instead.
- **Decision:** Remove `docs/archive/` and
  `docs/process/writing-style.md`. Route writing through
  `writing-docs:write-readably` and `writing-docs:edit-for-readability`.
- **Rationale:** Current architecture, decisions, authored context, and Git
  history preserve durable truth. One plugin-owned standard avoids competing
  copies.
- **Evidence:** Commits `e1a5f44`, `72c8ee2`, and `915189d`; `AGENTS.md`;
  `CONVENTIONS.md`.
- **Remaining work:** none

### 2026-07-19 — Retired: repository-local writing-style process doc

- **Old path:** `docs/process/writing-style.md`
- **Outcome:** deleted (superseded by writing-docs plugin + `CONVENTIONS.md`)
- **Superseded by:** `writing-docs:write-readably` /
  `writing-docs:edit-for-readability`; repository-specific link and command
  rules in `CONVENTIONS.md`
- **Removal commit:** `ac05397`
- **Rationale kept:** Decision “2026-07-15 — Remove repository-local archives
  and writing rules” already authorized removal; the file had been re-scaffolded
  as `status: active` and was still indexed. Intent-map already listed it as
  retired and removed.
- **Remaining work:** none

### 2026-07-15 — Retired predictor batch-size tuning stub

- **Old path:** `docs/specs/2026-05-30-predictor-batch-size-tuning.md`
- **Outcome:** retired as a standalone spec after its upstream API dependency
  shipped; tuning remains deferred intent.
- **Current behavior:** `docs/architecture/cli-orchestration.md` and
  `pdomain-book-tools` commit `5585d27`
- **Removal commit:** This docgraph migration commit.
- **Rationale kept:** The stub came from the discarded `feat/batch-pages` WIP.
  Its full diff remains at
  `docs/research/2026-05-30-batch-pages-wip.patch`, although page batching
  shipped through a different design. Upstream now owns predictor-internal defaults.
  The intent map preserves throughput overlap, default sizing, VRAM limits,
  API ownership, and CLI exposure as separate unresolved questions.
- **Remaining work:** Benchmark and choose ownership only if the roadmap
  prioritizes explicit tuning.

### 2026-11-13 — Architecture pass and completed handoff retirement

- **Context:** Fresh source-based analyses checked all 22 indexed docs and the
  unindexed spec-review handoff against implementation, tests, and commits.
- **Decision:** Retire the completed handoff; keep the unimplemented
  normalize-output spec, plan, and issue. Prior owner choices remain open.
- **Rationale:** The handoff's implementation commits are ancestors of
  `10cbac7`; current architecture and context preserve its durable behavior
  and verification limits. Crop skips and coverage exclusions are now explicit.
- **Evidence:** [Retirement receipt](../decisions/2026-11-13-spec-followups-handoff-retirement.md),
  [CLI orchestration](../architecture/cli-orchestration.md),
  [test-suite architecture](../architecture/test-suite.md), and commits
  `211708f`, `637570a`, `4b50f8d`, `9a9abd7`, and `10cbac7`.
- **Remaining work:** The four owner choices, real Windows PowerShell 5.1
  verification, and coordinated release publication remain open.

### 2026-11-13 — Windows installer failures and runtime floor

- **Context:** The owner's first Windows install of v0.9.3 lost the PowerShell
  window to a `Restricted` policy, printed `Done` after `uv` failed with HTTP
  503, and could not load `c10.dll` without the Visual C++ runtime.
- **Decision:** `install.ps1` fails on any `uv` failure. It retries only uv's
  own "Request failed after N retries" failures, twice more. It runs the uv
  installer in a child PowerShell so that installer's `exit` cannot close the
  user's window. It installs the Microsoft runtime elevated, and only that
  step, when the runtime is older than the newest MSVC toolset among the
  installed binaries. It runs the download only if the signer's organization
  is exactly Microsoft Corporation and the chain ends at Microsoft Root
  Certificate Authority 2011.
- **Rationale:** uv already classifies network errors and retries them, so its
  marker is safer than matching HTTP codes. The runtime floor is read from the
  installed files because it moved with the wheels: torch 2.15.0 needs 14.42,
  and the same install on Windows needed 14.51. Any fixed number would go
  stale.
- **Evidence:** [Windows proof](../research/2026-11-13-windows-installer-proof.md),
  [CLI orchestration](../architecture/cli-orchestration.md#trust-and-network-boundaries),
  `tests/test_install_ps1.py` and `tests/test_install_ps1_vc_runtime.py`.
- **Remaining work:** Real UAC prompts and the missing and old runtime paths
  have since passed on Windows; only the restart-required codes remain
  unproven. `install.sh` got the same uv retry and failure handling
  afterwards. The four owner choices and the next release remain open.

### 2026-11-22 — OCR CLI update recovery plan and handoff retired

- **Old path:** `docs/plans/2026-11-21-cli-update-recovery.md`.
- **Outcome:** Implemented in `dca2912`. Staging uses a relocatable
  environment. The activation worker holds the live uv lock during
  verification and recovery. The launcher stays in its original location.
- **Current behavior:** [Installation and updates](../architecture/installation-and-updates.md).
- **Removal commit:** This documentation cleanup commit.
- **Rationale kept:** The [initial recovery handoff](../_archive/handoff/2026-11-22-001114-ocr-cli-update-recovery.md),
  [native Windows test handoff](../_archive/handoff/2026-11-22-012950-ocr-cli-update-recovery.md),
  and [activation handoff](../_archive/handoff/2026-11-22-015008-ocr-cli-update-recovery.md)
  preserve the sequence of experiments and earlier evidence.
- **Remaining work:** The [intent map](intent-map.md#deferred-work) records
  the cases that still need verification.

### 2026-11-23 CLI option standardization plan retired

- **Old path:** `docs/plans/2026-11-23-cli-option-standardization.md`.
- **Outcome:** Implemented. Page inputs start OCR directly. Flags set per-run
  choices, and maintenance actions use subcommands. OCR keeps `-h`, `-o`,
  and `-r` as its short options.
- **Current behavior:** [CLI usage](../usage/cli-usage.md) and
  [CLI orchestration](../architecture/cli-orchestration.md).
- **Evidence:** `tests/test_parse_args.py`, `tests/test_runtime.py`, and
  `tests/test_pipeline_integration.py`. The installed wheel passed help
  checks and an offline CPU run with a local PP-DocLayout snapshot.

### 2026-11-23 Agent Verify observe-mode handoff retired

Commit `e122480` enabled enforcement. The [current Agent Verify profile](../../agent-verify.toml)
uses `typecheck` for Python source changes and keeps `ci` as the outer gate.
The [archived handoff](../_archive/handoff/2026-11-19-141852-observe-mode-agent-verify.md)
records the earlier observe-mode setup.

### 2026-12-29 Commit hashes changed by a history rewrite

Older documents name commits from before the rewrite. The live docs now use the
new hashes. The archived handoffs keep the old ones.

| Old | New |
| --- | --- |
| `083f68e` | `84c263b` |
| `57c396d` | `8d6ea04` |
| `697b99a` | `47ab564` |
| `afd7eb6` | `dca2912` |
| `bb50564` | `bcecba2` |
| `e564447` | `1a4039c` |
