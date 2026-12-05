---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S27: Strip embedded credentials from the repo remote header

**Feature:** F03 — Parking Lot
**Captured from:** factory job 019-f02-s04-sessionstart-hook (#10, PR #76), round-1/review-security.md Notes
**Priority:** Should-Have

## Summary

`shim.detect_repo` sends the output of `git remote get-url origin` as the repo remote header, and the SessionStart hook uses the same function. A remote such as `https://user:token@host/repo.git` would send that credential to the server, which may store or audit it. The remote should have any userinfo removed before it is sent.

## Acceptance Criteria

- [ ] With origin set to `https://user:secret@example.invalid/o/r.git`, the remote header sent by `detect_repo` contains neither `user` nor `secret`.
- [ ] Remotes without credentials (https and `git@host:o/r.git` forms) are sent unchanged, and repo matching still works.
- [ ] `bash factory/checks.sh` passes.

## Tasks

- [ ] Strip userinfo from URL-style remotes in `detect_repo`.
- [ ] Add tests for credentialed, plain https and scp-style remotes.

## Technical Notes

The scp-style `git@host:path` user is not a secret; leave it alone.

## Blockers

None.

---

*Created: 2026-12-04*
