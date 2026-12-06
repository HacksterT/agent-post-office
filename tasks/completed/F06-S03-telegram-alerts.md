---
type: story
feature: F06
status: completed
created: 2026-12-05
priority: high
---

# F06-S03: Alerts through an alert command and Telegram

**Feature:** F06: Postmaster (v2)
**Priority:** Must-Have

## Summary

Send Troy an alert outside the window when the postmaster flags a letter, when a letter becomes Certified, and when the PIN locks. The post office runs an owner-configured alert command with one JSON line of headers; the repository ships `scripts/telegram-alert.sh`, which posts it to Telegram with the bot Troy already uses for Ezra. Headers only, collapsed to one alert per 5 minutes with a count.

## Context

Read "Alerts" under "Postmaster (v2)" in `docs/design.md`. S02 writes `postmaster_alert` audit rows for flags; S05 and S06 add PIN lockouts and Certified letters. Troy decided (2026-12-05) that the bot token and chat id live in this repository's `.env` as `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID`, read only by the shell script. The Python code never reads `.env`, and agents never read it. Ezra's own `scripts/notify/send-telegram.sh` (in the ezra-assistant repo) does the same thing with curl and `sendMessage`; mirror its approach, not its file. Ezra already polls `getUpdates` on that bot, so nothing here may poll or set a webhook.

## Scope

- `src/postoffice/alerts.py`: `raise_alert(conn, event)` where event is `flagged`, `certified` or `pin_lockout` with headers (message id, sender, recipients, kind, repo, rule ids). It writes `postmaster_alert` and, when `$POSTOFFICE_ALERT_COMMAND` is set, runs it: an absolute path, no shell, the JSON line on stdin, a 10-second limit, stdout and stderr discarded. Collapse: at most one run per 5 minutes; alerts in between are counted and sent as one summary line on the next run or when the window closes.
- A failed or timed-out command writes `postmaster_alert_failed` with no output or exception text. Mail is never affected.
- `scripts/telegram-alert.sh`: reads only the `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` lines from the `.env` next to the repository root (path overridable by `$POSTOFFICE_ALERT_ENV_FILE` for tests), never prints them, and posts one plain-text `sendMessage`. Text: `Post office: <flagged|Certified|PIN locked> <message_id> from <sender> to <recipients> kind <kind> repo <repo> rules <ids>`; a Certified alert adds `Open the post office window and enter your PIN to release it.` Exit 0 on success, 1 otherwise.
- Wire S02's flag path to `raise_alert`.
- `AGENTS.md`: the alert command, and that `scripts/telegram-alert.sh` is the only thing in the repository that reads `.env`, and only those two keys. `docs/setup.md`: copy the two values from Ezra's bot into `.env`, and set `POSTOFFICE_ALERT_COMMAND` in the LaunchAgent.

## Out of Scope

Entering the PIN or releasing mail from Telegram. Reading Telegram replies. Any polling or webhook on the bot.

## Acceptance Criteria

- [x] A flag runs the alert command once with a JSON line holding only the header fields; no body, summary or reason.
- [x] Five alerts within a minute run the command once, then once more with a count line.
- [x] No `$POSTOFFICE_ALERT_COMMAND`: the audit row is written and nothing runs.
- [x] A failing or hanging command (stub) is cut off at 10 s and audited without its output.
- [x] `telegram-alert.sh` against a stub Bot API server and a temporary env file sends one `sendMessage` with the expected text, and never echoes the token; with a missing key it exits 1 without a request.
- [x] No Python module opens a file named `.env` (a grep test).

## Test Plan

Automated with a stub alert command, a stub Bot API on loopback (the script takes `$TELEGRAM_API_BASE` for tests, defaulting to the real API) and a temporary env file with made-up values. Manual on the Mac: Troy adds the two keys to `.env`, sets the command, and sees one alert on his phone.

## Tasks

- [x] `alerts.py` with collapse and audit.
- [x] Command runner with limit.
- [x] `scripts/telegram-alert.sh`.
- [x] Wire the S02 flag path.
- [x] Tests; `AGENTS.md`; `docs/setup.md`.

## Files Likely Touched

`src/postoffice/alerts.py` (new), `src/postoffice/postmaster.py`, `scripts/telegram-alert.sh` (new), tests, `AGENTS.md`, `docs/setup.md`.

## Technical Notes

Run the command from the server's background worker, never on the send path. Keep `docs/setup.md` free of hostnames (its docs test refuses them): describe the Bot API without its domain.

## Blockers

F06-S02.
