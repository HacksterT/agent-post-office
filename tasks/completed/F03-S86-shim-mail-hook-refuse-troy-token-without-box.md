---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-06
priority: should-have
---

# F03-S86: The shim, `postoffice mail` and the hook refuse a troy token however it is supplied

**Feature:** F03 - Parking Lot
**Captured from:** factory job 103-f03-s79-relay-refuses (#274, PR #300), intake.md Left out and round-1/review-security.md Notes
**Priority:** Should-Have

## Summary

The relay now refuses a troy token even when `POSTOFFICE_BOX` is unset or names another box (F03-S79). The shim, `postoffice mail` and the SessionStart hook still check only `token.box_id()`, the environment variable. With troy's token in `POSTOFFICE_TOKEN` and `POSTOFFICE_BOX` unset they resolve to the default box, load the token and act as troy: the shim and `mail` can send as troy, and all three can read troy's mail. Only the post office window may act as troy.

## Acceptance Criteria

- [ ] With `POSTOFFICE_TOKEN` set to a troy token and `POSTOFFICE_BOX` unset (or naming another box), `postoffice mail` (every command), the shim and the hook each refuse with their existing fixed troy refusal line and make no tool call or `/events` request that carries the token.
- [ ] With a non-troy token each client works as before.
- [ ] The refusal lines name no token, URL or path.

## Tasks

- [ ] Reuse the `X-Postoffice-Box` response header that `/events` now sends (see `relay.py` `Relay.accept` and the `accept` argument of `shim.follow_events`), or another check that learns the token's box from the server, without adding a tool call where the client makes none today.
- [ ] Add tests for a troy token with `POSTOFFICE_BOX` unset and with it naming another box, in each client; update the Shim, Mail command and SessionStart hook sections of `AGENTS.md`.

## Technical Notes

The hook must still exit 0 with empty stdout and one `postoffice hook: ...` stderr line. The shim keeps running and returns a tool error per call. Whether the check should instead be a server-side refusal of troy's token on the MCP and `/events` routes for non-window callers is a design choice for the spec writer; keep the change to what the story needs.

## Blockers

None.

---

*Created: 2026-12-06*
