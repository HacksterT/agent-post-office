---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S39: Retry the window page's session load after a failure

**Feature:** F03 — Parking Lot
**Captured from:** factory job 044-f03-s34-retry-the (#106), spec.md Out of scope and intake.md
**Priority:** Should-Have

## Summary

`loadSession` in `src/postoffice/window/window.js` calls `GET /api/session` once at boot. If that request fails (server not yet up, brief network error), the page shows the stopped banner and never asks again. Since F03-S34 the mail columns recover on their own, but `canSend` and `csrf` stay unset, so "Write a letter" and "Reply" stay disabled until the owner reloads the browser.

## Acceptance Criteria

- [x] With the server unreachable at page load and then started, the page enables "Write a letter" and "Reply" (when the troy box can send) within about 60 seconds without a manual reload. A 401 still shows the session-ended message and does not retry.

## Tasks

- [x] Retry `GET /api/session` on a timer after a non-401 failure, stopping on success or 401, without overlapping attempts; add a static test in `tests/test_window_static.py`.

## Technical Notes

Keep the text-only DOM and GET-only rules enforced by the static tests, and the one `POST`. Do not change the banner texts.

## Blockers

None.

---

*Created: 2026-12-04*
