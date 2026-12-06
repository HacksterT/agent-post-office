---
type: parking-lot-item
feature: F03
status: draft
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

- [ ] With a test server and a fake webhook, a send to `<box>@<repo>` produces exactly one relay POST with `repo_id` set; an untagged send still produces one POST; no summary or body appears in either request.

## Tasks

- [ ] Choose how the relay follows tagged mail (for example an optional repeatable `--repo` option or a stream per registered repo, without changing `/events`), implement it, and add tests and the AGENTS.md Relay and setup.md text.

## Technical Notes

Changing `/events` was out of scope for S72; prefer a client-side approach. Keep dedup by message_id across streams and the 16-streams-per-box cap in mind.

## Blockers

None.

---

*Created: 2026-12-06*
