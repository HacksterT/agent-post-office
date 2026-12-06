---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-05
priority: nice-to-have
---

# F03-S58: Hide the empty Task state field for non-task letters

**Feature:** F03 — Parking Lot
**Captured from:** factory job 071-f05-s06-an-admin (#184, PR #202), round-3/review-ui.md Notes
**Priority:** Nice-to-Have

## Summary

`renderLetter` in `src/postoffice/window/window.js` always adds a `Task state` field, so letters of kind `note` and `admin`, and tasks with no reported state, show a label with an empty value. Leave the field out when `task_state` is null.

## Acceptance Criteria

- [x] A letter whose `task_state` is null has no `Task state` label in the letter modal.
- [x] A letter with a `task_state` still shows it.

## Tasks

- [x] Make the `Task state` `addField` call conditional on a non-null `task_state`.
- [x] Add or update a window static test for both cases.

## Technical Notes

Keep `textContent` only and existing CSS.

## Blockers

None.

---

*Created: 2026-12-05*
