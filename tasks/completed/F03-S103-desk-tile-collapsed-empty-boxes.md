---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-30
priority: should-have
---

# F03-S103: Desk tile: collapse empty boxes into short dim rows, and divide the summary from the boxes

**Feature:** F03 (Parking Lot)
**Captured from:** Troy's tile review on 2026-12-30, after F03-S100 grew the tile to five summary rows. It replaces F03-S96 (#374, the height cap).
**Priority:** Should-Have

## Summary

The desk tile draws five summary rows (`To answer`, `In line`, `Flagged`, `To sign`, `Owed`) and then one 26-point row for every active agent box, even boxes with nothing in line. With seven boxes it is about 366 points tall, and most of the box rows read 0. Troy wants every box to stay on the tile, but an empty one should be collapsed. He also wants the summary rows set apart from the box rows. Height capping (F03-S96) is no longer needed and is dropped.

## Acceptance Criteria

- [x] Boxes are drawn in two groups, each in glance's `boxes` order:
  - **Full rows** for boxes whose `count` is above 0. These are unchanged: red light while `unopened` > 0, the display name, the count at the right (`99+` over 99), 26 points tall.
  - **Collapsed rows** for boxes whose `count` is 0, after the full rows. Each is 16 points tall, with the display name only, in a smaller font (12 points), dimmed (the label colour at about 55% opacity), no count and no light.
- [x] A 1-point brass rule, inset to the row margins, sits between the summary rows and the first box row, with about 4 points of space above and below it. There is no rule when there are no box rows.
- [x] `TileLayout` computes the height from the five summary rows, the rule, the number of full rows times 26 and the number of collapsed rows times 16, never under the no-box minimum (184). The width rules are unchanged: 158 minimum, growing to 240 for the widest full or collapsed label, then truncating at the tail.
- [x] The VoiceOver value lists the full rows as today (`, <name> <count>, <unopened> unopened`), then the collapsed ones as `, <name> empty`.
- [x] Swift tests cover:
  - all boxes full;
  - all collapsed;
  - a mix, checking the order and the height;
  - the rule's presence and absence;
  - the width with a long collapsed label;
  - the VoiceOver value.
- [x] `AGENTS.md`'s Desk tile section and `docs/setup.md`, where they describe the tile rows, are updated. F03-S96 is moved to `tasks/completed/` with `status: completed` and a note that S103 replaced it.

## Tasks

- [x] Change `TileLayout`, the row model in `Display.swift` and the drawing in `TileView.swift`.
- [x] Update the accessibility value.
- [x] Add the Swift tests and update the docs.

## Technical Notes

- Glance is unchanged. The tile already has `count` and `unopened` per box. A box's `owed` stays parsed but not drawn; the summary `Owed` row covers it.
- The tile is compiled, so it must be rebuilt with `scripts/install-desk-tile.sh` after merging.
- Separately, the `Validation` section of `AGENTS.md` still says GitHub Actions runs the checks on every push. That workflow was removed on 2026-12-30 (commit af71982) at Troy's direction and will not come back. Correct that paragraph in the same change: the local `bash factory/checks.sh` is the only gate.

## Blockers

None.

---

*Created: 2026-12-30*
