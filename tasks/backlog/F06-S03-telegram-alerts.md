---
type: story
feature: F06
status: draft
created: 2026-12-05
priority: medium
---

# F06-S03: Telegram alerts for flags

**Feature:** F06 — Postmaster (v2)
**Priority:** Should-Have

## Summary

Send Troy a Telegram message when the postmaster flags or holds a letter. Headers only, never the body or the model's reason, collapsed to at most one alert per 5 minutes with a count. Opt-in: with no bot token in the Keychain, nothing is sent.

## Context

Read "Alerts" under "Postmaster (v2)" in `docs/design.md`. Alerts are written as `postmaster_alert` audit rows by S02 (and S05 for holds).

## Scope

- Bot token from the Keychain (service `postoffice`, account `telegram`), chat id from `$POSTOFFICE_TELEGRAM_CHAT`; read at send time, never stored or logged. `postoffice admin set-telegram-token` stores the token from stdin.
- Text: `postoffice: <flagged|held> <message_id> from <sender> to <recipients> kind <kind> repo <repo> rules <ids>`. Later alerts within 5 minutes are counted and sent as one line when the window closes.
- A failed send writes `postmaster_alert_failed` with no exception text; mail is never affected.

## Out of Scope

Replying to Telegram to release a letter. Approval stays in the window and CLI.

## Acceptance Criteria

- [ ] With a stubbed Bot API, a flag sends one message with the headers above and nothing else.
- [ ] Five flags in a minute give one message, then one count line.
- [ ] No token: nothing is sent and nothing fails.
- [ ] The token never appears in a log, an audit row or an error.

## Test Plan

Automated with a stubbed Keychain and a stubbed Bot API. Manual on the Mac: Troy stores a real bot token and sees one alert on his phone.

## Tasks

- [ ] Keychain read and `set-telegram-token`.
- [ ] Alert formatter and 5-minute collapse.
- [ ] Sender with fixed failure audit.
- [ ] Tests; `AGENTS.md`; `docs/setup.md` step.

## Files Likely Touched

`src/postoffice/alerts.py` (new), `src/postoffice/admin.py`, `src/postoffice/cli.py`, tests, `AGENTS.md`, `docs/setup.md`.

## Technical Notes

`api.telegram.org` is the only network destination outside loopback in the whole post office; name it in `AGENTS.md`.

## Blockers

F06-S02.
