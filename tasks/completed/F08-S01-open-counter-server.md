---
type: story
feature: F08
status: completed
created: 2026-12-06
priority: must-have
---

# F08-S01: Open counter in the store, the server and the CLI

**Feature:** F08 - Open counter
**Priority:** Must-Have

## Summary

Add the open counter: with Troy's release PIN he opens it for 60 minutes, and while it is open a
send from or to a tunnel box is not held for screening before delivery. It is delivered, pushed
and queued for screening after delivery, exactly like internal mail. The tunnel door's layer 1
rules and its volume limit still apply. This story adds the state, the server rule and the
`postoffice admin` commands; the window toggle is F08-S02.

## Context

Read AGENTS.md first, above all Dev server (tunnel rules, held sends), Release PIN and
Postmaster. Today:

- `screener.held(conn, message_id)` (`src/postoffice/screener.py`) decides a hold: true when the
  sender's or any recipient's door is `tunnel`, except that a letter from `troy` (`OWNER`) is
  never held. The `send` tool in `src/postoffice/server.py` calls it in the send's transaction,
  after `mail.over_limit` (which returns the hour and day counts when a tunnel sender is over
  `TUNNEL_HOUR_LIMIT` 20 or `TUNNEL_DAY_LIMIT` 100). A held letter goes through
  `screener.hold(conn, message_id, over_limit)`, which makes it Certified at once when over the
  limit, and otherwise is screened by `screener.screen_held_async` before `send` returns. A
  letter that is not held is queued with `postmaster.queue` and its events published after the
  commit.
- The release PIN lives in the `settings` table (`pin.py`). `admin.release_certified` shows the
  pattern for a PIN-gated action: `pin.status(conn).is_set` or `Refused(pin.NOT_SET)`, then
  `pin.verify` (which commits its own failure count and lockout, so the connection must have no
  transaction open), raising `WrongPin` or `PinLocked(locked_until)`. The CLI's `release` reads
  the PIN with `getpass` from the terminal only and refuses without one.
- Times are stored as `db.utc_now()` strings. Every admin command writes one audit row through
  `audit.record`.

## Scope

- New module `src/postoffice/counter.py`: the setting `counter_open_until` in `settings`,
  `OPEN_MINUTES = 60`, and `open_until(conn, *, clock=None) -> str | None` (the stored time only
  while it is later than now, else None), `open_counter(conn, pin_text, *, via=None, clock=None)
  -> str` and `close_counter(conn, *, via=None) -> bool`.
- `screener.held` returns false while the counter is open, read in the caller's transaction.
- The `send` tool still holds an over-limit letter while the counter is open: when `mail.over_limit`
  returns counts, the letter is held and Certified at once as today, whatever the counter says.
- CLI: `postoffice admin open-counter`, `close-counter` and `counter-status`.
- AGENTS.md (Admin, Dev server's held-send paragraph, Release PIN) and `docs/setup.md` (one short
  subsection beside "Release or reject Certified letters") describe it.

## Out of Scope

- The window (F08-S02).
- Any MCP tool, response field or header that shows the counter to an agent.
- Releasing letters that are already Certified, or changing layer 1 rules or `put_file` limits.
- A new alert event.

## Acceptance Criteria

- [ ] `open_counter` refuses in this order and writes nothing but the PIN's own count: no PIN set
      (`Refused(pin.NOT_SET)`), a wrong PIN (`WrongPin`, the failure committed), entry locked
      (`PinLocked`, the fifth wrong PIN included). With the right PIN it stores now plus 60
      minutes as `counter_open_until`, writes one audit row `counter_open` with no box and detail
      `until=<time>` (plus ` via=<via>` when given) in one transaction, and returns the time.
- [ ] Opening while already open moves the end to now plus 60 minutes, with a new `counter_open`
      row.
- [ ] `close_counter` deletes the setting and writes `counter_close` (detail empty, or
      `via=<via>`) and returns true when the counter was open; when it was closed (never opened,
      or expired) it writes nothing and returns false. It needs no PIN.
- [ ] `open_until` is None once the stored time has passed; nothing runs to close the counter,
      and an expired row may stay in `settings` until the next open or close.
- [ ] While open, a `send` from a tunnel box, or to one, that is under the volume limits is
      delivered, pushed on `/events` and queued for screening after delivery (when the postmaster
      is on), and returns the usual result with no `certified` key; no `certified` screenings row
      is written for it.
- [ ] While open, a tunnel box's letter over the hour or day limit is still Certified at once,
      with its `tunnel_over_limit` and `postmaster_certified` rows and the certified alert, and
      returns `certified: true`.
- [ ] While open, layer 1 still refuses: a recipient not allowed, an `admin` kind, text over
      32768 bytes, a disallowed file type or size, and the `put_file` hour and day limits.
- [ ] Letters already Certified when the counter opens stay Certified.
- [ ] After the counter closes or expires, holds work exactly as before.
- [ ] `postoffice admin open-counter` reads the PIN with `getpass` from the terminal only, refused
      like `release` without one (`open-counter needs a terminal: run postoffice admin
      open-counter yourself in a terminal`, `no PIN entered`), prints `counter open until
      <time>`, and prints `postoffice: <text>` with exit 1 for each refusal above (`wrong PIN`,
      the lock text, `pin.NOT_SET`). `close-counter` prints `counter closed` or `counter was not
      open` (exit 0 both). `counter-status` prints `open until <time>` or `closed` and writes no
      audit row.
- [ ] No MCP tool result, header or `/events` event says whether the counter is open.

## Test Plan

### Automated

Tests use the temporary data home from `tests/conftest.py` and an injected clock for time.
Command: `bash factory/checks.sh` (ruff, ruff format, mypy strict, pytest).

- [ ] `tests/test_counter.py`: the open refusals in order and their PIN counts; open, reopen and
      close with their audit rows; expiry through the clock; `open_until` after expiry.
- [ ] Server tests (beside the existing held-send tests): a tunnel send while open is delivered
      and pushed with no hold and is queued; an over-limit send while open is Certified; a
      closed or expired counter holds as before; a Certified letter stays Certified after opening.
- [ ] Layer 1 refusals while open (one test per rule is enough where a shared helper covers it).
- [ ] CLI tests for the three commands, including the no-terminal refusal.
- [ ] A test that `whoami`, `check_box` and `send` results carry nothing about the counter.

### Manual (Troy's Mac)

- [ ] On the live store: `postoffice admin open-counter`, then a send from a claude.ai chat
      arrives at once; `postoffice admin close-counter`, and the next one is screened before
      delivery again.

## Tasks

### Backend
- [ ] `src/postoffice/counter.py` with `OPEN_MINUTES`, `open_until`, `open_counter`, `close_counter`
- [ ] `screener.held` returns false while `counter.open_until(conn)` is set
- [ ] `server.py` `send`: hold a letter when `counts is not None` even if `held` is false
- [ ] `cli.py`: `open-counter`, `close-counter`, `counter-status`
- [ ] AGENTS.md and `docs/setup.md`

### Branch and pull request
- [ ] Branch `cursor/f08-s01-open-counter-server` from `main`; one PR titled `F08-S01: Open counter in the store, the server and the CLI`

## PR checklist

- [ ] Each acceptance criterion mapped to its test
- [ ] How to verify: `bash factory/checks.sh` passes
- [ ] Mac follow-up: the manual check above

## Files likely touched

- `src/postoffice/counter.py` - new
- `src/postoffice/screener.py` - `held`
- `src/postoffice/server.py` - over-limit hold while open
- `src/postoffice/cli.py` - three admin commands
- `tests/test_counter.py`, server and CLI tests
- `AGENTS.md`, `docs/setup.md`

## Technical Notes

The counter is one `settings` row, not a schema change, so no migration. Expiry is a comparison
at each send, so nothing must run at the 60-minute mark and a server restart can't leave it open
longer. The PIN check reuses `pin.verify`, so wrong PINs count toward the same lockout as
releases. Closing needs no PIN because it only makes the post office stricter.

## Blockers

None.

---

*Created: 2026-12-06*
