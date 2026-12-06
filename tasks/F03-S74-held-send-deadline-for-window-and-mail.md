---
type: parking-lot-item
feature: F03
status: draft
created: 2026-12-06
priority: should-have
---

# F03-S74: Held sends outlast the 10-second client deadline

**Feature:** F03 - Parking Lot
**Captured from:** factory job 092-f06-s06-certified-mail (#215, PR #259), build.md Log (follow-up for the maintainer)
**Priority:** Should-Have

## Summary

A send held for Certified screening (tunnel sender or recipient) is screened before `send` returns and can take up to 60 seconds (the postmaster's `DEADLINE_SECONDS`). The window's `/api/send` (`SEND_DEADLINE_SECONDS = 10`) and `postoffice mail` (10-second session deadline) give up first: they report "isn't answering" or "server did not answer in time" while the server still screens and then holds or delivers the letter. The owner may resend a letter that was already sent.

## Acceptance Criteria

- [ ] A send to a tunnel box whose screening takes longer than 10 seconds does not report a timeout from the window or `postoffice mail`: the call waits long enough to get the `message_id` (and `certified` flag) back.
- [ ] A server that never answers still ends within a documented bound, with the existing fixed error text.
- [ ] The window tells the owner when the letter came back Certified.
- [ ] AGENTS.md states the new deadline.

## Tasks

- [ ] Choose the deadline for held sends (at least the postmaster's 60 seconds plus margin) and apply it to `window.py` send and `client.py` send only, leaving other calls at 10 seconds.
- [ ] Show `certified: true` in the window's send result message.
- [ ] Add tests with a stub model that answers after more than 10 seconds (use a patched deadline for speed).
- [ ] Update AGENTS.md Window and Mail command sections.

## Technical Notes

Alternative: have `send` return at once with the letter held and screen in the background, but that changes the F06-S06 contract (sender learns the verdict in the result), so prefer the longer deadline.

## Blockers

None.

---

*Created: 2026-12-06*
