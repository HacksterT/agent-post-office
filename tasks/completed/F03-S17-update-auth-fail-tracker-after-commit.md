---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: nice-to-have
---

# F03-S17: Update the auth_fail tracker only after the audit row commits

**Feature:** F03 — Parking Lot
**Captured from:** factory job 014-f03-s06-rate-limit (#28, PR #51), round-1/review-security.md Notes (commit-failure drift)
**Priority:** Nice-to-Have

## Summary

`AuthMiddleware.record_auth_fail` in `src/postoffice/server.py` writes the audit row and then sets `self.auth_fails[prefix] = (now, 0)`, but `authenticate` only commits when its `with conn:` block exits. If the commit fails (for example `database is locked`), the tracker believes a row was written when it was not, and later failures for that prefix inside the window are suppressed, so the first failure is never recorded. The request still gets 401. A pending suppressed count is also deleted before the write, so a failed commit loses it.

## Acceptance Criteria

- [ ] When the commit of an `auth_fail` row fails, the tracker is left as it was before that request, so the next failure for the prefix is written as a row.
- [ ] A test makes the commit fail once (for example a stubbed connection or a patched `audit.record` path), then asserts the next failure for the same prefix writes a row, and that the failing request still gets a 401 or a 5xx consistent with current behavior.
- [ ] Existing coalescing tests still pass unchanged.

## Tasks

- [ ] Move the tracker update to after the successful commit, or roll it back on exception.
- [ ] Add the failing-commit test.

## Technical Notes

Fails safe for the request today, so priority is low. Keep the change inside `record_auth_fail` and `authenticate`.

## Blockers

None.

---

*Created: 2026-12-04*
