---
type: story
feature: F06
status: completed
created: 2026-12-05
priority: high
---

# F06-S05: Troy's release PIN

**Feature:** F06: Postmaster (v2)
**Priority:** Must-Have

## Summary

Give Troy a 4-digit PIN that only he knows, set from the terminal, stored only as a salted hash, and checked with a lockout. S06 requires it to release a Certified letter, so no agent can release held mail through the window or the CLI.

## Context

Read "The PIN" under "Postmaster (v2)" in `docs/design.md`. Local agents run unsandboxed as Troy and can run `postoffice admin` themselves, so the PIN must be typed by a person, not passed in an argument or an environment variable.

## Scope

- `settings` table (`key`, `value`) and migration.
- `postoffice admin set-pin`: reads the PIN twice with `getpass` from the controlling terminal (`/dev/tty`); refuses with a fixed message when there is no terminal. The PIN must be exactly 4 ASCII digits. When a PIN exists, it first asks for the current one and counts a wrong answer as a failure. Stores `scrypt` (n=2^14, r=8, p=1, 16-byte random salt) as `pin_hash`. Writes `pin_set`.
- `pin.verify(conn, pin) -> bool` in `src/postoffice/pin.py`: constant-time compare; 5 failures in a row set `pin_locked_until` to now + 15 minutes, during which every check fails without hashing; a success resets the count. Each failure writes `pin_fail`; a lockout writes `pin_lockout` and raises an alert (S03's `raise_alert`, `pin_lockout`).
- No PIN set: every release is refused with `Set a release PIN first: postoffice admin set-pin`.
- The PIN, its hash and the salt never appear in a log, an audit row, an error or any API response.
- `postoffice admin pin-status` prints `set` or `not set`, and `locked until <time>` when locked.

## Out of Scope

Releasing mail (S06). Entering the PIN anywhere but a terminal or the window (S06). Recovering a forgotten PIN: Troy deletes the `pin_hash` row with `sqlite3` and sets a new one; document that in `docs/setup.md`.

## Acceptance Criteria

- [ ] `set-pin` with no terminal is refused and stores nothing.
- [ ] A PIN that is not 4 digits, or two entries that differ, stores nothing.
- [ ] Changing the PIN needs the current one.
- [ ] `verify` accepts the right PIN, and after 5 wrong ones refuses even the right PIN for 15 minutes (clock injected in tests).
- [ ] `pin_fail` and `pin_lockout` rows are written; the lockout raises one alert.
- [ ] A grep test shows no PIN value or hash in any audit `detail`.

## Test Plan

Automated with a temporary home, an injected clock and a patched `getpass`. Manual on the Mac: Troy runs `postoffice admin set-pin`.

## Tasks

- [ ] Migration.
- [ ] `pin.py` hash, verify, lockout.
- [ ] `set-pin` and `pin-status`.
- [ ] Lockout alert.
- [ ] Tests; `AGENTS.md`; `docs/setup.md`.

## Files Likely Touched

`src/postoffice/pin.py` (new), `src/postoffice/db.py`, `src/postoffice/admin.py`, `src/postoffice/cli.py`, `src/postoffice/alerts.py`, tests, `AGENTS.md`, `docs/setup.md`.

## Technical Notes

`hashlib.scrypt` is in the standard library. Use `hmac.compare_digest`. A 4-digit PIN is weak against an offline attack on the store; the design says so, and this story does not try to fix it.

## Blockers

F06-S03 (for the lockout alert).
