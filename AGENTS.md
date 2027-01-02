---
Status: active
Owner: CT
Created: 2026-05-14
Last verified: 2027-01-01
Kind: process
---

# pdomain-ocr-cli

Python 3.11–3.13 CLI (`pdomain-ocr` → `pdomain_ocr_cli.ocr_to_txt:main`) that turns scanned
book pages into clean `.txt` files on top of `pdomain-book-tools` and `pdomain-ops`.
`CLAUDE.md` is a symlink to this file.

## Where truth lives

- **Current state, decisions & roadmap:** `docs/context/current-state.md`, `docs/context/decisions.md`, [`docs/roadmap.md`](docs/roadmap.md).
- **Architecture, usage & dev setup:** [`docs/architecture/layout-aware-ocr.md`](docs/architecture/layout-aware-ocr.md), [`docs/usage/cli-usage.md`](docs/usage/cli-usage.md), [`docs/conventions/cli-design.md`](docs/conventions/cli-design.md), [`DEVELOPMENT.md`](DEVELOPMENT.md), [`docs/README.md`](docs/README.md).
- **Issues:** repo issues in [`docs/issues/README.md`](docs/issues/README.md); cross-repo `pdomain-*` issues in `../pdomain-book-tools/docs/issues/` (GitHub Issues kept empty).
- **Conventions & docs rules:** [CONVENTIONS.md](CONVENTIONS.md), [AGENT-PRACTICE-DOCS.md](AGENT-PRACTICE-DOCS.md), [CODEX.md](CODEX.md).
- **Live host/repo facts:** run `knowledge-remember index --project pdomain-ocr-cli` (or `knowledge_index` MCP); do not hardcode versions, host paths, or milestone counts here.

## Repo-specific invariants

- Never silently drop OCR words by default; `--experimental-drop-figure-words` opts in to dropping words inside figure regions.
- `--no-illustration-placeholders` suppresses only the placeholder block; caption words must survive in the output.
- Shared OCR, layout, and image primitives belong in `../pdomain-book-tools/`; shared batch OCR and device selection belong in `../pdomain-ops/`.
- `pyproject.toml` caps `pdomain-book-tools` to the current 0.x minor in both `dependencies` and the `gpu` extra; `just update-pdomain-deps` bumps within that cap, and adopting a new minor requires raising both caps manually and running `uv lock`.
- `hatch-vcs` derives the version from git tags; never hardcode a version in `pyproject.toml`.
- Side-by-side sibling editing uses `just local-setup` + `just local-dev` (`just local-test` / `just local-run`).

## Verification gate

- Full gate: `AI=1 just ci` (`just check` runs the same gate; `just ci-slow` is the release preflight; run `just --list` for other recipes).
- `AI=1` logs full output to `.ci-ai.log`; never run `python -m pytest` (always `uv run pytest -n auto` or `just test`).
- Optional build scratch uses `BUILD_SCRATCH_ROOT` in ignored `.env.just`.
