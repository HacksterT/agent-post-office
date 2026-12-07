---
type: story
feature: F08
status: completed
created: 2026-12-06
priority: must-have
---

# F08-S02: Open counter toggle in the window

**Feature:** F08 - Open counter
**Priority:** Must-Have

## Summary

Give Troy a toggle on the window's plate to open the counter with his PIN for 60 minutes and to
close it early, and show plainly, the whole time, that it is open and until when. While open,
tunnel mail is delivered without waiting on the postmaster (F08-S01), so the window must make
that state impossible to miss.

## Context

Read AGENTS.md's Window section first; every rule there (session cookie, the `/api/send` guard of
`X-Window-CSRF`, exact `Origin` and JSON `Content-Type`, the admin body checks and their order,
text set with `textContent`, no `alert()`, `confirm()` or `prompt()`) holds.

F08-S01 added `src/postoffice/counter.py`: `open_until(conn)` (the end time while open, else
None), `open_counter(conn, pin_text, *, via=None)` (PIN-gated, raises `pin.NOT_SET` as
`Refused`, `admin.WrongPin` or `admin.PinLocked`; returns the end time) and
`close_counter(conn, *, via=None)` (no PIN; true when it was open). It also added `postoffice
admin open-counter`, `close-counter` and `counter-status`.

The window (`src/postoffice/window.py`, `src/postoffice/window/index.html`, `window.css`,
`window.js`) already has the pieces to copy: the plate pinned to the top with the `Certified <n>`
pill in a `role="status"` live region; the release dialog `Sign for this letter` with its 4-digit
PIN field (`type="password"`, `inputmode="numeric"`, `autocomplete="off"`, `maxlength="4"`,
`pattern="[0-9]{4}"`), the line `Your PIN is your signature.`, a message line, and a field cleared
on every close and answer; `POST /api/admin/certified/<id>/release` taking `{pin}` with its refusal
texts (`Wrong PIN.`, `The PIN is locked until <time>.`, `pin.NOT_SET`) and running off the event
loop; the admin helper that posts JSON with `X-Window-CSRF`; and the 5-second tick and 60-second
full refresh.

## Scope

- `GET /api/counter`: `{"open_until": <time> | null}`, read on the read-only connection, no audit
  row, behind the session cookie.
- `POST /api/admin/counter/open` taking `{pin}`, and `POST /api/admin/counter/close` taking a JSON
  object body (`{}`), both through the admin guard and body checks in the same order as the
  release route, writing `counter_open` / `counter_close` with ` via=window`.
- A plate control: when closed, a button `Open counter` that opens a PIN dialog; when open, a
  status pill `Open until <local time>` with the minutes left, in a colour unlike the Certified
  green, and a `Close counter` button.
- The attention strip shows `Counter open` as its first item while open.

## Out of Scope

- Any server rule about holds (F08-S01).
- Releasing Certified letters, or showing which letters went through while open.
- Durations other than 60 minutes.

## Acceptance Criteria

- [ ] `GET /api/counter` returns `{"open_until": null}` when closed or expired and the end time
      when open; 401 without the session cookie.
- [ ] `POST /api/admin/counter/open`: 401 without the cookie, 403 `Refused.` failing the guard,
      413 over 16384 bytes, 400 `{"error": "pin must be a string."}` for a missing or non-string
      `pin` without touching the store or the PIN count; then 200 `{"open_until"}` with the right
      PIN, or 400 `{"error"}` with `Wrong PIN.`, `The PIN is locked until <time>.` or
      `pin.NOT_SET`. The PIN never appears in a response, audit row or log.
- [ ] `POST /api/admin/counter/close`: same guard order; 200 `{"closed": true}` when it was open,
      `{"closed": false}` when it was not; audit `counter_close` detail `via=window` only when it
      was open.
- [ ] The open dialog is headed `Open the counter for 60 minutes`, says `Tunnel mail will be
      delivered before the postmaster reads it.`, has the same PIN field rules and
      `Your PIN is your signature.`, and Cancel or Escape sends nothing. A refusal shows the
      API's text in its message line; success closes it and shows the open pill at once.
- [ ] While open the plate shows `Open until <time>` and the minutes left, updated on the 5-second
      tick, inside a `role="status"` region, plus `Close counter`; at expiry the next tick shows
      `Open counter` again without a reload.
- [ ] The attention strip lists `Counter open` first while open, and `Nothing needs you.` is not
      shown while it is.
- [ ] Keyboard: the toggle, dialog and Close button are reachable and the focus ring follows the
      window's rules (`--paper` on wood, ink on paper and brass).
- [ ] The control and pill are hidden on `/admin`, like the Certified pill.

## Test Plan

### Automated

Command: `bash factory/checks.sh`.

- [ ] Route tests in the window test module for each status code and refusal above, the audit
      rows and their `via=window`, and that the PIN appears in no response or audit detail.
- [ ] Static checks in the existing window asset tests: the dialog's PIN field attributes, the
      heading and warning texts, the `role="status"` region and no `alert(`, `confirm(` or
      `prompt(` in `window.js`.

### Manual (Troy's Mac)

- [ ] Open the counter in the window with the PIN, see the pill and the attention item, send from
      a claude.ai chat and see it land at once, close the counter.

## Tasks

### Backend
- [ ] `window.py`: `GET /api/counter`, `POST /api/admin/counter/open` and `/close` (PIN check off
      the event loop, as release does)

### Frontend
- [ ] `index.html`: plate control, open dialog
- [ ] `window.js`: load the counter state on start, on each tick and after open or close;
      attention item; dialog handling through the admin helper
- [ ] `window.css`: the open pill's colour and the control's states
- [ ] AGENTS.md Window section

### Branch and pull request
- [ ] Branch `cursor/f08-s02-open-counter-window` from `main` after F08-S01 is merged; one PR
      titled `F08-S02: Open counter toggle in the window`

## PR checklist

- [ ] Each acceptance criterion mapped to its test or marked manual
- [ ] How to verify: `bash factory/checks.sh` passes
- [ ] Screenshots of the plate closed, the open dialog, and the plate open
- [ ] Mac follow-up: the manual check above

## Files likely touched

- `src/postoffice/window.py`
- `src/postoffice/window/index.html`, `window.js`, `window.css`
- the window's route and asset tests
- `AGENTS.md`

## Technical Notes

The tick reads `/api/counter` (read-only, no audit row) so the pill can run on the 5-second tick
without filling the audit log. The pill uses its own colour so an open counter never reads as a
Certified count.

## Blockers

F08-S01 must be merged first.

---

*Created: 2026-12-06*
