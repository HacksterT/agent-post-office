---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-05
priority: should-have
---

# F03-S63: Limit put_file volume for tunnel boxes

**Feature:** F03 - Parking Lot
**Captured from:** factory job 080-f06-s04-doors-per (#213, PR #230), round-1/review-security.md Notes

## Summary

F06-S04 limits tunnel boxes to 20 `send` calls an hour and 100 a day, but the limit covers `send` only. A box on the tunnel door can still call `put_file` without any volume limit, each call up to the 5 MiB cap, and so fill the blob store. The tunnel door exists for a box that may be driven by an agent that read a poisoned page, so the upload path needs a limit like the send path has. F06-S06 holds over-limit letters but does not touch `put_file`.

## Acceptance Criteria

- [ ] A tunnel box's 21st `put_file` in a rolling hour, or 101st in a rolling day, is refused with a fixed tool error text and one coalesced `put_file_rejected` audit row naming the rule.
- [ ] An internal box can call `put_file` any number of times with no new refusal.
- [ ] The uploads of a tunnel box that stay under both limits succeed as today.

## Tasks

- [ ] Count a tunnel box's `put_file` calls over the rolling hour and day (new column or the existing audit rows, whichever needs no new write on the read path).
- [ ] Refuse over-limit calls on tunnel boxes only, with a fixed text.
- [ ] Tests with a tunnel-door server and a temporary home; update `AGENTS.md` Dev server.

## Technical Notes

`put_file` is in `src/postoffice/server.py`; the tunnel send rules and `over_limit` are in `src/postoffice/mail.py`. Reuse the 20 and 100 limits unless the owner sets others.

## Blockers

F06-S04 (PR #230) must be merged first, since it adds `boxes.door`.

---

*Created: 2026-12-05*
