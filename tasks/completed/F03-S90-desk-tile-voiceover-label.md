---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-07
priority: should-have
---

# F03-S90: Desk tile exposes its counts to VoiceOver

**Feature:** F03 - Parking Lot
**Captured from:** factory job 119-f09-s02-the-desk (#330, PR #337), round-1/review-ui.md and review-ux.md Notes
**Priority:** Should-Have

## Summary

`apps/desk-tile/Sources/desk-tile/TileView.swift` draws everything in `draw(_:)` and has no accessibility element, label or value, so VoiceOver reads nothing from the tile. Troy cannot hear the counts (In line, Flagged, To sign) or the status text.

## Acceptance Criteria

- [ ] The tile view is an accessibility element whose label and value give the displayed state, for example `In line 3, Flagged 0, To sign 1`, `All clear`, `No post office` or `Can't read the post office`.
- [ ] The value updates when the display state changes.
- [ ] A unit test checks the text produced for each display state, and no visible UI changes.

## Tasks

- [ ] Add a pure function in `DeskTileCore` that turns a `DisplayState` into the accessibility text, with tests.
- [ ] Set the view's accessibility role, label and value from it whenever the state changes.

## Technical Notes

Keep `99+` capping consistent with the drawn counts. No mail content on the tile.

## Blockers

None.

---

*Created: 2026-12-07*
