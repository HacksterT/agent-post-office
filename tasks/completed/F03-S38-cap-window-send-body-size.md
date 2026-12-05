---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: nice-to-have
---

# F03-S38: Cap the request body size of the window's POST /api/send

**Feature:** F03 — Parking Lot
**Captured from:** factory job 033-f04-s03-write-and (#66, PR #111), round-2/review-code.md Notes and round-2/review-security.md Notes
**Priority:** Nice-to-Have

## Summary

`POST /api/send` in `src/postoffice/window.py` reads its whole JSON body without a size limit of its own. It is only reachable after the cookie, CSRF, Origin and content-type checks, so exposure is low, but the MCP server caps `/mcp` bodies at 7056044 bytes and the window should refuse an oversized body before parsing it, with a 413 and no MCP call.

## Acceptance Criteria

- [x] A `POST /api/send` body larger than a fixed cap (the summary is 200 characters and the body is plain text, so a few hundred KB is ample) gets 413 with a fixed message, nothing is read from the Keychain, and no MCP call is made; a body under the cap still sends.

## Tasks

- [x] Check `Content-Length` and the bytes actually read against the cap in the send route, after the guard and before parsing.
- [x] Add tests for over-cap and at-cap bodies in `tests/test_window_send.py`.

## Technical Notes

Count bytes read from the stream, not only the header, so a missing or false `Content-Length` doesn't bypass the cap.

## Blockers

None.

---

*Created: 2026-12-04*
