---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S40: Don't show the stopped banner over a built window page

**Feature:** F03 — Parking Lot
**Captured from:** factory job 044-f03-s34-retry-the (#106), round-1/review-code.md Notes and round-1/review-ui.md Notes
**Priority:** Should-Have

## Summary

In `paintFirst` and `retryFirst` in `src/postoffice/window/window.js`, `started` is set before `buildColumns` and `reconcile` run. If either throws, the trailing `.catch(retryFirst)` calls `showStopped()`, so the page reads "The window server stopped answering." over columns it has built, and the 5 s and 60 s polls (started after `reconcile`) never run, so the page goes stale. The page then looks stopped while showing data, and the banner is wrong.

## Acceptance Criteria

- [x] When `buildColumns` or `reconcile` throws on the first load, the page does not show the "server stopped answering" text, and the failure is not reported as a server outage.
- [x] The first load still never builds columns twice or starts the intervals twice.

## Tasks

- [x] Decide the behavior for a throw after `started` is set (a distinct banner or still starting the polls), skip `showStopped()` when `started` is true, and add a static test in `tests/test_window_static.py`.

## Technical Notes

Behavior predates F03-S34 and was accepted in its spec. Keep the text-only DOM and GET-only rules enforced by the static tests.

## Blockers

None.

---

*Created: 2026-12-04*
