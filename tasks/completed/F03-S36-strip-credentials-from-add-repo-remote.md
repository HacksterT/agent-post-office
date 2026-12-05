---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S36: Strip embedded credentials from `admin add-repo --remote`

**Feature:** F03 — Parking Lot
**Captured from:** factory job 037-f03-s27-strip-embedded (#79, PR #113), intake.md Scope (left out) and round-1/review-security.md Notes
**Priority:** Should-Have

## Summary

F03-S27 made the shim and the SessionStart hook strip userinfo from the origin URL before sending it. `postoffice admin add-repo --remote URL` still stores the URL as typed in `repos.remote`, and `postoffice admin repos` prints it. An owner who pastes `https://user:token@host/o/r.git` leaves a credential in the SQLite store and on screen. The remote should have userinfo removed before it is stored.

## Acceptance Criteria

- [ ] `postoffice admin add-repo r --path /abs --remote https://user:secret@example.invalid/o/r.git` stores `https://example.invalid/o/r.git`, and neither `admin repos` output nor `repos.remote` contains `user` or `secret`.
- [ ] A remote without userinfo, including `git@host:o/r.git`, is stored unchanged, and repo matching through `mail.resolve_repo` still works.
- [ ] `bash factory/checks.sh` passes.

## Tasks

- [ ] Apply `shim.strip_userinfo` (or move it to a shared module) to `args.remote` in the add-repo handler in `src/postoffice/cli.py` when it is not None.
- [ ] Add tests for a credentialed, a plain https and an scp-style remote.

## Technical Notes

Reuse the existing `strip_userinfo` helper; do not write a second parser. Remotes already stored are out of scope.

## Blockers

None.

---

*Created: 2026-12-04*
