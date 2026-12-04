---
type: parking-lot-item
feature: F03
status: draft
created: 2026-12-04
priority: nice-to-have
---

# F03-S06: Rate limit or coalesce auth_fail audit rows

**Feature:** F03 — Parking Lot
**Captured from:** factory job 005-f01-s03-mcp-server (#4, PR #25), round-1/review-security.md Notes 2 and decision.md "For the human"
**Priority:** Nice-to-Have

## Summary

Every request with an unknown, revoked or inactive-box token writes an `auth_fail` row into the append-only audit table. An unauthenticated caller can therefore grow the table without limit. This is acceptable while the server is loopback only, but it needs a bound before Phase 2 exposes `/mcp` through the Cloudflare tunnel.

## Acceptance Criteria

- [ ] Repeated failures with the same token hash prefix inside a time window produce one `auth_fail` row plus a count (or a bounded number of rows), not one per request.
- [ ] Every failing request still gets 401, and the first failure for a new hash prefix is always recorded.
- [ ] A test sends many bad-token requests and asserts the audit row count stays bounded.
- [ ] Rows still hold only the 8-character hash prefix, never the token or full hash.

## Tasks

- [ ] Choose the coalescing scheme (in-memory window or a count in `detail`) without changing the schema.
- [ ] Implement it in `AuthMiddleware.authenticate`.
- [ ] Add the tests.

## Technical Notes

`src/postoffice/server.py`. The audit table is append-only, so coalescing must be done before insert, not by updating rows.

## Blockers

Needs PR #25 (F01-S03) merged. Needed before Phase 2 tunnel exposure.

---

*Created: 2026-12-04*
