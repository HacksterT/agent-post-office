---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S34: Retry the window page's first load after a failure

**Feature:** F03 — Parking Lot
**Captured from:** factory job 029-f04-s02-the-window (#65), round-2/review-code.md Notes and round-2/review-security.md Notes
**Priority:** Should-Have

## Summary

If the first `GET /api/boxes` or `GET /api/mail` fails (server not yet up, brief network error), `paintFirst` in `src/postoffice/window/window.js` shows the stopped-server banner but never starts the 5 s and 60 s timers, so the page stays empty until the owner reloads the browser. The page should recover on its own once the server answers.

## Acceptance Criteria

- [x] With the server unreachable at page load and then started, the page clears the banner and shows the columns and mail within about 60 seconds without a manual reload. A 401 still shows the session-ended message and does not retry.

## Tasks

- [x] Retry the first load on a timer after a non-401 failure, stopping on success or 401; add a test in `tests/test_window_static.py` or equivalent covering the retry path.

## Technical Notes

Keep the text-only DOM and GET-only rules enforced by the static tests. Do not start the interval timers twice.

## Blockers

None.

---

*Created: 2026-12-04*
