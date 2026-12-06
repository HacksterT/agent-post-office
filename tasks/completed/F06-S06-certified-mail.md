---
type: story
feature: F06
status: completed
created: 2026-12-05
priority: high
---

# F06-S06: Certified mail: hold before delivery, release with the PIN

**Feature:** F06: Postmaster (v2)
**Priority:** Must-Have

## Summary

Screen tunnel mail, and mail to tunnel boxes, before delivery. A clear letter is delivered at once. A flagged letter, one over the volume limits, or one the postmaster could not screen becomes Certified: stored, but invisible to every recipient until Troy releases it with his PIN in the window or the CLI. Reject means it is never delivered.

## Context

Read "Certified mail", "Tunnel mail can become Certified" and "Data model additions" in `docs/design.md`. S01 gives `screen`, S03 alerts, S04 doors and the `over_limit` mark, S05 the PIN.

## Scope

- A `send` from a tunnel box, or to any tunnel box, screens synchronously (60 s deadline) before delivery. `clear` delivers as today. `flagged`, `unscreened` or `over_limit` commits with `screenings.status='certified'`, raises a `certified` alert, and returns the `message_id` with `certified: true`.
- One shared SQL condition hides Certified (and rejected) letters from `check_box`, `read`, `get_thread`, `get_file` by message, `/events` replay and live push, and the SessionStart hook.
- CLI: `postoffice admin certified` lists them (id, sender, recipients, kind, repo, rules, reason); `release <message_id>` asks for the PIN on the terminal and refuses without one; `reject <message_id>` asks for confirmation.
- Window: a Certified tray on the counter (count on the plate, list of letters with their rules and reason as text); `GET /api/admin/certified`, `POST /api/admin/certified/<id>/release` with `{pin}`, and `POST /api/admin/certified/<id>/reject` with `{}`, behind the admin guard. Release opens an in-page dialog with a 4-digit PIN field (`inputmode="numeric"`, `autocomplete="off"`, cleared on close); a wrong PIN shows `Wrong PIN.` or the lockout time, never which digit. Reject opens a confirm.
- Release sets `released`, `decided_by='troy'`, writes `postmaster_release`, then the normal push runs once. Reject sets `rejected` and writes `postmaster_reject`.
- The postmaster module has no code path that sets `released` or `rejected`.

## Out of Scope

Editing a Certified letter. Releasing from Telegram. Releasing in bulk.

## Acceptance Criteria

- [ ] A flagged tunnel letter is invisible to its recipient across every read path and push until released with the right PIN, then appears and is pushed once.
- [ ] A letter from `claude_code` to `duet` that breaks R1 is Certified.
- [ ] A rejected letter never appears.
- [ ] Model down: tunnel mail is Certified; internal mail is not.
- [ ] A wrong PIN releases nothing and counts toward the lockout; release without a PIN set is refused.
- [ ] The window release needs the admin guard and the PIN; the PIN is not in any response or log.
- [ ] A grep test shows only the admin release and reject functions set `released` or `rejected`.
- [ ] A lockout caused by 5 wrong PINs through the window's release route runs a stub alert command (`$POSTOFFICE_ALERT_COMMAND`) once and writes exactly one `postmaster_alert` row with detail `event=pin_lockout rules=` (carried from F03-S69).

## Test Plan

Automated with the stub model, a tunnel-door server and a temporary home; one test per read path against the shared condition. The builder screenshots the Certified tray and the PIN dialog. Manual on the Mac: none until Phase 2.

## Tasks

- [ ] Synchronous screen on tunnel sends and sends to tunnel boxes.
- [ ] Shared Certified condition on every read path and push.
- [ ] CLI `certified`, `release`, `reject`.
- [ ] Window API, tray and PIN dialog.
- [ ] Tests; `AGENTS.md`; `docs/setup.md`.

## Files Likely Touched

`src/postoffice/mail.py`, `src/postoffice/server.py`, `src/postoffice/events.py`, `src/postoffice/hook.py`, `src/postoffice/admin.py`, `src/postoffice/cli.py`, `src/postoffice/window.py`, `src/postoffice/window/*`, tests, `AGENTS.md`, `docs/setup.md`.

## Technical Notes

Put the Certified condition in one SQL fragment used by every recipient query, and test each read path against it, so a later read path can't forget it. If this story runs over 10 tasks in practice, split the window tray into its own story.

## Blockers

F06-S01, F06-S03, F06-S04, F06-S05.
