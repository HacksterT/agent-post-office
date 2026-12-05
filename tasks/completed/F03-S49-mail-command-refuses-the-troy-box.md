---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S49: Make `postoffice mail` refuse the `troy` box

**Feature:** F03 — Parking Lot
**Captured from:** factory job 057-f03-s48-give-shell (#155, PR #163), round-1/review-security.md Notes
**Priority:** Should-Have

## Summary

`postoffice mail` picks the box from `$POSTOFFICE_BOX` and reads that box's token from the Keychain. A shell-only agent such as GrokBot can therefore run `POSTOFFICE_BOX=troy postoffice mail send ...` and send as the owner. The window is the only intended `troy` sender. The mail command should refuse the `troy` box so the one-liner no longer works. This does not stop an agent that reads the Keychain directly with `security`, which is an existing limit.

## Acceptance Criteria

- [ ] With `POSTOFFICE_BOX=troy`, every `postoffice mail` subcommand exits 2 with one fixed `postoffice mail: ...` stderr line, before any Keychain read or connection.
- [ ] Other boxes (`claude_code`, `grok`) behave as before.
- [ ] A test covers the refusal with a stubbed Keychain and asserts no token lookup and no server call.

## Tasks

- [ ] Add the box check at the start of `client.run` in `src/postoffice/client.py`.
- [ ] Add tests in `tests/test_mail_cli.py` and one line in the "Mail command" section of `AGENTS.md`.

## Technical Notes

No server, auth or token storage change. The shim and hook keep their current box rules.

## Blockers

None.

---

*Created: 2026-12-04*
