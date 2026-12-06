---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-05
priority: nice-to-have
---

# F03-S59: Restore Repo and explain the disabled Repo select when Kind leaves Admin

**Feature:** F03 — Parking Lot
**Captured from:** factory job 073-f05-s07-write-one (#196, PR #209), build.md Log (the two compose UX notes carried over from job 071, #184, PR #202)
**Priority:** Nice-to-Have

## Summary

In the window's compose modal, choosing the Admin kind empties and disables the Repo select (`syncRepoToKind` in `src/postoffice/window/window.js`). Two rough edges remain. First, when the owner switches Kind back to Note or Task, Repo stays empty, so a repo they had chosen is lost and a task then fails with `repo_required`. Second, while Repo is disabled nothing on screen says why, so the greyed-out select looks broken.

## Acceptance Criteria

- [ ] Choose a repo, switch Kind to Admin, then back to Note or Task: Repo shows the repo chosen before.
- [ ] While Kind is Admin, a short text next to Repo says admin letters carry no repo.
- [ ] That text is hidden again when Kind is not Admin.
- [ ] Sending an admin letter still sends no repo.

## Tasks

- [ ] Remember Repo's value when Admin is chosen and restore it when Kind leaves Admin (and clear it on form reset and new letter).
- [ ] Add the explanation text, set with `textContent`, shown only while Repo is disabled.
- [ ] Add window static tests for both behaviours.

## Technical Notes

Keep the existing palette and focus rules and the CSP (`factory/policy.md`, UI). Touches `syncRepoToKind` and `resetCompose`; a repo restored after a reply prefill must not override the reply's own repo.

## Blockers

None.

---

*Created: 2026-12-05*
