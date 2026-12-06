---
type: story
feature: F05
status: completed
created: 2026-12-05
priority: high
---

# F05-S02: Deactivate and reactivate boxes from the CLI

**Feature:** F05 — Admin page in the post office window
**Priority:** Must-Have

## Summary

Boxes have an `active` column, and the server already treats an inactive box's tokens as invalid (401, and its `/events` streams end), but no command sets it. Add `postoffice admin deactivate-box <box_id>` and `reactivate-box <box_id>`, and a `boxes` command that lists every box with its status, so an agent can be cut off and restored without revoking and reissuing its tokens.

## Context

`src/postoffice/schema.sql` `boxes (box_id, display_name, card_json, notify_kind, notify_target, active)`. `auth.resolve_caller` and `auth.credential_live` require `b.active = 1`; `events.py` ends a stream when its credential stops being live; `mail.py` lists only active boxes to agents and refuses sends to inactive ones; the window shows one column per active box. `add_box` in `src/postoffice/cli.py` shows the handler pattern, and `main()` turns `Refused` into `postoffice: <text>` and exit 1.

## Scope

- `deactivate-box <box_id>`, `reactivate-box <box_id>`, `boxes` admin commands.
- One audit row each: `admin_deactivate_box`, `admin_reactivate_box` (detail `box=<id>`), `admin_boxes` (detail `count=<n>`).

## Out of Scope

- Changing what an inactive box means anywhere in the server (it already works).
- The window (F05-S03).

## Acceptance Criteria

- [ ] `deactivate-box <id>` sets `active = 0` and prints `deactivated box <id>`; `reactivate-box <id>` sets it back and prints `reactivated box <id>`.
- [ ] Unknown box: `postoffice: no such box: <id>`, exit 1. Already in that state: `postoffice: box <id> is already inactive` (or `active`), exit 1. No audit row on refusal.
- [ ] `boxes` prints one tab-separated line per box: id, display name, `active` or `inactive`, and the count of live credentials.
- [ ] After `deactivate-box`, a request with that box's token gets 401 and an open `/events` stream for it ends; after `reactivate-box` the same token works again, with no new token issued.
- [ ] Deactivating `troy` from the CLI is allowed (the CLI is the owner's recovery path) and prints a second line warning that the window can't send until it is reactivated.
- [ ] `AGENTS.md` (Admin section) lists the three commands.

## Test Plan

Automated: each command and refusal; 401 after deactivate and success after reactivate with the same token, against the in-process server; stream end on deactivate. Manual on the Mac: none.

## Tasks

- [ ] Add the three commands with logic in connection-taking functions (reused by F05-S03).
- [ ] Tests and `AGENTS.md`.

## Files Likely Touched

`src/postoffice/cli.py` (or a new `src/postoffice/admin.py` shared with F05-S01), `tests/test_admin_cli.py`, `AGENTS.md`.

## Technical Notes

If F05-S01 has already merged a shared admin module, put these functions there.

## Blockers

None.
