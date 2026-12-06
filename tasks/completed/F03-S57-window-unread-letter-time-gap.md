---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-05
priority: should-have
---

# F03-S57: Show a word, not a gap, for unread and unacked times in the letter modal

**Feature:** F03 — Parking Lot
**Captured from:** factory job 071-f05-s06-an-admin (#184, PR #202), round-2/review-ui.md and round-3/review-ui.md Notes
**Priority:** Should-Have

## Summary

In the window's letter modal, the To line for each delivery is built by `toLines` in `src/postoffice/window/window.js` from `absoluteTime(delivery.read_at)` and `absoluteTime(delivery.acked_at)`. `absoluteTime(null)` returns an empty string, so every unread or unacked delivery reads like `box claude_code, repo none, read , acked `. The gap looks like a rendering fault. Show a short word such as `not read` and `not acked` when the time is null.

## Acceptance Criteria

- [ ] A delivery with `read_at` null shows a word (for example `read never` or `not read`) instead of an empty value, and likewise for `acked_at`.
- [ ] A delivery with both times set still shows the formatted times as before.
- [ ] `absoluteTime` still returns an empty string for null where other fields (Sent, Task state) rely on it.

## Tasks

- [ ] Change `toLines` to label null read and acked times.
- [ ] Update the window static tests that assert the To line text.

## Technical Notes

Text only, set with `textContent`. Use existing CSS variables; no inline script or style.

## Blockers

None.

---

*Created: 2026-12-05*
