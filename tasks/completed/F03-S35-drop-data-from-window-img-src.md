---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S35: Drop data: from the window's img-src CSP

**Feature:** F03 — Parking Lot
**Captured from:** factory job 029-f04-s02-the-window (#65), round-2/review-code.md Notes and round-2/review-security.md Notes
**Priority:** Should-Have

## Summary

The window server's Content-Security-Policy in `src/postoffice/window.py` allows `img-src 'self' data:`. The page (F04-S02) loads no images and its static test forbids `data:` URIs and CSS `url(`, so the allowance is wider than needed. Tightening it to `img-src 'self'` narrows what an injected mail string could reach.

## Acceptance Criteria

- [x] The window's CSP header has `img-src 'self'` with no `data:`, the CSP equality assertion in `tests/test_window.py` is updated to match, and the window page still renders with no CSP violations.

## Tasks

- [x] Edit the CSP string in `src/postoffice/window.py`; update the expected string in `tests/test_window.py`; check `AGENTS.md` and `docs/design.md` for a quoted copy of the policy.

## Technical Notes

Server change in F04-S01 code, deliberately out of scope for the page story. Verify in a browser that nothing the page draws needs `data:`.

## Blockers

None.

---

*Created: 2026-12-04*
