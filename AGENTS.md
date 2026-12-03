---
Status: active
Owner: CT
Created: 2026-05-14
Last verified: 2026-12-02
Kind: process
---

# Repository guidance for pdomain-ocr-cli

This CLI tool turns scanned book pages into clean `.txt` files. It wraps
`pdomain-book-tools` OCR/layout primitives with auto-rotation, layout-aware
reading-order reconstruction, and a user-facing `pdomain-ocr` command.

## Commands

| recipe | does |
|---|---|
| `AI=1 just setup` | dev venv + pre-commit hooks (`pdomain-book-tools` from `pdomain-index-pip`) |
| `just local-setup` | clone any missing sibling pd-* repos into the workspace |
| `just local-dev` | switch to local-dev mode with editable `pdomain-book-tools` and `pdomain-ops` |
| `just local-check` | print local-dev mode + per-sibling resolution |
| `just local-upgrade-deps` | upgrade deps then restore editable siblings (local-mode only) |
| `just local-install` / `just local-uninstall` | install the CLI as a uv tool with editable `pdomain-book-tools`, or uninstall it |
| `just -- local-run page.png --save-json` | run this checkout's CLI with the shared local-dev environment |
| `just local-test` | run fast test suite against editable local-dev siblings (local-mode only) |
| `just local-test-slow` | run full test suite incl. slow integration tests against editable local-dev siblings (local-mode only) |
| `just update-pdomain-deps` | bump `>=` pins of pd-* sibling deps to `pdomain-index-pip` latest; leaves diff for review |
| `AI=1 just test` | fast suite (`uv run pytest -n auto`; skips `@pytest.mark.slow`); forwards pytest options and paths, such as `just test -k 'one or two'` |
| `AI=1 just test-slow` | full suite incl. real-model integration tests |
| `AI=1 just test-integration` / `AI=1 just test-layout-integration` | real-model OCR suite / its default-layout cases |
| `AI=1 just lint` / `AI=1 just format` | ruff |
| `AI=1 just build` | sdist + wheel into `dist/` |
| `AI=1 just ci` | setup → pre-commit → lint-check → typecheck → coverage (includes installer tests) → build → wheel-smoke → docs → agent-practice-sprawl strict; `just check` runs the same gate |
| `just docs` / `just agent-practice-sprawl [--format json]` | Agent Practice Docs strict check / Sprawl check against its baseline (observe mode) |
| `just clean-scratch` | remove finished test runs under `BUILD_SCRATCH_ROOT`; `just clean` calls it |
| `just mac-test [runner]` / `just win-test [runner]` | start the manual macOS or Windows install test on GitHub Actions and follow it; `-watch` and `-logs` variants follow or show a run |
| `just upgrade-pdomain-book-tools` | deprecated alias for `just update-pdomain-deps` |
| `just release-{patch,minor,major}` | run the `just ci-slow` preflight, create and push the tag, then build and create the GitHub Release locally |
| `just refresh-version` | re-derive `pdomain-ocr --version` after tag changes (hatch-vcs) |

`AI=1` captures full output to `.ci-ai.log` and prints one `PASS:` line.
On failure, it prints a `FAIL:` line and filtered failure sections. Omit
`AI=1` to see the full output directly.

Legacy recipes `dev-local`, `install-local`, `uninstall-local`,
`check-local-editable`, `upgrade-deps-local`, and `run-local` are deprecated aliases.

Full recipe list: `just --list`. Full dev setup: [`DEVELOPMENT.md`](DEVELOPMENT.md).

## Rules

- Always run `AI=1 just ci` before committing. It is the full gate; `just check` runs the same gate.
- Use just recipes first; fall back to `uv run …` only when no recipe exists.
- Never `python -m pytest`. Always `uv run pytest -n auto` or `just test`. Bare `python`/`python3`/`.venv/bin/python` miss the venv.
- Never silently drop OCR words. Reorganization and output options preserve
  the recognized words by default. `--experimental-drop-figure-words` opts
  in to dropping words inside figure regions.
- `--no-illustration-placeholders` suppresses the placeholder block, not caption text. Caption words must survive in the output.
- `pdomain-book-tools` is upstream for OCR/layout/image primitives. Coordinate with that agent before adding logic that belongs in the library.
- `pdomain-book-tools` is `>=0.31.3,<0.32` in `pyproject.toml`, in both `dependencies` and the `gpu` extra. The cap stops a new 0.x minor, which may break the API. `just update-pdomain-deps` raises the floor within the cap and refuses a release past it. To accept a new minor, check it, raise both caps by hand, then run `uv lock`.
- `hatch-vcs` derives the version from git tags, so `pyproject.toml` carries no hardcoded version.

## Sibling repos

- `../pdomain-book-tools/` — upstream dependency. Side-by-side editing: `just local-setup` + `just local-dev`.
- `../pdomain-ops/` provides shared operations, including batch OCR and device selection.

## Docs

- [`DEVELOPMENT.md`](DEVELOPMENT.md) — dev setup, just recipes, release steps.
- [`docs/roadmap.md`](docs/roadmap.md) — open priorities, now/next/later.
- [`docs/architecture/layout-aware-ocr.md`](docs/architecture/layout-aware-ocr.md) — layout-aware OCR behavior.
- [`docs/usage/cli-usage.md`](docs/usage/cli-usage.md) — end-user usage reference.
- [CLI design conventions](docs/conventions/cli-design.md) cover flags, subcommands, and help.

## Issues

Work is tracked as Markdown files in `docs/issues/`. The open list is
[`docs/issues/README.md`](docs/issues/README.md). Items that cut across several
`pdomain-*` repos are filed in
`/mnt/work/projects/pdomain/pdomain-book-tools/docs/issues/`. GitHub Issues is
still enabled on `pdomain/pdomain-ocr-cli`, but the remote tracker is kept
empty. `ConcaveTrillion/ocr-container-meta` was the tracker for the old
`/workspaces/ocr-container` workspace. Its last push was 2026-06-06, and it is
no longer used.

## docs/ folder

See the [documentation index](docs/README.md) for the active guides and their
locations.

**Superpowers redirect.** This repo has no `docs/superpowers/` subdirectory.
So when a superpowers skill (e.g. `brainstorming`, `writing-plans`) tells you
to save to `docs/superpowers/specs/<file>.md` or
`docs/superpowers/plans/<file>.md`, save instead to `docs/specs/<file>.md` or
`docs/plans/<file>.md`.

<!-- workspace-process:start -->

## Before coding

These steps are workspace defaults for any coding task. **User-level settings
override them** — a user's own `~/.claude/CLAUDE.md`, `settings.json`, or a
direct instruction in the conversation takes precedence and may waive or
change any step below.

### Working principles

- **Use skills.** Invoke the relevant superpowers skill before starting —
  process skills first (`brainstorming`, `systematic-debugging`,
  `writing-plans`, `test-driven-development`), then implementation skills.
  If a skill applies, using it is not optional.
- **Write clearly.** Route new reader-facing documents through
  `writing-docs:write-readably` and existing prose through
  `writing-docs:edit-for-readability`.
- **Delegate by default.** Dispatch subagents for non-trivial work: per-repo
  agents for repo changes, `Explore` for code searches. This keeps large tool
  output out of the parent context.
- **Parallelize.** Run independent tasks as concurrent subagents — multiple
  agent calls in a single message. Set `model: sonnet` on implementers and
  reviewers.

### Steps

1. **Check the working tree.** `git status --short`. Surface or resolve stray
   uncommitted work before starting — don't build on it.
2. **Read repo guidance.** This repo's `CLAUDE.md` and `CONVENTIONS.md` for
   repo-specific rules.
3. **Consult `docs/` for authoritative context** (whichever folders exist):
   `plans/` (the work plan), `specs/` (design specs — follow any `Spec:`
   pointer from the issue), `research/` (prior investigations), `decisions/`
   (ADRs / constraints), `architecture/` (shipped design).
4. **Check the issue's status.** Open its file under `docs/issues/`, or under
   `pdomain-book-tools/docs/issues/` for cross-repo work, and confirm it is
   still open.
5. **Check for in-flight work.** Open PRs and existing branches touching the
   same area, to avoid colliding with work-in-progress.
6. **Consult agent memory.** `.claude/agent-memory/<repo>/feedback_*.md` for
   corrections not yet promoted to `CONVENTIONS.md`.
7. **Locate code with `Explore` first.** Use an `Explore` subagent to find
   relevant files before broad `Read`/grep.
8. **Isolate in a worktree.** Never work directly in the interactive checkout
   at `/mnt/work/projects/pdomain/pdomain-ocr-cli/`; put worktrees under
   `/mnt/work/projects/pdomain/.worktrees/`. Use the `using-git-worktrees` skill
   to set up an isolated worktree. When delegating to a full-power
   implementation agent, pass `isolation: "worktree"` on the `Agent` call
   (skip for `-docs` agents and the `driver` agent). When an agent returns a
   worktree path + branch, use the `finishing-a-development-branch` skill to
   decide how to integrate.
9. **TDD.** Write the failing test first where the plan calls for it.
10. **Verify before committing.** Focused verification plus `just ci`.
11. **Commit locally; do not push** without explicit say-so.

<!-- workspace-process:end -->

<!-- >>> repo-setup:repo-facts sha256:91c1cdf287c6638460999d883d793db79ab35d9e22352c961458d224dbe960a1 -->
## Repository facts

This Python 3.11-3.13 CLI turns scanned book pages into clean text. The
`pdomain-ocr` entry point calls `pdomain_ocr_cli.ocr_to_txt:main`. Application
code lives in `pdomain_ocr_cli/`; tests and fixtures live in `tests/`; project
and user documentation lives in `docs/`. The CLI builds on the pinned
`pdomain-book-tools` dependency for OCR, layout, and image primitives.

- Docs are governed by Agent Practice Docs (`agent-practice-docs.toml`, base `master`).
- Growth limits are in `agent-practice-sprawl.toml`, with the baseline in
  `.agent-practice-sprawl/`, in observe mode.
- Optional build scratch: `BUILD_SCRATCH_ROOT` in the ignored `.env.just`, used by
  `scripts/with-build-scratch` and `scripts/clean-build-scratch`.
<!-- <<< repo-setup:repo-facts -->

<!-- >>> repo-setup:commands-and-gates sha256:dbc3cc6d8244e588879fefa67d31d3fc00e33cf2524f6f482279daf7476c7abe -->
## Commands and gates

Use the repository's `uv` environment for Python tools:

- `uv run pytest` runs tests.
- `uv run ruff check` runs lint checks.
- `uv run ruff format` formats Python.
- `uv run basedpyright` runs static type checks.
- `just test` runs the repository test recipe.
- `just lint` runs the repository lint recipe.
<!-- <<< repo-setup:commands-and-gates -->

<!-- >>> repo-setup:writing-and-review sha256:611871197ede37b1dba3159b2b1c005c88bbe7c69debc375d9381cc9d99ce399 -->
## Writing and review

Route new durable reader-facing documents through the
`writing-docs:write-readably` skill. Route prose edits through
`writing-docs:edit-for-readability`. Follow the consuming plugin's policy when
using `adversarial-review:adversarial-review`. For Python changes, follow the
`writing-python:writing-python` skill and its mandatory gate.
<!-- <<< repo-setup:writing-and-review -->
