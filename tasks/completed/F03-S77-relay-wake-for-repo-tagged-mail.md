---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-06
priority: should-have
---

# F03-S77: Relay wakes the agent for repo-tagged mail

**Feature:** F03 - Parking Lot
**Captured from:** factory job 094-f03-s72-relay-new (#261, PR pending), decision.md For the human item 3 and spec.md Assumptions
**Priority:** Should-Have

## Summary

`postoffice relay` sends no repo headers, so `/events` gives it only the box's untagged mail. A letter addressed `grok@<repo>` or `hermes@<repo>` is delivered but never pushed, so the agent is not woken and the owner's push goal silently fails for that mail. The relay should also wake the agent for tagged mail, still with header-only payloads.

## Acceptance Criteria

- [x] With a test server and a fake webhook, a send to `<box>@<repo>` produces exactly one relay POST with `repo_id` set; an untagged send still produces one POST; no summary or body appears in either request.

## Tasks

- [x] Choose how the relay follows tagged mail (for example an optional repeatable `--repo` option or a stream per registered repo, without changing `/events`), implement it, and add tests and the AGENTS.md Relay and setup.md text.

## Resolution

Already met before this story; closed with no relay or server change. Only `claude_code` gets repo-tagged deliveries (`mail.REPO_ADDRESSED_BOXES`), so a letter to `grok@<repo>` or `hermes@<repo>` is delivered untagged and today's relay already pushes it, with `repo_id` set from the message. Factory job 101-f03-s77-relay-wakes (#272) built a `--repo` option first, found the premise false, and on Troy's call replaced it with `test_end_to_end_repo_addressed_send_one_post` in `tests/test_relay.py` (the untagged case stays covered by `test_end_to_end_one_send_one_post`) and corrected the AGENTS.md Relay and `docs/setup.md` wording. A relay for `claude_code` would still miss repo-tagged mail; nobody runs one.

## Technical Notes

Changing `/events` was out of scope for S72; prefer a client-side approach. Keep dedup by message_id across streams and the 16-streams-per-box cap in mind.

## Blockers

None.

---

*Created: 2026-12-06*
