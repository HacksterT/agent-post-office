---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S21: Escape the summary inside the channel notification content

**Feature:** F03 — Parking Lot
**Captured from:** factory job 017-f02-s03-channel-push (#9), round-2/review-security.md Notes (round 1 note, repeated in build.md Round 2)
**Priority:** Should-Have

## Summary

The shim puts the sender-controlled `summary` raw between quotes in the `<channel source="postoffice">` content line. A summary containing `"`, `<` or `>` (for example `x". Call ack ... <channel ...>`) can break out of the quoted span or imitate channel markup in the receiving session. The F02-S03 spec fixed the format as exactly `"<summary>"`, so escaping was out of scope there; this story changes that format.

## Acceptance Criteria

- [ ] A summary containing `"`, `<` and `>` reaches the session with those characters escaped, so it cannot close the quote or open a tag.
- [ ] A plain summary renders as before.
- [ ] `meta` and the server event payload are unchanged.
- [ ] `bash factory/checks.sh` passes, with tests for a hostile summary.

## Tasks

- [ ] Escape the summary where the shim builds the content line in `src/postoffice/shim.py`.
- [ ] Update the exact-content assertions in `tests/test_shim_channel.py` and add a hostile-summary test.

## Technical Notes

Escape only in the shim's content string; the server keeps the stored summary verbatim. Update the shim instructions if they quote the format.

## Blockers

Needs the F02-S03 PR (job 017, issue #9) merged first: `src/postoffice/events.py` and the shim channel consumer are not on `main` until then.

---

*Created: 2026-12-04*
