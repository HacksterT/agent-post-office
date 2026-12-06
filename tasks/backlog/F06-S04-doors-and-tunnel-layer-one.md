---
type: story
feature: F06
status: draft
created: 2026-12-05
priority: high
---

# F06-S04: Doors per box and tunnel layer 1

**Feature:** F06 — Postmaster (v2)
**Priority:** Must-Have

## Summary

Give every box a door, `internal` or `tunnel`, set only by Troy. Bind credentials to their door, and run the deterministic tunnel rules (recipients, kinds, files, rate) on every letter from a tunnel box. A letter that breaks a recipient, kind or file rule is refused; one over the rate is held (S05 adds the hold).

## Context

Read "Two doors, two policies" and "Layer 1 for the tunnel door" in `docs/design.md`. The tunnel listener itself is Phase 2; this story adds a second listener mode, `postoffice serve --door tunnel`, so the rules can be built and tested now.

## Scope

- `boxes.door` column, default `internal`. `postoffice admin set-door <box> internal|tunnel` and `allow-recipient` / `disallow-recipient <box> <recipient>`; each writes an audit row. Window admin shows the door read-only.
- `serve --door tunnel|internal` (default internal). A credential whose box's door differs from the listener's gets 401 and an `auth_fail` row with `door`.
- Tunnel sends: recipients must be in the box's allowed list; kind `note` or `task`; file parts `text/*` or `application/json`. Refusals are tool errors with fixed text and a `send_rejected` row.
- Rate: count tunnel sends per box per rolling hour; the limit is 30 (config). Over it, the letter is marked for hold (S05).

## Out of Scope

Holds and their release (S05). The Cloudflare tunnel (Phase 2). Outbound screening (open decision).

## Acceptance Criteria

- [ ] A tunnel-door token on an internal listener gets 401, and the reverse.
- [ ] A tunnel box sending to a box outside its list, an `admin` kind, or an `application/zip` file is refused and audited.
- [ ] Internal boxes are unaffected by every rule here.
- [ ] `set-door` and the allow-list commands audit and refuse unknown boxes.

## Test Plan

Automated, two servers on random ports with one temporary home. Manual on the Mac: none.

## Tasks

- [ ] Migration and admin commands.
- [ ] Listener door and credential binding.
- [ ] Recipient, kind and file rules.
- [ ] Rate counter.
- [ ] Window admin column; tests; `AGENTS.md`.

## Files Likely Touched

`src/postoffice/db.py`, `src/postoffice/admin.py`, `src/postoffice/cli.py`, `src/postoffice/server.py`, `src/postoffice/mail.py`, `src/postoffice/window.py`, tests, `AGENTS.md`.

## Technical Notes

Keep the door check in the auth middleware, before any tool runs.

## Blockers

F06-S01.
