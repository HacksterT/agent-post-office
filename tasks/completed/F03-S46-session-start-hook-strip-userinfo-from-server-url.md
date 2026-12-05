---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: could-have
---

# F03-S46: Strip userinfo from the server URL in the SessionStart hook

**Feature:** F03 — Parking Lot
**Captured from:** factory job 053-f03-s43-keep-server (#142, PR #147), round-1/review-code.md and review-security.md Notes

## Summary

`postoffice hook session-start` (`src/postoffice/hook.py`) passes `$POSTOFFICE_URL` to httpx and the MCP client unchanged. With userinfo in the URL (for example `http://user:pw@127.0.0.1:7311/mcp`), httpx builds Basic auth from it and replaces the bearer `Authorization` header, so the server answers 401 and the hook prints its failure line and no mail. The window send and the shim already strip userinfo (F03-S43), so the same URL works there and fails in the hook.

## Acceptance Criteria

- [ ] With `$POSTOFFICE_URL` containing userinfo and mail waiting, the hook prints the same `additionalContext` as with the URL without userinfo. A test covers it.
- [ ] No hook output or stderr line contains the user or the password.
- [ ] A URL without userinfo behaves exactly as today.

## Tasks

- [ ] Run the hook's server URL through `shim.strip_userinfo` before it reaches httpx or the MCP client.
- [ ] Add the test and a sentence in AGENTS.md's SessionStart hook section.

## Blockers

None.

---

*Created: 2026-12-04*
