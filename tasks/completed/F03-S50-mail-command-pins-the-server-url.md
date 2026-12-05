---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S50: Stop `postoffice mail --server` sending the token to any loopback port

**Feature:** F03 — Parking Lot
**Captured from:** factory job 057-f03-s48-give-shell (#155, PR #163), round-2/review-security.md Notes
**Priority:** Should-Have

## Summary

`postoffice mail` refuses a server URL whose host is not loopback, but the agent still chooses `--server` on each call, so it can point the box token at any local port. If the owner runs a loopback reverse proxy, tunnel endpoint or dev server that logs headers, a prompt-injected mail could route the token through it. The mail command should use only the owner-configured URL (`$POSTOFFICE_URL` or the default) and drop the per-call `--server`, or at least refuse a port that differs from the configured one.

## Acceptance Criteria

- [ ] `postoffice mail <subcommand> --server <url>` with a URL other than the configured one is refused with exit 2 and a fixed stderr line, before the Keychain read or any connection.
- [ ] Without `--server`, the URL still comes from `$POSTOFFICE_URL`, else `http://127.0.0.1:7311/mcp`.
- [ ] A test listens on a second loopback port and shows it never receives a connection.
- [ ] `AGENTS.md` and `docs/setup.md` no longer show `--server` on `mail` commands (if they did).

## Tasks

- [ ] Remove or restrict `--server` on the `mail` subparsers in `src/postoffice/cli.py` and `client.py`.
- [ ] Update `tests/test_mail_cli.py` and the docs.

## Technical Notes

Do not change the shim's or the hook's `--server` handling. Redirects are not a concern: httpx does not follow them here.

## Blockers

None.

---

*Created: 2026-12-04*
