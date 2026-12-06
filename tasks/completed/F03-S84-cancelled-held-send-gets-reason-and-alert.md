---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-06
priority: should-have
---

# F03-S84: A held send cancelled before its verdict is Certified with a reason and an alert

**Feature:** F03 - Parking Lot
**Captured from:** factory job 099-f03-s75-isolate-held (#265, PR pending), round-1/review-security.md Notes (second note)
**Priority:** Should-Have

## Summary

A held send runs `screener.screen_held` through `anyio.to_thread.run_sync(..., abandon_on_cancel=True)` in `server.py`. If the send is cancelled (for example the client disconnects) while it waits for a screening slot or during the model call, the letter stays `certified` with no reason, no `postmaster_certified` audit row and no alert. It fails closed and shows in the Certified tray, but the owner is never told it arrived, and the tray shows no reason. The held-screening limiter (F03-S75) makes the wait for a slot longer, so this happens more often. Give such a letter the same treatment as any other failed screening.

## Acceptance Criteria

- [x] A held send cancelled while waiting for a slot or during screening ends with its screening row `certified`, reason `screening failed` (or another fixed reason), exactly one `postmaster_certified` audit row (`cause=unscreened rules=`) and one certified `postmaster_alert` row.
- [x] The alert is handed in after the commit, as for other Certified letters.
- [x] A letter Troy released or rejected meanwhile, or one a finished screening already settled, gets nothing more.
- [x] The letter is still never delivered unscreened.

## Tasks

- [x] Handle cancellation in the held-send path (a shielded cleanup that sets the reason, audit row and alert, only while the row is still `certified` with no reason).
- [x] Add a test that cancels a held send mid-wait and mid-screening against a gated stub model.

## Technical Notes

`screener.screen_held` already sets `screening failed` for ordinary exceptions only while the row is `certified` with no reason; cancellation is not caught there. Keep the one-row, one-alert rule in AGENTS.md (Postmaster).

## Blockers

None.

---

*Created: 2026-12-06*
