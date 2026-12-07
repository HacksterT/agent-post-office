---
type: story
feature: F09
status: completed
created: 2026-12-06
priority: must-have
---

# F09-S03: The tile runs the window and opens it on a click

**Feature:** F09 - Desk tile
**Priority:** Must-Have

## Summary

Make the desk tile the link to the post office window: the tile starts `postoffice window` as its
own child process, keeps the window's launch link in memory, and a click on the tile opens that
link in the default browser, already admitted. Add the install script and LaunchAgent so the tile
starts at login and stays up.

## Context

F09-S02 built the tile (`apps/desk-tile/`, SwiftPM, AppKit): a 2x2-sized desktop square showing
`In line`, `Flagged` and `To sign` from `postoffice glance`, updated on data-home changes.

The window (`postoffice window [--host H] [--port P]`, default `127.0.0.1:7312`) prints one line
at start, `Post office window: http://<host>:<port>/?key=<key>`. Opening that link admits the
browser: the key sets a session cookie and redirects to `/`. The key is valid for the life of the
window process and lives only in its memory; the window writes it to no file or log. The window
refuses to start without a store (`No post office store at <home>. ...`) and, like any server,
fails if its port is taken.

## Scope

- At launch the tile starts `postoffice window` (same binary lookup as S02: `$POSTOFFICE_BIN`,
  else `~/.local/bin/postoffice`) as a child process, reads stdout until the start-up line, and
  keeps the link in memory only: never on disk, in a log, in the tile's preferences or in a
  process argument.
- A click on the tile opens the link with `NSWorkspace.shared.open`, so the key never appears in
  a command line.
- When the window child exits, the tile restarts it with backoff (1 s doubling to 60 s) and shows
  `Window stopped` until it is back. When the tile quits, it stops its child.
- When the port is already in use (a window started by hand), the tile shows `Window running
  elsewhere` as a footer and a click opens `http://127.0.0.1:7312/` without a key.
- `scripts/install-desk-tile.sh`: builds the release binary, wraps it in `~/Applications/Desk
  Tile.app` with an `Info.plist` (`LSUIElement` true), writes the LaunchAgent
  `~/Library/LaunchAgents/postoffice-desk-tile.plist` (`RunAtLoad`, `KeepAlive`) and loads it with
  `launchctl bootstrap`, replacing an earlier one with `bootout` first. Safe to run again.
- `docs/setup.md`: a Desk tile section (install, what it shows, that it owns the window, how to
  remove it).

## Out of Scope

- Any change to the window or the Python package.
- Showing the F08 open counter.
- Signing or notarizing the app.

## Acceptance Criteria

- [ ] With the tile running and no other window, a click opens the window in the default browser,
      admitted (the counter shows, not the 401 page), with no terminal.
- [ ] The launch key is never written to disk, a log, `defaults` or any process's arguments
      (checked by grepping the tile's preferences, the LaunchAgent's logs and `ps` output during a
      click).
- [ ] Killing the window child brings it back within the backoff, with `Window stopped` shown
      meanwhile; quitting the tile leaves no window process behind.
- [ ] With port 7312 taken, the tile shows `Window running elsewhere` and a click opens the
      unkeyed URL.
- [ ] With no store, the tile shows `No post office` (from S02) and does not restart the window
      in a tight loop (backoff applies).
- [ ] `scripts/install-desk-tile.sh` installs, loads and, run twice, replaces cleanly; the tile is
      back after logging out and in.
- [ ] `bash factory/checks.sh` passes (the S02 Darwin-only Swift step includes the new code).

## Test Plan

### Automated

Command: `bash factory/checks.sh`.

- [ ] Library tests for parsing the start-up line (good line, IPv6 host, junk, a line with extra
      text), the backoff sequence, and the port-in-use and no-store outcomes, with the child
      process behind an injected interface.
- [ ] `shellcheck scripts/install-desk-tile.sh` if shellcheck is installed; otherwise `bash -n`.

### Manual (Troy's Mac)

- [ ] Run the install script, see the tile at login, click it and land in the window admitted;
      kill the window process and see the tile restart it; start a window by hand on 7312 first
      and see `Window running elsewhere`.

## Tasks

### App
- [ ] Window child: start, read the link, keep it in memory, restart with backoff, stop on quit
- [ ] Click handling with `NSWorkspace.shared.open`, and the unkeyed fallback
- [ ] `Window stopped` and `Window running elsewhere` footers
- [ ] `scripts/install-desk-tile.sh` with the app bundle and LaunchAgent
- [ ] `docs/setup.md` Desk tile section; AGENTS.md Desk tile section updated

### Branch and pull request
- [ ] Branch `cursor/f09-s03-desk-tile-opens-window` from `main` after F09-S02 is merged; one PR
      titled `F09-S03: The tile runs the window and opens it on a click`

## PR checklist

- [ ] Each acceptance criterion mapped to its test or marked manual
- [ ] How to verify: `bash factory/checks.sh`; `scripts/install-desk-tile.sh`
- [ ] A screenshot of the tile with each footer
- [ ] Mac follow-up: the manual check above

## Files likely touched

- `apps/desk-tile/Sources/...`, `apps/desk-tile/Tests/...`
- `scripts/install-desk-tile.sh`
- `docs/setup.md`, `AGENTS.md`

## Technical Notes

Owning the window is what lets a click admit the browser without the key ever leaving memory.
The tradeoff is that a hand-started window on 7312 and the tile's own can't both run; the tile
detects that and degrades to the unkeyed URL rather than fighting for the port. A same-user
process could already start its own window and get a key, so holding the key in the tile adds
no new exposure.

## Blockers

F09-S02 must be merged first.

---

*Created: 2026-12-06*
