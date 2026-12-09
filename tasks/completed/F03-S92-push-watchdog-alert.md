---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-07
updated: 2026-12-09
priority: should-have
---

# F03-S92: The relay alerts Troy when it can't wake its agent

**Feature:** F03 — Parking Lot
**Captured from:** sysops_boy's proposal "my mailbox has no way to tell me when it's broken" (relay health check, last-woke time in `whoami`, failed-delivery count), assessed with Troy on 2026-12-07. Reshaped on 2026-12-09: Troy chose that each failure raise its own alert when it happens, instead of a server watchdog that rescans on a timer.
**Priority:** Should-Have

## Summary

The boxes woken by `postoffice relay` (grok, hermes, sysops_boy, repo_boy,
cortivus_boy, ezra) have no wake path except the relay. A failed webhook is
already covered: after its retries the relay raises a `wake_dropped` alert.
Three other failures are silent today. Each relay LaunchAgent already sets
`POSTOFFICE_ALERT_COMMAND`, but nothing uses it for these:

1. **Start-up refusal.** A bad secret file, no token, a wrong `--server` or a
   non-loopback URL. The relay prints one line to a log nobody reads and exits
   2. launchd restarts it every 60 seconds (`ThrottleInterval`), forever.
2. **Stream refusal.** The server names `troy` as the token's box, or names
   no box. The relay exits 2, with the same restart loop.
3. **Token refused.** `/events` answers 401 (the token was revoked, the box
   was deactivated or moved to the other door). `shim.follow_events` swallows
   it and retries with backoff forever. The relay looks alive and never wakes
   anything. This is the worst of the three.

This story makes the relay raise one owner alert at the moment it hits each
of these. Nothing runs on a timer and nothing polls. The relay already holds an
`alerts.Alerter` for `wake_dropped`, so the alert path exists.

Out of scope: a relay that is not running at all (its LaunchAgent unloaded or
the process killed). That is an operator action, not a failure, and catching it
would need a watcher on a timer, which Troy ruled out.

sysops_boy's three parts, and why each changed:

- **Relay health endpoint: dropped.** The relay has no listener by design, and the agents run off the Mini and can't reach a loopback port anyway.
- **Last-woke time in `whoami`: dropped.** An agent reads it only once it is awake, which is exactly when the wake path worked.
- **Failed-delivery count: already met.** The `wake_dropped` alert covers it per letter.

## Acceptance Criteria

- [ ] `alerts.EVENTS` gains `relay_down`. The alert has no message id, sender, kind, repo or rules; `recipients` is `[<the relay's box>]`. The stdin keys of the alert command stay exactly as they are.
- [ ] A start-up refusal (every check in AGENTS.md's Relay list) raises one `relay_down` alert through the relay's alerter, synchronously, before the relay exits 2. The stderr line and exit code are unchanged. The troy-box refusal is included.
- [ ] A stream refusal (troy token, or no box named) raises one `relay_down` alert before the relay exits 2. Stderr and exit code are unchanged.
- [ ] A 401 from `/events` raises one `relay_down` alert. The relay keeps retrying with its usual backoff, but raises no second alert until a stream has opened with 200 since the last one. Other non-200 answers and an unreachable server raise nothing (the server is down, so no mail is arriving either).
- [ ] A refusal repeated across launchd restarts raises one alert, not one a minute. The relay remembers that it has already alerted for the current failure. For example, it can keep a small marker file for its box in `~/.config/postoffice/`, mode 0600, with the token file's folder checks. It clears that memory the first time a stream opens with 200, so the next failure alerts again. A different failure alerts again.
- [ ] With `POSTOFFICE_ALERT_COMMAND` unset or empty, nothing is run or remembered, and the behaviour is exactly as today.
- [ ] An alert command that fails prints `postoffice relay: alert failed`, as `wake_dropped` does, and changes nothing else.
- [ ] `scripts/telegram-alert.sh` renders the event as `Post office: relay down for <box>. Its agent is not being woken; see the relay's log.`
- [ ] No alert, stderr line or marker file holds the token, the webhook url or key, the secret file path or the server URL.
- [ ] AGENTS.md (Relay, Alerts) and docs/setup.md describe the new alert. Tests cover each criterion with a temporary `HOME`, a stub alert command and a fake server; none touch the real launchd or the real home.

## Tasks

- [ ] Add `relay_down` to `alerts.py`, and its rendering to `scripts/telegram-alert.sh`.
- [ ] Have `shim.follow_events` report a 401 to its caller (a callback, like `accept` and `on_end`). The shim's behaviour stays the same.
- [ ] Raise the alert in `relay.main` for start-up and stream refusals, and in `Relay` for a 401. Add the once-per-failure memory.
- [ ] Tests, then the docs.

## Technical Notes

Start-up refusals happen before the relay's async loop runs, so deliver that
alert synchronously, as `pin.verify` does through `alerts.deliver`, but with
the relay's failure callback, not a store. The relay never opens a store.

The ordering rules for start-up refusals stay as they are. The troy-box check
still comes before any token, Keychain, secret file or network is touched.
Running the alert command does not break that rule.

The memory across restarts is what keeps this from paging Troy every 60
seconds under launchd's `KeepAlive` with `ThrottleInterval` 60. The relay's
in-process 5-minute collapse does not survive a restart.

## Blockers

None.

---

*Created: 2026-12-07. Rewritten: 2026-12-09.*
