---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-06
priority: should-have
---

# F03-S83: The relay alerts the owner when a wake is dropped

**Feature:** F03 - Parking Lot
**Captured from:** GrokBot's day-one review in the post office (2026-12-06), on Troy's request
**Priority:** Should-Have

## Summary

The relay POSTs a wake once per letter. When all three attempts fail (5 s and 20 s retries), the
event is dropped and the letter waits un-acked until someone checks by hand; the `/events`
replay does not help, because the first event already set the delivery's `notified_at`. A
dropped wake usually means the agent is off. So instead of reminding the agent, the relay now
alerts the owner: one `wake_dropped` alert through `$POSTOFFICE_ALERT_COMMAND`, the same
Telegram path flagged and Certified alerts use. The story first proposed an hourly `check_box`
sweep and a `postoffice_reminder` wake; on the owner's answer (no polling of any kind) both
were dropped.

## Scope

- `alerts.EVENTS` gains `wake_dropped`.
- When `relay.deliver` drops a wake, the relay hands its own `alerts.Alerter` one alert, headers
  only: the dropped POST's latest letter, its sender, `[<the relay's box>]`, its kind and repo,
  no rules. A wake that succeeds alerts nothing, and the relay does nothing more for the letter.
- The relay's alerter is `alerts.Alerter` itself, with its command rules and 5-minute collapse,
  run unregistered in the relay's task group (`Alerter.dispatch_forever`). `Alerter` gains an
  optional `on_failed` callback, so the relay's alerter has no home, never opens a store and
  prints `postoffice relay: alert failed` for a failed run, and `withheld_env`, so the command
  runs without `POSTOFFICE_TOKEN`. The server's alerter is unchanged.
- `scripts/telegram-alert.sh` labels the event `wake dropped`.
- AGENTS.md (Relay and Alerts) and `docs/setup.md` ("Push to GrokBot and Hermes") describe the
  alert, the plist entry and the new log line.

## Out of scope

- The hourly sweep, any `check_box` call or MCP session from the relay, the
  `postoffice_reminder` event and any re-send or reminder (dropped on the owner's answer).
- Persisting anything across relay restarts.
- A relay health check or alert when a relay LaunchAgent is down.
- Changes to the server, `/events`, the store or the server's alert callers.

## Acceptance Criteria

- [x] `alerts.Alert("wake_dropped", ...)` constructs; an unknown event still raises `ValueError`.
- [x] A wake that fails every attempt is POSTed three times, dropped, and runs the alert command once with exactly the existing stdin keys and `wake_dropped`, the letter's id, sender, `[<box>]`, kind, repo, `[]`, `count` 1; no fourth POST follows.
- [x] A wake that succeeds runs no alert command.
- [x] With `$POSTOFFICE_ALERT_COMMAND` unset, a drop runs nothing and stderr is unchanged.
- [x] A command that exits non-zero, is a relative path, can't start or times out prints one `postoffice relay: alert failed` per run, opens no store, and the relay keeps relaying.
- [x] Drops inside one alert window collapse: one run at once, then one run naming the latest with the number held as `count`.
- [x] The command's environment has no `POSTOFFICE_TOKEN`.
- [x] A slow command never delays the next wake's POST.
- [x] The server's alerter still writes `postmaster_alert_failed` rows.
- [x] `scripts/telegram-alert.sh` sends `Post office: wake dropped ...` with no PIN line, and the count line for `count` over 1.

## Test Plan

Automated: `tests/test_relay.py` and `tests/test_alerts.py` with patched windows, delays and
timeouts, plus `bash factory/checks.sh`.

## Files touched

`src/postoffice/alerts.py`, `src/postoffice/relay.py`, `scripts/telegram-alert.sh`,
`tests/helpers.py`, `tests/test_alerts.py`, `tests/test_relay.py`, `AGENTS.md`, `docs/setup.md`.

## Blockers

None.
