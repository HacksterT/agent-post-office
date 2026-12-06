---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-06
priority: should-have
---

# F03-S79: Relay refuses a troy token however it is supplied

**Feature:** F03 - Parking Lot
**Captured from:** factory job 094-f03-s72-relay-new (#261, PR pending), round-1/review-security.md Notes 2
**Priority:** Should-Have

## Summary

The relay refuses `POSTOFFICE_BOX=troy` through `token.box_id()`. If `POSTOFFICE_TOKEN` holds troy's token while `POSTOFFICE_BOX` is unset, the box resolves to the default and the relay would follow and forward headers of troy's untagged mail to a webhook. The spec says the relay never relays troy's mail.

## Acceptance Criteria

- [ ] With `POSTOFFICE_TOKEN` set to a troy token and `POSTOFFICE_BOX` unset, `postoffice relay` exits 2 with a fixed line and makes no webhook POST.

## Tasks

- [ ] Have the relay learn the token's box (for example one `whoami` call, or a server refusal of relay-style `/events` for troy) and refuse troy, then add a test and the AGENTS.md Relay text.

## Technical Notes

`postoffice mail` and the shim have the same gap in principle (see F03-S73); a fix that asks the server who the token belongs to can serve all of them. The relay must still not read the token before its start-up refusals.

## Blockers

None.

---

*Created: 2026-12-06*
