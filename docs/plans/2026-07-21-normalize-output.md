---
Status: active
Owner: CT
Created: 2026-07-21
Last verified: 2026-11-13
Kind: plan
---

# Normalize Output Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

## Goal

Add a default-off output-normalization mode backed only by the stable shared API.

## Architecture

The plan first verifies the upstream contract. Argparse selects the mode.
The pipeline delegates normalization to the shared package before writing
plain text. The steps use `typographic`, the spec's proposed spelling.

## Tech Stack

Python, argparse, pytest, pdomain-book-tools

## Global Constraints

Never silently drop OCR words. Keep glyph mapping in the shared package
selected by the owner. Run `AI=1 just ci` locally before committing.
The manual GitHub installer workflows test published releases.

**Spec:** [normalize output design](../specs/2026-07-21-normalize-output-design.md)

---

## Status

Blocked on a shared glyph-normalization API and two owner choices.
`pdomain-book-tools` 0.31.0 lacked the API on 2026-11-13, and the current
lock uses 0.31.3 without it. Quote and dash cleanup already lives in
`pdomain-book-contracts`, the roadmap's proposed glyph-map home. The
[roadmap](../roadmap.md#owner-decisions-still-open) records the package
and mode-name decisions. Task 2 starts after those choices and the upstream
gate below.

## Task 1: Verify the upstream gate

**Files:**

- Inspect the API and tests in the chosen upstream package.
- Inspect `pyproject.toml` and `uv.lock` for the version that ships that API.

- [ ] **Step 1: Confirm the shared symbol exists**

Import the agreed public symbol under the CLI's locked `uv` environment.
Confirm the lock selects a version with that symbol. A sibling checkout
provides source and test evidence, while the locked import verifies what
this CLI can use.

- [ ] **Step 2: Confirm upstream contract tests pass**

Run the upstream package's tests named for the shared symbol. Confirm they
cover idempotence and the agreed glyph-mapping rules. Keep Task 2 blocked
until the test evidence and locked import both pass.

## Task 2: Add the mode with TDD

**Files:**

- Modify: `pdomain_ocr_cli/_cli_args.py`
- Modify: `pdomain_ocr_cli/_ocr/_pipeline.py`
- Modify the page-processing call site in `pdomain_ocr_cli/_ocr/_page_processing.py`.
- Modify: `tests/cli/test_parse_args.py`
- Modify: `tests/ocr/test_text_normalize.py`
- Modify: `docs/usage/cli-usage.md`

- [ ] **Step 1: Add failing parser tests**

```python
def test_normalize_output_defaults_to_none(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["pdomain-ocr", "page.png"])
    assert parse_args().normalize_output == "none"


def test_normalize_output_accepts_typographic(monkeypatch):
    monkeypatch.setattr(
        sys, "argv", ["pdomain-ocr", "--normalize-output", "typographic", "page.png"]
    )
    assert parse_args().normalize_output == "typographic"
```

- [ ] **Step 2: Confirm parser tests fail**

Run: `uv run pytest -n auto -k 'normalize_output'`
Expected: FAIL because the argument is absent.

- [ ] **Step 3: Add delegation tests**

Monkeypatch the imported upstream `normalize_text` to return `NORMALIZED`. Assert `apply_text_normalizations(..., normalize_output="typographic")` returns it and mode `none` preserves the input.

- [ ] **Step 4: Implement minimal delegation**

Add the agreed argparse choices, defaulting to `none`. Pass the selected mode
to `apply_text_normalizations`. Call the upstream function only for the
accepted opt-in value, after the existing transforms.

- [ ] **Step 5: Test composition and idempotence**

Test a string with curly quotes, an em dash, and a mapped glyph in the
pipeline's documented order. Verify repeated application gives the same
result. Check that unmapped glyphs pass through and the JSON sidecar retains
the original OCR text.

- [ ] **Step 6: Document and verify**

Document both values and the default in `docs/usage/cli-usage.md`.

Run: `uv run pytest -n auto -k 'normalize or parse_args' && AI=1 just ci`
Expected: pytest passes and the CI command prints `PASS: ci`.

- [ ] **Step 7: Commit**

```bash
git add pdomain_ocr_cli/_cli_args.py pdomain_ocr_cli/_ocr/_pipeline.py pdomain_ocr_cli/_ocr/_page_processing.py tests/cli/test_parse_args.py tests/ocr/test_text_normalize.py docs/usage/cli-usage.md
git commit -m "feat: add shared output normalization mode"
```
