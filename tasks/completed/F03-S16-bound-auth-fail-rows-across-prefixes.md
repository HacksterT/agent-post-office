---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S16: Bound auth_fail rows across distinct token prefixes

**Feature:** F03 — Parking Lot
**Captured from:** factory job 014-f03-s06-rate-limit (#28, PR #51), intake.md Scope "Left out", spec.md Out of scope, round-1/review-security.md Notes
**Priority:** Should-Have

## Summary

F03-S06 coalesces `auth_fail` audit rows per 8-character token hash prefix, so repeated failures with one token write one row per 300 s. A caller that sends a different token on every request still writes one `auth_fail` row per request, so the append-only `audit_log` can still grow without limit from an unauthenticated caller. This is acceptable while the server is loopback only, but it needs a bound before Phase 2 exposes `/mcp` through the Cloudflare tunnel. The S06 story required every new prefix's first failure to be recorded, so this needs a scheme that keeps that signal without one row per request, for example a global per-window row budget with the overflow folded into one `auth_fail` row carrying `suppressed=<n>`.

## Acceptance Criteria

- [x] Many failing requests, each with a different unknown token, inside one time window leave a bounded number of `auth_fail` rows (a test sends at least 10 times the bound and asserts the row count stays at or under it).
- [x] Failures over the bound are counted, and the count reaches the audit table in a later row (for example `suppressed=<n>`) without updating or deleting any row.
- [x] Every failing request still gets 401, and valid tokens are unaffected.
- [x] Rows never hold the raw token or the full hash.
- [x] The existing per-prefix coalescing tests still pass, and the window can be tested without real sleeping.

## Tasks

- [x] Choose the global bound and window without a schema change, and state the choice in the PR.
- [x] Implement it in `AuthMiddleware.record_auth_fail` in `src/postoffice/server.py`, keeping in-memory state bounded.
- [x] Add fake-clock tests.
- [x] Update the coalescing note in AGENTS.md "Dev server".

## Technical Notes

The tracker is in memory, so a restart resets it. Rate limiting or blocking the requests themselves (429s, per-IP limits) is a separate decision and not part of this story. F03-S09 covers the same problem for `send_rejected` rows and should mirror the chosen scheme.

## Blockers

None.

---

*Created: 2026-12-04*
