---
type: parking-lot-item
feature: F03
status: draft
created: 2026-12-09
priority: should-have
---

# F03-S95: Harden the SIGUSR1 open request in window-start.sh and the tile

**Feature:** F03 — Parking Lot
**Captured from:** factory job 127-desk-tile-a-to (#361, PR from branch factory/127-desk-tile-a-to), round-2/review-security.md Notes and decision.md
**Priority:** Should-Have

## Summary

`scripts/window-start.sh` finds the running tile with `tile_pids`, which matches
any of the user's processes whose command line contains the installed tile
executable path, then sends each `SIGUSR1`. A process that merely has that path as
an argument (a `tail`, an editor) would be matched, and SIGUSR1's default action
ends it. Also, `main.swift` calls `signal(SIGUSR1, SIG_IGN)` only after other
start-up work, so a tile that `ps` lists just after launch could be killed by the
signal before the handler is installed. Both are narrow, same-user edges, but they
can kill the wrong process or the tile itself.

## Acceptance Criteria

- [ ] `tile_pids` matches only processes whose executable (first word of the command) is exactly the installed tile executable path; a test with a stand-in process that has the path only as an argument shows it is not signalled.
- [ ] `main.swift` ignores SIGUSR1 as its first statement, before any other start-up work, so a signal sent at any time after the process starts does not terminate it.
- [ ] The existing `window-start.sh` and `window-stop.sh` tests still pass.

## Tasks

- [ ] Tighten the match in `tile_pids` in `scripts/window-start.sh` (and the same lookup in `scripts/window-stop.sh` if shared).
- [ ] Move `signal(SIGUSR1, SIG_IGN)` to the top of `apps/desk-tile/Sources/desk-tile/main.swift`.
- [ ] Add a script test for the argument-only case.

## Technical Notes

Tests use a temporary `HOME` with stub processes; keep them from touching the real tile or the owner's window on 7312.

## Blockers

None.

---

*Created: 2026-12-09*
