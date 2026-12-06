---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-05
priority: should-have
---

# F03-S67: Hand the flag alert in only after the verdict commits

**Feature:** F03 - Parking Lot
**Captured from:** factory job 083-f06-s03-alerts-through (#212, PR #239), round-2/review-security.md Notes 1 and round-1/review-security.md Notes 4

## Summary

In `Screener.screen_next` the flag alert is handed to the alerter inside the verdict's `with conn:`, before the commit. If the commit fails, the verdict rolls back and `settle_failed` marks the letter `unscreened` / `screening failed`, yet the owner's phone already got a flag alert for it. Handing the alert in after the commit removes the mismatch.

## Acceptance Criteria

- [x] When the verdict's commit fails, the alert command is not run and no alert is counted.
- [x] A committed flagged verdict still runs the alert command once with headers only, and still writes one `postmaster_alert` row in the same transaction as the verdict.
- [x] Existing alert and screener tests pass.

## Tasks

- [x] Split `raise_alert` so the audit row is written in the transaction and the hand-in to the alerter happens after the commit.
- [x] Add a test with a failing commit.

## Technical Notes

Keep the `screener.py` edit small; F03-S65 (#237) also touches the worker's verdict write, so build after it or rebase onto it.

## Blockers

None.

---

*Created: 2026-12-05*
