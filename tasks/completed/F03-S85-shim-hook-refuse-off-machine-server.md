---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-06
priority: should-have
---

# F03-S85: The shim and the hook refuse a server URL off this machine

**Feature:** F03 - Parking Lot
**Captured from:** factory job 102-f03-s78-loopback-only (#273, PR pending), round-1/review-security.md Notes and decision.md
**Priority:** Should-Have

## Summary

`postoffice mail`, `postoffice relay` and the window refuse a server URL whose host is not `127.0.0.1`, `::1` or `localhost`, so the box token never leaves the machine. The shim (`postoffice shim`) and the SessionStart hook accept any `--server` or `$POSTOFFICE_URL` and send the bearer token to it, including to a remote host over plain http. A mistyped or planted `POSTOFFICE_URL` would leak the token. They should refuse the same way the other clients do.

## Acceptance Criteria

- [ ] With `$POSTOFFICE_URL` or `--server` naming a host outside `127.0.0.1`, `::1` and `localhost`, the shim and the hook make no connection and send no token; each ends with a fixed refusal line that names no token, URL or exception text.
- [ ] A loopback URL works as before for both.

## Tasks

- [ ] Reuse `client.LOOPBACK_HOSTS` and the host check `mail` uses (`client.py`), and apply it in `shim.py` and `hook.py` before the token is loaded.
- [ ] Add tests for a refused remote URL and an accepted loopback URL in each, and a line in the Shim and SessionStart hook sections of `AGENTS.md`.

## Technical Notes

The hook must still exit 0 with empty stdout and one `postoffice hook: ...` stderr line on failure. The shim keeps running and returns a tool error per call, as it does with no token.

## Blockers

None.

---

*Created: 2026-12-06*
