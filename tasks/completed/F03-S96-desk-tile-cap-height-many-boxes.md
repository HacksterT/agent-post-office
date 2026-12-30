---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-09
priority: should-have
---

# F03-S96: Cap the desk tile's height when there are many boxes

**Feature:** F03 — Parking Lot
**Captured from:** factory job 129-desk-tile-a-row (#362), round-1/review-ux.md Notes and round-1/review-ui.md Notes

**Replaced by F03-S103:** empty boxes now collapse into 16-point rows instead of the tile capping its height, so this story was not built.

## Summary

The desk tile now draws one row per active agent box, and `TileLayout` (`apps/desk-tile/Sources/DeskTileCore/Layout.swift`) computes its height as `topMargin + rows * rowHeight + bottomMargin` with no upper bound. With enough boxes the tile can grow taller than the screen's visible frame, and `TilePosition.frame` can only shift it, not shrink it, so rows fall off screen. The reviewers noted this was not exercised.

## Acceptance Criteria

- [ ] `TileLayout` takes a maximum height (the visible frame's height minus a margin) and, when the rows do not fit, shows as many box rows as fit and a final row `+N more` with N the hidden boxes.
- [ ] Boxes with unopened mail are kept ahead of hidden ones, and the VoiceOver value still names every box.
- [ ] Swift tests cover: rows that fit (unchanged), rows that overflow (the `+N more` row and the height at the cap), and the 158 by 158 no-box case.

## Tasks

- [ ] Add the height cap and overflow row to `TileLayout`.
- [ ] Pass the visible frame height from `TileController`.
- [ ] Add the Swift tests.

## Technical Notes

Keep the layout pure, as it is today. Glance output stays unchanged.

## Blockers

None.

---

*Created: 2026-12-09*
