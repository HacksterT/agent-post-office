---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: nice-to-have
---

# F03-S09: Bound send_rejected audit rows per caller

**Feature:** F03 — Parking Lot
**Captured from:** factory job 008-f01-s04-send-and (#5, PR #33), round-1/review-security.md Note 3
**Priority:** Nice-to-Have

## Summary

Every secret-pattern hit commits a `send_rejected` audit row in its own transaction, with no limit. A misbehaving authenticated agent can grow the append-only `audit_log` without bound. This is acceptable while all callers are the owner's agents on loopback, but needs a bound before the tunnel exposes `/mcp` in Phase 2.

## Acceptance Criteria

- [x] Many rejected sends with the same pattern from one box inside a time window produce a bounded number of `send_rejected` rows (for example one row plus a count in `detail`).
- [x] The first rejection for a box and pattern is always recorded, and every rejected send still returns the same error.
- [x] A test sends many secret-bearing messages and asserts the row count stays bounded.
- [x] Rows never hold the matched text or the message content.

## Tasks

- [x] Choose the coalescing scheme without a schema change.
- [x] Implement it in `record_rejection` in `src/postoffice/server.py`.
- [x] Add the tests.

## Technical Notes

The audit table is append-only, so coalesce before insert. Mirror whatever scheme F03-S06 (#28) uses for `auth_fail` rows so the two stay consistent.

## Blockers

Needs PR #33 (F01-S04) merged.

---

*Created: 2026-12-04*
