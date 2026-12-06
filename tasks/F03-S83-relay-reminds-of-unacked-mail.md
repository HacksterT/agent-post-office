---
type: parking-lot-item
feature: F03
status: draft
created: 2026-12-06
priority: should-have
---

# F03-S83: The relay reminds the agent of mail a dropped wake missed

**Feature:** F03 - Parking Lot
**Captured from:** GrokBot's day-one review in the post office (2026-12-06), on Troy's request
**Priority:** Should-Have

## Summary

The relay POSTs a wake once per letter. When all three attempts fail (5 s and 20 s retries), the
event is dropped and the letter waits un-acked until someone checks by hand. The `/events` replay
does not help, because the first event already set the delivery's `notified_at`. Add a reminder
sweep: every hour, the relay checks its box for untagged, un-acked letters older than one hour
that have had no successful POST, and sends one wake for them (`count` the number found,
`message_ids` their ids). A wake that succeeds marks those letters reminded, so each letter gets
at most one reminder.

## Scope

- The relay keeps, in memory, the message ids whose POST succeeded and the ids already reminded.
- Every 3600 seconds it calls `check_box` (untagged mail only, with `limit` 50) on a fresh MCP
  session with its token. That is its first tool call, so the relay section's "makes no tool
  call" line changes. Ids that are older than 3600 seconds, not in either set, and absent from
  every POST in flight are sent as one wake through the normal POST path and collapse window,
  with `"event": "postoffice_reminder"`.
- A failed sweep (server down, token refused) prints `postoffice relay: reminder check failed`
  once and tries again on the next hour.
- AGENTS.md's Relay section is updated: the reminder event, the sweep's interval and its single
  tool call.

## Out of scope

- Persisting the sets across relay restarts. After a restart, one reminder may repeat.
- A relay health check or alert when a relay LaunchAgent is down. That could be its own story.
- Changes to the server or to `/events`.

## Acceptance Criteria

- [ ] With a webhook stub that fails every attempt, a letter's wake is dropped, and after the (test-shortened) sweep interval the relay sends exactly one `postoffice_reminder` POST naming that letter.
- [ ] A letter whose wake succeeded is never reminded.
- [ ] A letter acked before the sweep is never reminded.
- [ ] Each letter is reminded at most once per relay process.
- [ ] A sweep against a stopped server prints `postoffice relay: reminder check failed` once and the relay keeps running.
- [ ] Payload keys are exactly the existing ones; only `event` differs.

## Test Plan

Automated: extend `tests/test_relay.py` with a patchable sweep interval and age threshold, plus
`bash factory/checks.sh`.

## Tasks

1. Track successful and reminded ids in `src/postoffice/relay.py`.
2. Add the hourly sweep, using `client`'s existing session code for the single `check_box` call.
3. Tests.
4. AGENTS.md.
5. Move this story to `tasks/completed/` with `status: completed`.

## Files likely touched

`src/postoffice/relay.py`, `tests/test_relay.py`, `AGENTS.md`.

## Blockers

None.
