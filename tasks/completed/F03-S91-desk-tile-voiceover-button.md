---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-07
priority: should-have
---

# F03-S91: VoiceOver treats the desk tile as a button and reads the window footer

**Feature:** F03 - Parking Lot
**Captured from:** factory job 120-f09-s03-the-tile (#331, PR #345), round-1/review-ux.md Notes ("The tile has no accessibility role or label, and no keyboard way to open the window"), checked against `apps/desk-tile/Sources/desk-tile/TileView.swift` on origin/main
**Priority:** Should-Have

## Summary

Since F09-S03 a click on the desk tile opens the post office window, but `TileView` still reports its accessibility role as `.staticText`, so VoiceOver announces it as plain text and offers no way to press it. The footer line (`Window stopped`, `Window running elsewhere`) is drawn but is not part of the accessibility value, so a VoiceOver user cannot hear it either. The tile should present itself as a button that opens the window, with the footer included in what it reads.

## Acceptance Criteria

- [ ] `TileView` reports the accessibility role `.button` and answers the accessibility press action by calling the same `onClick` a mouse click calls.
- [ ] The accessibility value includes the footer text when there is one, for example `In line 3, Flagged 0, To sign 1. Window stopped`.
- [ ] A pure function in `DeskTileCore` builds that text, with unit tests for each footer and for no footer.
- [ ] The press action does nothing in the states where a click does nothing (`starting`, `stopped`).

## Tasks

- [ ] Extend `DisplayState.accessibilityText` (or add a sibling) to take the footer.
- [ ] Set role `.button` and implement `accessibilityPerformPress()` in `TileView.swift`.
- [ ] Update the accessibility value when the footer changes.
- [ ] Add tests in `apps/desk-tile/Tests/DeskTileCoreTests/`.

## Technical Notes

Swift tests run through `tests/test_desk_tile.py` on macOS. The press must reuse the controller's existing click path so it can never open a keyed link from a child that is not serving.

## Blockers

None.

---

*Created: 2026-12-07*
