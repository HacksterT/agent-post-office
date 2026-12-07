---
type: story
feature: F09
status: completed
created: 2026-12-06
priority: must-have
---

# F09-S02: The desk tile app shows the counts

**Feature:** F09 - Desk tile
**Priority:** Must-Have

## Summary

Build the desk tile: a small native macOS app that puts one square, the size of a small (2x2)
desktop widget, on the desktop and shows what waits on Troy: letters in his line, flags to review
and Certified letters to sign. It reads the counts from `postoffice glance` (F09-S01) whenever the
data home changes, with no timer polling. Opening the window on a click is F09-S03.

## Context

This Mac has Swift 6 and the Command Line Tools but not Xcode, so this is a SwiftPM package that
builds with `swift build`, not a WidgetKit extension (which needs Xcode and signing). It lives in
this repository under `apps/desk-tile/`; nothing else in the repository is Swift.

`postoffice glance` (F09-S01) prints `{"in_line": <n>, "flagged": <n>, "to_sign": <n>}` and exits
0, or prints `postoffice: no post office store at <home>` on stderr and exits 1. It reads the store
read-only and needs no token. The data home is `$POSTOFFICE_HOME`, else `~/PostOffice`; the store
is `postoffice.db` there, in WAL mode, so every write touches `postoffice.db-wal`. The
`postoffice` command is installed at `~/.local/bin/postoffice`.

The design's non-goals rule out scheduled polling, so the tile reacts to file-system events on
the data home rather than a timer. The window's look (`src/postoffice/window/window.css`) is
brass and wood with a condensed sans for signs (`"Avenir Next Condensed", "Helvetica Neue",
"Arial Narrow"`) and `--stamp-red` lights for things waiting; the tile follows it.

## Scope

- `apps/desk-tile/`: a SwiftPM package with a library target (count parsing, display state,
  formatting) and an executable target `desk-tile` (AppKit).
- The tile: a borderless, non-activating window of 158 by 158 points with rounded corners,
  at desktop level beneath normal windows, on every Space, with no Dock icon or menu bar
  (`.accessory` activation policy). Three rows: `In line`, `Flagged`, `To sign`, each with its
  count and a red light when above zero; `All clear` in place of the rows when all three are 0.
- Updates: watch the data home for changes (FSEvents or a `DispatchSource` on the folder and the
  WAL file), debounce 1 second, then run `postoffice glance` and redraw. Also refresh at launch
  and on wake from sleep. No timer-driven refresh.
- Errors shown on the tile, never as dialogs: `No post office` when glance exits 1 for a missing
  store, `Can't read the post office` for any other failure. Last good counts are not shown as
  current after a failure.
- Drag to move; the position is saved and restored across launches.
- `postoffice` path: `$POSTOFFICE_BIN`, else `~/.local/bin/postoffice`. The data home follows
  `$POSTOFFICE_HOME` like the CLI.
- `factory/checks.sh` builds the package and runs its tests when `uname` is `Darwin` and `swift`
  is on the PATH, and skips that step with one line otherwise (CI runs on Linux).
- AGENTS.md: a short Desk tile section.

## Out of Scope

- Starting the window or opening it on a click, the LaunchAgent and the install script (F09-S03).
- Any mail content on the tile: counts only.
- WidgetKit, a menu bar item, notifications or sound.
- Any change to the Python package.

## Acceptance Criteria

- [ ] `swift build -c release` in `apps/desk-tile/` succeeds with the Command Line Tools only.
- [ ] The library parses glance's JSON into the three counts and rejects anything else (missing
      key, extra key, negative or non-integer value) as a failure.
- [ ] Display state: all zero gives `All clear`; any count above zero shows the three rows with a
      light on each nonzero row; exit 1 with the no-store text gives `No post office`; any other
      failure gives `Can't read the post office`.
- [ ] Counts over 99 show as `99+`.
- [ ] A change in the data home redraws the tile within about 2 seconds; a burst of writes runs
      glance at most once per second.
- [ ] Nothing refreshes on a timer: with the store idle, glance is not run.
- [ ] The tile has no Dock icon, takes no focus when shown, sits below normal windows and stays
      put when switching Spaces; its position survives a restart.
- [ ] The tile shows nothing but the three labels, their counts and the status texts above.
- [ ] `bash factory/checks.sh` runs the Swift build and tests on this Mac and skips them on Linux.

## Test Plan

### Automated

Command: `bash factory/checks.sh` (and `swift test` in `apps/desk-tile/`).

- [ ] Library tests: JSON parsing, each display state, `99+`, and the debounce (driven by an
      injected clock and event source, not real time).
- [ ] If XCTest or Swift Testing is unavailable with the Command Line Tools, put the same cases
      in a `desk-tile-selftest` executable target that exits non-zero on failure, and have
      `checks.sh` run that instead. Say which in the PR.

### Manual (Troy's Mac)

- [ ] Run the tile against the real data home: it shows the window's counts; send a letter to
      `troy` from an agent and watch `In line` go up within a couple of seconds; drag it, quit,
      relaunch, and it comes back in the same place.

## Tasks

### App
- [ ] SwiftPM package with library and executable targets
- [ ] Glance runner and JSON parsing, display state and formatting in the library
- [ ] Data-home watcher with a 1-second debounce, plus launch and wake refresh
- [ ] The tile window (level, Spaces, no Dock icon, drag, saved position) and its drawing
- [ ] `factory/checks.sh` Darwin-only build and test step
- [ ] AGENTS.md Desk tile section

### Branch and pull request
- [ ] Branch `cursor/f09-s02-desk-tile-counts` from `main` after F09-S01 is merged; one PR titled
      `F09-S02: The desk tile app shows the counts`

## PR checklist

- [ ] Each acceptance criterion mapped to its test or marked manual
- [ ] How to verify: `bash factory/checks.sh`; `swift run desk-tile` in `apps/desk-tile/`
- [ ] A screenshot of the tile in the all-clear and the waiting states (`screencapture`)
- [ ] Mac follow-up: the manual check above

## Files likely touched

- `apps/desk-tile/Package.swift`, `apps/desk-tile/Sources/...`, `apps/desk-tile/Tests/...`
- `factory/checks.sh`
- `AGENTS.md`
- `.gitignore` (`apps/desk-tile/.build/`)

## Technical Notes

Running glance per change keeps the tile out of SQLite: one source of truth for the counts, the
same one the window uses. Watching the data home is event-driven, which keeps the design's
no-polling rule. A plain AppKit app avoids Xcode, signing and WidgetKit's refresh budget.

## Blockers

F09-S01 must be merged first.

---

*Created: 2026-12-06*
