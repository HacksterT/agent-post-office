---
type: story
feature: F07
status: completed
created: 2026-12-06
priority: must-have
---

# F07-S01: Handled mail collapses into a drawer and leaves after 8 hours

**Feature:** F07 - Window as a teller counter
**Priority:** Must Have

## Context

The post office window (`postoffice window`, `src/postoffice/window.py` and
`src/postoffice/window/` with `index.html`, `window.css`, `window.js`) is Troy's view of every
box. Design Boy reviewed it on 2026-12-06 (review v1, forwarded by grok) and Troy decided: handled
mail is held 8 hours, and the look is A, the vintage brass counter, with condensed sans type for
window signs only. The window must only evoke a post office: no USPS eagle, wordmark or other
trademarked marks. Read AGENTS.md's Window section first; every rule there (read-only mail views,
CSRF and Origin guard, text set with `textContent`, no `alert()`) still holds.

## Summary

A handled (acked) letter keeps its full envelope and stays mixed in with live mail until it falls
outside the newest 20 acked per box (`ACKED_PER_BOX`). Make handled mail time-based instead:
unacked letters stay full size at the top of the column, oldest first; an acked letter becomes a
one-line receipt stub in a collapsed "Handled" drawer at the bottom of its column; a stub drops off
once it was acked more than 8 hours ago.

## Scope

- `window.py`: replace the acked rank filter with a time filter, `d.acked_at IS NULL OR
  d.acked_at >= <now minus HANDLED_HOLD_HOURS>`, with `HANDLED_HOLD_HOURS = 8`, plus a safety cap
  of 100 acked rows per box (newest kept). `ACKED_PER_BOX` goes away.
- `window.js`: unacked rows sorted by `message_id` ascending first; acked rows after them, by
  `acked_at` descending, rendered as stubs (sender, summary clipped to one line, a "HANDLED
  <time>" postmark of at least 0.8rem) inside a `.handled-drawer` that is collapsed by default and
  labeled "<n> handled · show" / "hide". A stub still opens the letter modal. When a letter becomes
  acked on refresh, its envelope collapses into a stub over 200 ms, with no animation under
  `prefers-reduced-motion`. The 60-second full refresh already drops rows the server stops sending.
- AGENTS.md Window section updated.

## Out of scope

Any change to how mail is acked, the MCP server, or the other stories' visual changes.

## Acceptance Criteria

- [ ] `/api/mail` returns every unacked delivery and acked ones only when acked within the last 8 hours, at most 100 acked per box; a test with acked rows at 7 h 59 m and 8 h 1 m old shows the first and not the second.
- [ ] The drawer is collapsed on load, its label shows the acked count, and toggling it shows the stubs; it is a real `button` with `aria-expanded`.
- [ ] Unacked envelopes are ordered oldest first; stubs newest-acked first.
- [ ] A stub opens the same letter modal as an envelope.
- [ ] Under reduced motion no collapse animation runs.
- [ ] Existing window tests pass, updated only where they pinned `ACKED_PER_BOX`.

## Test Plan

Automated: extend the existing window tests (`tests/test_window.py`, `tests/test_window_static.py`)
for every criterion that is testable from the API or the static files, plus `bash factory/checks.sh`.
The UI reviewers check the rest in a browser against a throwaway store.

## Blockers

None.
