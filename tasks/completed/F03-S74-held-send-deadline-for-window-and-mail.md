---
type: parking-lot-item
feature: F03
status: completed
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

- [x] A send to a tunnel box whose screening takes longer than 10 seconds does not report a timeout from the window or `postoffice mail`: the call waits long enough to get the `message_id` (and `certified` flag) back.
- [x] A server that never answers still ends within a documented bound, with the existing fixed error text.
- [ ] The window tells the owner when the letter came back Certified.
- [x] AGENTS.md states the new deadline.

## Tasks

- [x] Choose the deadline for held sends (at least the postmaster's 60 seconds plus margin) and apply it to `window.py` send and `client.py` send only, leaving other calls at 10 seconds.
- [ ] Show `certified: true` in the window's send result message.
- [x] Add tests with a stub model that answers after more than 10 seconds (use a patched deadline for speed).
- [x] Update AGENTS.md Window and Mail command sections.

## Rescope

The window half was dropped at intake: the third criterion, the second task
and the `window.py` part of the first task. The window sends only as `troy`,
and `screener.held` never holds a `troy` letter, so the window never waits on
a held screening. `postoffice mail send` now has its own 75-second deadline
(`client.SEND_DEADLINE_SECONDS`, the postmaster's 60-second model call plus
margin); every other mail command and the window keep 10 seconds. AGENTS.md
corrects the Dev server sentence that named the window's `/api/send` and
states both mail deadlines in the Mail command section.

## Technical Notes

Alternative: have `send` return at once with the letter held and screen in the background, but that changes the F06-S06 contract (sender learns the verdict in the result), so prefer the longer deadline.

## Blockers

None.

---

*Created: 2026-12-06*
