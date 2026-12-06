---
type: story
feature: F06
status: draft
created: 2026-12-05
priority: high
---

# F06-S05: Certified mail: hold, then release or reject from the window

**Feature:** F06 — Postmaster (v2)
**Priority:** Must-Have

## Summary

Screen tunnel mail before delivery. A clear letter is delivered at once. A flagged, unscreened or over-rate letter is held: stored, but invisible to every recipient until Troy releases it from the window's Held tray or the CLI. Reject means it is never delivered.

## Context

Read "Tunnel mail is certified mail" and "Data model additions" in `docs/design.md`. S01 gives `screen`, S04 gives doors and the rate mark.

## Scope

- A tunnel `send` screens synchronously (20 s deadline) before commit; `clear` delivers as today; anything else commits with `screenings.status='held'` and returns the `message_id` with `held: true`.
- Held letters are excluded from `check_box`, `read`, `get_thread`, `/events` replay and push, and the SessionStart hook, by one shared filter.
- `postoffice admin held`, `release <message_id>`, `reject <message_id>`; window `GET /api/admin/held`, `POST /api/admin/held/<id>/release` and `/reject` behind the admin guard, with an in-page confirm. Release sets `released`, then the normal push runs. Each writes an audit row with `via=window` where it applies.
- A held alert row (`postmaster_alert`, `held`) feeds S03.
- The postmaster has no code path to release.

## Out of Scope

Outbound screening of mail to tunnel boxes (open decision). Editing a held letter.

## Acceptance Criteria

- [ ] A flagged tunnel letter is invisible to its recipient across every read path and push until released, then appears and is pushed once.
- [ ] A rejected letter never appears.
- [ ] Model down: tunnel mail is held, internal mail is not.
- [ ] Release and reject need the admin guard and confirm, and audit.
- [ ] A grep test shows only the admin functions set `released` or `rejected`.

## Test Plan

Automated with the stub model, a tunnel-door server and a temporary home. The builder screenshots the Held tray. Manual on the Mac: none until Phase 2.

## Tasks

- [ ] Synchronous screen on tunnel send.
- [ ] Shared held filter on every read path and push.
- [ ] CLI held, release, reject.
- [ ] Window API and Held tray.
- [ ] Tests; `AGENTS.md`.

## Files Likely Touched

`src/postoffice/mail.py`, `src/postoffice/server.py`, `src/postoffice/events.py`, `src/postoffice/hook.py`, `src/postoffice/admin.py`, `src/postoffice/cli.py`, `src/postoffice/window.py`, `src/postoffice/window/*`, tests, `AGENTS.md`.

## Technical Notes

Put the held filter in one SQL fragment used by every recipient query, and test each read path against it, so a later read path can't forget it.

## Blockers

F06-S01, F06-S04.
