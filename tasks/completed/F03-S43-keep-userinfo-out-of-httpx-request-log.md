---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: could-have
---

# F03-S43: Keep server-URL credentials out of httpx's request log

**Feature:** F03 — Parking Lot
**Captured from:** factory job 050-f03-s41-keep-credentials (#134, PR #136), round-1/review-code.md Notes; confirmed by the owner's request on 2026-12-04
**Priority:** Could-Have

## Summary

The window's send (`call_send` in `src/postoffice/window.py`) and the shim connect to the post office with the server URL exactly as given by `--server` or `$POSTOFFICE_URL`. If that URL carries userinfo (for example `http://user:pw@127.0.0.1:7311/mcp`, which the window's loopback check accepts), httpx keeps it in `request.url` and logs it at INFO after every response: `HTTP Request: POST http://user:pw@127.0.0.1:7311/mcp "HTTP/1.1 200 OK"` (`httpx/_client.py`). Verified against the locked httpx: `httpx.Request("POST", "http://u:p@127.0.0.1/x").url` keeps `u:p@`.

Nothing leaks today: neither `postoffice window` nor `postoffice shim` configures logging, so INFO records reach no handler, and `postoffice hook session-start` disables logging. The leak appears as soon as anyone raises the log level (a `--log-level`, a `basicConfig`, a future debug flag). The post office authenticates with the bearer token, so userinfo in the server URL is never needed.

## Acceptance Criteria

- [ ] With a server URL containing userinfo and logging at INFO, a successful window send writes no log record containing the user or the password. A test captures logs at INFO and checks this.
- [ ] The same holds for a shim tool call. A test covers it.
- [ ] A URL without userinfo behaves exactly as today.

## Tasks

- [ ] Strip userinfo from the server URL before it is passed to httpx or the MCP client, in the window send and in the shim (reuse `shim.strip_userinfo`). Alternatively, refuse a server URL with userinfo at start-up with a one-line error; pick one and record it in AGENTS.md.
- [ ] Add the tests.

## Technical Notes

F03-S44 (the MCP client's DEBUG connect line) has the same cause. Stripping userinfo before the URL reaches httpx and the MCP client closes both; build them together if that is the fix chosen.

## Blockers

None.

---

*Created: 2026-12-04*
