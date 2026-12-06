---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-05
priority: should-have
---

# F03-S55: Warn when a new troy Keychain token leaves the old one live

**Feature:** F03 — Parking Lot
**Captured from:** factory job 066-f05-s04-window-admin (#180, PR #190), round-1/review-security.md Notes 3
**Priority:** Should-Have

## Summary

Issuing a `troy` token to the Keychain, from the CLI or the window, replaces the Keychain item but leaves the earlier troy credential live and gives no notice, unlike the token-file case, which warns. The owner can be left with an orphaned live credential.

## Acceptance Criteria

- [ ] When a troy token is issued to the Keychain while an unrevoked troy credential exists, the window response carries a `warning` naming `revoke`, and the CLI prints the same notice on stderr. Tests cover both, and the warning never contains a token.

## Tasks

- [ ] Check for live credentials of the box before the issue; add the warning to the window response and the CLI; document in AGENTS.md.

## Technical Notes

Keep existing success bodies unchanged when no earlier live credential exists.

## Blockers

None.

---

*Created: 2026-12-05*
