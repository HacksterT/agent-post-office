---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-06
priority: should-have
---

# F03-S78: Loopback-only clients ignore proxy variables

**Feature:** F03 - Parking Lot
**Captured from:** factory job 094-f03-s72-relay-new (#261, PR pending), round-1/review-security.md Notes (pre-existing, inherited via shim.follow_events)
**Priority:** Should-Have

## Summary

The shim's `/events` reader and its MCP session (`src/postoffice/shim.py`, `create_mcp_http_client`), and so `postoffice relay`, `postoffice mail` and the hook, leave httpx's `trust_env` at its default. An `HTTP_PROXY` or `ALL_PROXY` variable in the environment, without `NO_PROXY` covering loopback, could route a request carrying the box's bearer token through that proxy. The postmaster and the relay's webhook client already set `trust_env=False`.

## Acceptance Criteria

- [ ] With `HTTP_PROXY` and `ALL_PROXY` pointing at a local listener, the shim's `/events` stream, a shim tool call, `postoffice mail` and the hook reach the test server directly and the listener sees no request.

## Tasks

- [ ] Pass `trust_env=False` (via the factory's client creation) in every place the shim, hook and mail command build an HTTP client, and add a proxy-variable test for each.

## Technical Notes

`create_mcp_http_client` takes headers and timeout; check whether the installed mcp version accepts an `auth` or transport override, or build the `httpx.AsyncClient` factory passed to the transport directly.

## Blockers

None.

---

*Created: 2026-12-06*
