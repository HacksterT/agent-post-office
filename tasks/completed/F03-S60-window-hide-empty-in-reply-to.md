---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-05
priority: nice-to-have
---

# F03-S60: Hide the empty In reply to field for letters that are not replies

**Feature:** F03 — Parking Lot
**Captured from:** factory job 075-f03-s58-hide-the (#207), round-1/review-ui.md Notes
**Priority:** Nice-to-Have

## Summary

`renderLetter` in `src/postoffice/window/window.js` always adds an `In reply to` field. `asText(null)` returns an empty string, so every letter that is not a reply shows the label with nothing beside it. This is the same defect F03-S58 fixed for `Task state`. Leave the field out when `in_reply_to` is null.

## Acceptance Criteria

- [ ] A letter whose `in_reply_to` is null has no `In reply to` label in the letter modal.
- [ ] A letter with an `in_reply_to` still shows it.

## Tasks

- [ ] Make the `In reply to` `addField` call conditional on a non-null `in_reply_to`, as the `Task state` call is.
- [ ] Add or update a window static test for both cases, like `test_window_js_hides_an_empty_task_state`.

## Technical Notes

Keep `textContent` only and existing CSS. Leave `Repo` (it shows `none`) and `Thread` as they are.

## Blockers

None.

---

*Created: 2026-12-05*
