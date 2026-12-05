---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: could-have
---

# F03-S44: Keep server-URL credentials out of the MCP client's connect log

**Feature:** F03 — Parking Lot
**Captured from:** factory job 050-f03-s41-keep-credentials (#134, PR #136), build.md and round-1/review-security.md Notes; confirmed by the owner's request on 2026-12-04
**Priority:** Could-Have

## Summary

`mcp.client.streamable_http` logs `Connecting to StreamableHTTP endpoint: {url}` at DEBUG with the URL it was given. The window's send and the shim pass the server URL from `--server` or `$POSTOFFICE_URL` unchanged, so a URL with userinfo (for example `http://user:pw@127.0.0.1:7311/mcp`) puts the user and password in that record. F03-S41's test had to capture logs at INFO instead of DEBUG because of this line.

Nothing leaks today: neither `postoffice window` nor `postoffice shim` configures logging, and the hook disables it. The leak appears once DEBUG logging is turned on.

## Acceptance Criteria

- [x] With a server URL containing userinfo and logging at DEBUG, a window send and a shim tool call write no log record containing the user or the password. Tests capture at DEBUG and check this.
- [x] `test_server_down_strips_userinfo` in `tests/test_window_send.py` captures at DEBUG, like the other tests in that file, and still passes.
- [x] A URL without userinfo behaves exactly as today.

## Tasks

- [x] Pass the MCP client a URL without userinfo in the window send and the shim (reuse `shim.strip_userinfo`), or refuse such a URL at start-up, whichever F03-S43 chose.
- [x] Raise the capture level in the F03-S41 test back to DEBUG and add the shim test.

## Technical Notes

Same cause as F03-S43 (httpx's INFO request line). One change that strips userinfo before the URL reaches httpx and the MCP client closes both.

## Blockers

None.

---

*Created: 2026-12-04*
