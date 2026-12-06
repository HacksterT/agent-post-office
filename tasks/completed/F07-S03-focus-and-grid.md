---
type: story
feature: F07
status: completed
created: 2026-12-06
priority: should-have
---

# F07-S03: Visible focus on wood and a grid that uses wide screens

**Feature:** F07 - Window as a teller counter
**Priority:** Should Have

## Context

The post office window (`postoffice window`, `src/postoffice/window.py` and
`src/postoffice/window/` with `index.html`, `window.css`, `window.js`) is Troy's view of every
box. Design Boy reviewed it on 2026-12-06 (review v1, forwarded by grok) and Troy decided: handled
mail is held 8 hours, and the look is A, the vintage brass counter, with condensed sans type for
window signs only. The window must only evoke a post office: no USPS eagle, wordmark or other
trademarked marks. Read AGENTS.md's Window section first; every rule there (read-only mail views,
CSRF and Origin guard, text set with `textContent`, no `alert()`) still holds.

## Summary

The focus ring is `--brass-ink` (#1a1208) on wood (#3b2618), close to invisible, and the columns
are a fixed 16rem in a sideways-scrolling row that wastes wide screens.

## Scope

- Focus ring: `--paper` or `--brass` on dark (wood) surfaces, ink on paper surfaces, with at least
  3:1 contrast against the surface in every case.
- Layout: `display: grid; grid-template-columns: repeat(auto-fill, minmax(16rem, 1fr))` above
  40rem wide; the current horizontal scroll at 40rem and below.
- Column order: windows with the most unacked letters first, ties by box id.

## Acceptance Criteria

- [ ] Every focusable element on wood shows a ring of at least 3:1 contrast against `#3b2618`, and on paper against the paper color.
- [ ] Above 40rem the columns fill the width in a grid; at 40rem and below they scroll sideways as now.
- [ ] Columns are ordered by unacked count descending, then box id.

## Test Plan

Automated: extend the existing window tests (`tests/test_window.py`, `tests/test_window_static.py`)
for every criterion that is testable from the API or the static files, plus `bash factory/checks.sh`.
The UI reviewers check the rest in a browser against a throwaway store.

## Blockers

None.
