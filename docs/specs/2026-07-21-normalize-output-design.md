---
Status: active
Owner: CT
Created: 2026-07-21
Last verified: 2026-11-13
Kind: spec
---

# Add output normalization only after the shared API stabilizes

The CLI will expose a default-off normalization mode after the chosen shared
package ships a stable API.

## Agent Index

- **Kind:** spec
- **Status:** active
- **Read when:** upstream text normalization becomes available
- **Search terms:** normalize output, glyph map, upstream gate
- **Relates to:** [deferred issue](../issues/2026-07-19-normalize-output-flag-deferred.md)

**Implementation plan:** [normalize-output plan](../plans/2026-07-21-normalize-output.md)

## Status on 2026-11-13

Still blocked. `pdomain-book-tools` 0.31.0 has no `text_normalize.py` and no
`normalize_text`. Curly-quote and em-dash helpers already live in
`pdomain_book_contracts.text.text_normalize`. This CLI calls those helpers
and does not keep a second copy. The [roadmap](../roadmap.md) recommends
putting a glyph map in `pdomain-book-contracts` as well. The adopted design
below still names `pdomain-book-tools`, which is what D-025 asked for on
2026-05-06. That module was never created. The labeler removed its probe on 2026-09-18 and
does not offer the feature. The mode name is still an owner decision.

## Adopted design

The upstream library owns the glyph map and an idempotent transform.
`--normalize-output {none,typographic}` remains the design's proposed syntax
and `none` its default. The owner still needs to choose the package and the
name of the opt-in mode.

Normalize plain text after assembly and after the existing opt-in quote and
dash transforms. Keep the original OCR text in the JSON sidecar. The shared
transform may expand a glyph, such as `ﬁ` to `fi`, and passes unmapped glyphs
through. The plan checks the public API from the locked environment before
the CLI uses it.

## Acceptance criteria

- The upstream API is versioned, deterministic, and idempotent.
- Omitted flag and `none` preserve current output exactly.
- `typographic` delegates to the upstream function.
- Composition with existing quote and dash flags is tested.

## Adversarial Review

Reviewed on 2026-11-07 by one independent, read-only reviewer (Claude Sonnet)
against master `3297650`. The reviewer checked the design and its acceptance
criteria against the code and tests.

**Verdict:** Waiting on upstream is reasonable, but the design cannot be built as written.

- High: the mode name differs across documents: `typographic` in this spec and the plan, `ascii` in the issue and usage doc. The stated purpose, mapping long-s and ligatures to ASCII, fits `ascii`. Owner decision.
- High: the transform's contract is undefined: whether it may map one character to several, delete characters, or pass unmapped glyphs through. The never-drop-words rule needs that contract and a token-preservation test. Follow-up.
- Medium: the plan tests reversed transform order, but this spec fixes the order. JSON output would not be normalized, which no document says. Follow-up.
- Medium: nothing tracks the upstream `normalize_text` work, and the documents disagree on its module path. `pdomain-book-tools` has a glyph-annotation vocabulary it could build on. The plan's gate checks the sibling checkout instead of the pinned release. Follow-up.
