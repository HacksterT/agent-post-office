---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-06
priority: should-have
---

# F03-S87: docs/setup.md describes the Certified count as always shown

**Feature:** F03 - Parking Lot
**Captured from:** factory job 113-f07-s05-certified-mail (#291, PR #311), round-1 and round-2 review-code.md Notes
**Priority:** Should-Have

## Summary

`docs/setup.md` (the "In the window" paragraph about Certified mail, around line 211) says "the plate shows `Certified <n>`". Since F07-S05 the plate shows a green `Certified <n>` pill only when the count is above 0, and nothing at 0. The tray and the release dialog (headed `Sign for this letter`, with a letter line and the line `Your PIN is your signature.`) also changed. The setup guide should match the window as AGENTS.md now describes it.

## Acceptance Criteria

- [ ] `docs/setup.md` says the plate shows a `Certified <n>` pill only while at least one letter is Certified, and describes the release dialog as a signature step headed `Sign for this letter`.
- [ ] No other sentence in `docs/setup.md` contradicts the Window paragraph in AGENTS.md about the Certified count, tray or release dialog.

## Tasks

- [ ] Reword the Certified paragraph in `docs/setup.md` to match AGENTS.md's Window section.

## Technical Notes

Docs only. Compare against the Window section in AGENTS.md.

## Blockers

None.

---

*Created: 2026-12-06*
