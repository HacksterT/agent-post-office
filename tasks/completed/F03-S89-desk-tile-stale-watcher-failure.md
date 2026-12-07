---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-07
priority: should-have
---

# F03-S89: Desk tile clears a stale watcher failure on wake

**Feature:** F03 - Parking Lot
**Captured from:** factory job 119-f09-s02-the-desk (#330, PR #337), round-1/review-code.md Notes and decision.md Notes
**Priority:** Should-Have

## Summary

In `apps/desk-tile/Sources/desk-tile/TileController.swift`, `startWatching()` sets `watcherFailed` only after it has found the data home. When a later wake finds the data home missing, it returns early and leaves `watcherFailed = true` from an earlier failed start. `show(_:)` then replaces every glance outcome with `Can't read the post office`, so the tile hides good counts until relaunch.

## Acceptance Criteria

- [ ] After a failed watcher start, a wake that finds the data home missing or the watcher running again no longer leaves the tile showing `Can't read the post office` over a good glance result.
- [ ] A test or documented manual check covers the sequence: watcher failure, then wake.

## Tasks

- [ ] Reset `watcherFailed` at the top of `startWatching()` (or on the early-return path) so it reflects only the latest start attempt.
- [ ] Cover the change with a test where the logic can be exercised (extract it into `DeskTileCore` if needed).

## Technical Notes

Keep the story's rule that a real watcher failure shows on the tile. No timers.

## Blockers

None.

---

*Created: 2026-12-07*
