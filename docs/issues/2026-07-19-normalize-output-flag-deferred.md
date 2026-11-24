---
Status: active
Owner: CT
Created: 2026-07-19
Last verified: 2026-11-13
Kind: issue
Level: I1
---

# Deferred: --normalize-output flag after upstream glyph map

## Agent Index

- **Kind:** issue
- **Status:** active
- **Level:** I1
- **Last verified:** 2026-11-13
- **Resolution:** Open
- **Severity:** Low — feature not implemented; blocked on upstream
- **Affected version:** pdomain-ocr-cli master @ 3a818aa (docs baseline)
- **Read when:** checking the blocked normalization feature and its upstream dependency
- **Search terms:** deferred feature (no former GH number), 2026-07-19-normalize-output-flag-deferred, feature
- **Relates to:** [usage future proposal](../usage/cli-usage.md)

## Summary

**Update 2026-11-13:** Still deferred. No long-s or ligature function exists
in `pdomain-book-tools` 0.31.0. Quote and dash cleanup already lives in
`pdomain-book-contracts`. The roadmap is the backlog, and it recommends
that library as the home for a glyph map. The mode name is still open.

Add `--normalize-output` after the chosen shared package ships the glyph
map and API. The flag defaults to `none`. Its opt-in spelling remains
an owner decision. The CLI owns the flag, help, default, and applying the
transform before writing plain text.

Provenance: deferred feature (no former GH number). The roadmap marks it
blocked until the shared API is ready.

## Impact

- No user-facing normalize mode until upstream is ready.

## Environment / versions

```text
repo: pdomain/pdomain-ocr-cli
branch: master (docs reports added on docs/open-issue-reports)
GitHub Issues at cutover: enabled, 0 open, 0 closed
```

## Evidence

### 1. Documented as not implemented

The [usage guide](../usage/cli-usage.md#future-proposal-output-normalization-not-implemented)
and [roadmap](../roadmap.md#remaining-work) describe the proposal. The
parser in `pdomain_ocr_cli/_cli_args.py` has no such flag.

### 2. Intent-map active bet

Normalization is deferred until shared upstream logic exists.

## Root-cause hypotheses

1. **Most likely) Correctly blocked on upstream library work** — no CLI-only implementation yet.

## Defects to fix

1. None until upstream ships; then add thin CLI pass-through.

## Next steps

1. Resolve the package and opt-in mode name listed on the roadmap.
2. Verify the shared API against the locked dependency. Follow the
   [implementation plan](../plans/2026-07-21-normalize-output.md) once the
   upstream tests and locked import pass.

## What is NOT broken (to scope the fix)

- Existing `--straight-quotes` / em-dash helpers remain separate small tools.

## Resolution

_Open._ Once resolved, record the fixing commit and route retirement
through `doc-retirer`. Remove the open-index link and record the outcome in
`docs/context/decisions.md`.
