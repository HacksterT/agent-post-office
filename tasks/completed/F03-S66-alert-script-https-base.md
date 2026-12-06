---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-05
priority: should-have
---

# F03-S66: Refuse a non-https Telegram base in the alert script

**Feature:** F03 - Parking Lot
**Captured from:** factory job 083-f06-s03-alerts-through (#212, PR #239), round-1/review-security.md Notes 1

## Summary

`scripts/telegram-alert.sh` reads `TELEGRAM_API_BASE` as a test hook, but it also works in production. Whoever sets it in the server's environment decides where the bot token is sent, including over plain `http://`. Only the owner controls that environment, so this is hardening, not a new trust boundary: the script should refuse a base that is not `https://` unless its host is loopback (which the stub-API tests use).

## Acceptance Criteria

- [ ] With `TELEGRAM_API_BASE` set to a non-loopback `http://` URL, the script exits 1 and makes no request.
- [ ] With the default base, an `https://` base or a loopback `http://` base (127.0.0.1, ::1, localhost), the script behaves as before and the existing tests pass.
- [ ] The refusal prints no token, chat id or URL.

## Tasks

- [ ] Add the scheme and host check before the token is put in any request.
- [ ] Add tests for a refused remote `http://` base and an accepted loopback one.

## Technical Notes

The script passes the URL to curl through `--config` from a pipe; keep the token out of argv and output as the existing tests require.

## Blockers

None.

---

*Created: 2026-12-05*
