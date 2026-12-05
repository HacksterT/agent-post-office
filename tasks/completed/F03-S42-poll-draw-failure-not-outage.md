---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S42: Don't report a poll draw failure as a server outage

**Feature:** F03 — Parking Lot
**Captured from:** factory job 051-f03-s40-don-t (#129, PR pending), spec.md Out of scope and round-1/review-code.md Notes
**Priority:** Should-Have

## Summary

F03-S40 stopped the first load from showing "The window server stopped answering." when `buildColumns` or `reconcile` throws. The later polls have the same defect. In `src/postoffice/window/window.js`, `applyResponse` calls `reconcile` or `applySince` after the fetch succeeded, and a throw there reaches the `.catch` in `runSince` or `runFull`, which calls `showStopped()`. The page then claims the server stopped over data it has drawn, though the server answered. If the draw keeps throwing, the first poll after a failed first draw also shows the stopped banner, which hides the new "could not draw" banner.

## Acceptance Criteria

- [x] When `reconcile` or `applySince` throws during a 5 s or 60 s poll after a successful fetch, the page does not show the "server stopped answering" text.
- [x] A failed fetch, a non-OK response or a failed `.json()` parse during a poll still shows the stopped banner as before.
- [x] The polls keep running (no interval started twice, `busy` still cleared) after a draw failure.

## Tasks

- [x] Separate the draw step in `applyResponse` from the fetch and parse steps, so a draw throw shows the not-drawn banner instead of `showStopped()`.
- [x] Add static tests in `tests/test_window_static.py` for the new path and for the unchanged outage paths.

## Technical Notes

Reuse the `NOT_DRAWN` banner text and `showBanner` added by F03-S40. Keep banner text set through `textContent`. Do not add a JS test runner.

## Blockers

None.

---

*Created: 2026-12-04*
