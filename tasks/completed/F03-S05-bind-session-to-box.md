---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S05: Bind each MCP session to the box that opened it

**Feature:** F03 — Parking Lot
**Captured from:** factory job 005-f01-s03-mcp-server (#4, PR #25), round-1/review-security.md Notes 1 and decision.md "For the human"
**Priority:** Should-Have

## Summary

The MCP server from F01-S03 does not bind a session to the box whose token sent `initialize`. A holder of any valid token who learns another box's `mcp-session-id` is still served as their own box, so no identity leaks. But that holder could attach to the session's standalone GET SSE stream or DELETE the session. Session ids are uuid4 and never exposed, so this is not exploitable today. It must be fixed before F02-S03 adds push or an `/events` stream, which sends server-initiated traffic per session.

## Acceptance Criteria

- [x] A request that carries an existing `mcp-session-id` with a valid token for a different box than the one that initialized the session gets HTTP 403, for POST, GET and DELETE.
- [x] A request with the session's own box token still works, including after that token is replaced by a second valid token for the same box.
- [x] The 403 response carries no tool or session content, and `tests/test_server.py` covers each method.
- [x] The existing per-request identity test still passes, rewritten so the cross-box call is refused instead of served.

## Tasks

- [x] Record the initializing box per session id in `AuthMiddleware` (in memory, dropped when the session ends).
- [x] Refuse a mismatch with 403 before the request reaches the SDK transport.
- [x] Add the tests and update the one that expects cross-box service.

## Technical Notes

`src/postoffice/server.py` (`AuthMiddleware`) and `src/postoffice/context.py`. Keep identity read from the request scope, never from a session-wide value.

## Blockers

Needs PR #25 (F01-S03) merged. Should land before F02-S03.

---

*Created: 2026-12-04*
