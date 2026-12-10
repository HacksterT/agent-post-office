---
type: parking-lot-item
feature: F03
status: draft
created: 2026-12-09
priority: should-have
---

# F03-S94: Make the desk tile's quit button reachable by VoiceOver

**Feature:** F03 — Parking Lot
**Captured from:** factory job 127-desk-tile-a-to (#361, PR from branch factory/127-desk-tile-a-to), round-2/review-ui.md Notes and decision.md
**Priority:** Should-Have

## Summary

The desk tile is one accessibility element with the button role, and
`TileView.accessibilityChildren()` returns the `Quit desk tile` element as its
child. AppKit generally does not expose the children of an element that is itself
an accessibility element, so VoiceOver may never reach the × as its own button.
The issue required two buttons for VoiceOver: `Post office` and `Quit desk tile`.
Unit tests cannot show this; it needs a check against the real tile, and a fix if
the child is not reached.

## Acceptance Criteria

- [ ] With VoiceOver on and the tile running, VoiceOver can focus a button labelled `Quit desk tile` and pressing it quits the tile and its window child.
- [ ] VoiceOver still reads one button labelled `Post office` whose value is the state text, and pressing it opens what a click opens.
- [ ] A Swift test or documented manual check in `docs/setup.md` or the tile's tests records how the two elements are exposed (for example the tile as a group with two button children).

## Tasks

- [ ] Inspect the tile's accessibility tree (Accessibility Inspector or `AXUIElement` dump) and confirm whether the × is exposed.
- [ ] If not, restructure so the tile is a group (or siblings) holding the `Post office` button and the `Quit desk tile` button, keeping both labels and values.
- [ ] Update the Desk tile section of AGENTS.md if the element structure it describes changes.

## Technical Notes

`apps/desk-tile/Sources/desk-tile/TileView.swift`: `isAccessibilityElement()` and `accessibilityChildren()`. Keep the existing label and value text exactly.

## Blockers

None.

---

*Created: 2026-12-09*
