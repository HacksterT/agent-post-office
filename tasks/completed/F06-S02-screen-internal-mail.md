---
type: story
feature: F06
status: completed
created: 2026-12-05
priority: high
---

# F06-S02: Screen internal mail after delivery and mark flags in the window

**Feature:** F06: Postmaster (v2)
**Priority:** Must-Have

## Summary

After `send` commits an internal letter, queue it for the postmaster and screen it in the background. Delivery and push never wait for the model. A flag marks the envelope in the window and writes an alert row; if the postmaster is off or down, the letter is recorded as unscreened and nothing else changes.

## Context

Read "Postmaster (v2)" in `docs/design.md` and F06-S01's `postmaster.screen`. `send` lives in `src/postoffice/mail.py` and the server in `server.py`; the window reads on a read-only connection.

## Scope

- On commit of a `send`, insert `screenings(status='queued')`. A single background worker in `postoffice serve` screens queued rows oldest first, one at a time.
- On start, queued rows left from a previous run are screened.
- `flagged` writes `postmaster_alert` (headers only). `unscreened` is recorded and not retried.
- With `$POSTOFFICE_POSTMASTER_URL` unset, no rows are queued.
- Window: `/api/mail` and `/api/messages/<id>` include `screening` (`status`, `rules`); a flagged envelope carries a visible mark and its rule ids; the letter modal shows the reason as text. Unscreened letters carry a quieter mark.

## Out of Scope

Holds and tunnel boxes (S04, S05). Telegram (S03).

## Acceptance Criteria

- [ ] With a stub model that sleeps 15 s, `send` returns and the `/events` push fires before the verdict exists.
- [ ] A flagged letter shows its mark and rule ids in the window, and `postmaster_alert` is written once.
- [ ] With the model down, the letter is delivered and marked unscreened.
- [ ] Restarting the server screens leftover queued rows.
- [ ] Recipients' `check_box`, `read` and `/events` results are unchanged by screening.

## Test Plan

Automated with the stub model and a temporary home; a static test for the window mark. The builder screenshots a flagged envelope. Manual on the Mac: Troy sends a letter that breaks R1 with real Gemma running.

## Tasks

- [ ] Queue on send commit.
- [ ] Background worker and restart catch-up.
- [ ] Alert audit row.
- [ ] Window API fields, envelope mark, modal reason.
- [ ] Tests; `AGENTS.md`.

## Files Likely Touched

`src/postoffice/mail.py`, `src/postoffice/server.py`, `src/postoffice/postmaster.py`, `src/postoffice/window.py`, `src/postoffice/window/*`, tests, `AGENTS.md`.

## Technical Notes

Run the worker as an asyncio task in the server's lifespan, calling the blocking screen in a thread with its own `db.connect`.

## Blockers

F06-S01.
