---
type: parking-lot-item
feature: F03
status: draft
created: 2026-12-07
priority: should-have
---

# F03-S92: Alert Troy when a relay box's mail sits un-notified

**Feature:** F03 — Parking Lot
**Captured from:** sysops_boy's proposal "my mailbox has no way to tell me when it's broken" (relay health check, last-woke time in `whoami`, failed-delivery count), assessed with Troy on 2026-12-07. This story is the reshaped version.
**Priority:** Should-Have

## Summary

The boxes woken by `postoffice relay` (grok, hermes, sysops_boy, repo_boy,
cortivus_boy) have no wake path except the relay. When the relay is not
streaming, mail lands and nobody is woken, and from the agent's side that looks
the same as a quiet night. A failed webhook is already covered: after its retries the
relay raises a `wake_dropped` alert, and every relay LaunchAgent sets
`POSTOFFICE_ALERT_COMMAND`. Nothing covers the relay not streaming at all:
not running, stuck in a KeepAlive crash loop, exiting 2 on a refused stream,
or unable to reach the server. The server can already see that case. A
delivery to such a box that stays visible, un-acked and `notified_at` NULL
well past its `created_at` means no `/events` stream took it. This story adds
a server-side watchdog that raises one owner alert when that happens. It
follows the "check when it last succeeded" rule from the server, which is
awake when the agent is not.

sysops_boy's three parts, and why each changed:

- **Relay health endpoint: dropped.** The relay has no listener by design, and the agents run off the Mini and can't reach a loopback port anyway. A listener would add an inbound surface and prove nothing about the stream.
- **Last-woke time in `whoami`: dropped.** An agent reads it only once it is awake, which is exactly when the wake path worked. The relay also writes nothing to the store and makes no tool calls.
- **Failed-delivery count: already met.** The `wake_dropped` alert covers it per letter, collapsed to one alert every 5 minutes.

## Acceptance Criteria

- [ ] A box can be marked as push-expected, and unmarked, with new admin commands (`postoffice admin expect-push <box_id>` and `postoffice admin no-push <box_id>`, or one command with on/off). Each writes an audit row and refuses an unknown box and a no-op, following the patterns of `set-door` and `allow-recipient`. `admin boxes` shows the flag. No MCP tool or window route changes it.
- [ ] `postoffice serve` runs a watchdog in its lifespan, beside the screener and alerter. Every 5 minutes it looks for deliveries to push-expected boxes that pass `mail.NOT_HELD`, are un-acked, have `notified_at` NULL and have `created_at` more than 15 minutes ago.
- [ ] Each such letter raises exactly one `push_stale` alert (headers only, through `alerts.record_alert` and then `hand_in` after the commit), never a second time for that letter. The existing alerter collapses a burst of them into one run every 5 minutes.
- [ ] A Certified, rejected or still-held letter never triggers the alert. A released letter counts from its release time, not from `created_at`.
- [ ] `alerts.EVENTS` gains `push_stale`, and `scripts/telegram-alert.sh` renders it as `Post office: push stale <message_id> from <sender> to <recipients> ...`.
- [ ] A relay restart that reconnects within the threshold catches up through replay and raises no alert.
- [ ] AGENTS.md documents the flag, the commands, the watchdog and the new event. Tests cover each criterion with a temporary data home.

## Tasks

- [ ] Schema migration: a push-expected column on `boxes`, default off.
- [ ] Add the admin commands and the `admin boxes` column, sharing functions in `admin.py`.
- [ ] Add the watchdog task in the server lifespan. It must not hold a write transaction across the scan and must stop cleanly on shutdown.
- [ ] Add the `push_stale` event to `alerts.py` and the alert script.
- [ ] Tests, then the AGENTS.md update.
- [ ] After merge, the owner runs the admin command for grok, hermes, sysops_boy, repo_boy and cortivus_boy.

## Technical Notes

`notified_at` is set when the first `/events` event for a delivery goes out,
on either listener. So NULL plus age means no stream for that box was
connected and taking events. A per-box flag is needed because
claude_desktop, Grok Build and the window's troy box have no push at all and
would trip the alert constantly. Mark the alert as sent with its
`postmaster_alert` row (`event=push_stale`), so the scan can skip letters it
has already alerted on and a restart sends nothing twice. Pick the alert
row's detail so it matches the other events. The 5- and 15-minute values are
constants, not settings.

The watchdog is a timer inside the server, not an agent poll, so it does not
conflict with the no-polling rule for agents.

## Blockers

None.

---

*Created: 2026-12-07*
