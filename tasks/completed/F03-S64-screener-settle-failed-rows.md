---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-05
priority: should-have
---

# F03-S64: Settle a letter whose screening raises

**Feature:** F03 - Parking Lot
**Captured from:** factory job 081-f06-s02-screen-internal (#211, PR #234), round-2/review-security.md Notes

## Summary

The postmaster worker in `src/postoffice/screener.py` rolls back a screening that raises and only adds the id to an in-memory skip set. The row stays `queued` until the server restarts, and the window shows a queued letter the same as a clear one, so a letter the postmaster could not screen looks safe. A letter that cannot be screened should end `unscreened` with a fixed reason, as a model failure already does.

## Acceptance Criteria

- [ ] When `postmaster.screen` raises for a queued letter, the worker records its screenings row as `unscreened` with a fixed reason (no exception text) and one `postmaster_screen` audit row, in its own transaction.
- [ ] The letter is not picked up again on the next pass or after a restart, and the next queued letter is still screened.
- [ ] No `postmaster_alert` row is written for it.

## Tasks

- [ ] Replace the skip set with a settled `unscreened` row on an exception.
- [ ] Test with a stubbed `screen` that raises, covering the next pass and a restart.
- [ ] Update the `screener.py` docstring and `AGENTS.md` if they mention the skip.

## Technical Notes

If the settle write itself fails, keep the skip set as the fallback. Do not add retry or backoff.

## Blockers

None.

---

*Created: 2026-12-05*
