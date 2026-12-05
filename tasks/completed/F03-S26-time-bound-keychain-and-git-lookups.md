---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S26: Time-bound the Keychain and git lookups

**Feature:** F03 — Parking Lot
**Captured from:** factory job 019-f02-s04-sessionstart-hook (#10, PR #76), spec.md Out of scope and round-1/review-security.md Notes
**Priority:** Should-Have

## Summary

`token.load_token` runs `security find-generic-password` and `shim.git` runs `git` with `subprocess.run` and no timeout. The SessionStart hook (`postoffice hook session-start`) promises to finish in under 5 seconds and only bounds its network call at 3 seconds, so a hung Keychain prompt or a stalled git call can hold a new Claude Code session open indefinitely. The shim has the same exposure at start-up.

## Acceptance Criteria

- [x] `token.load_token` returns None when the `security` command runs longer than a fixed limit (a few seconds).
- [x] `shim.git` returns None when git runs longer than a fixed limit.
- [x] A test with a stubbed command that sleeps shows the hook exits 0 with its fixed `postoffice hook:` stderr line inside 5 seconds.
- [x] `bash factory/checks.sh` passes.

## Tasks

- [x] Pass `timeout=` to both `subprocess.run` calls and treat `subprocess.TimeoutExpired` like the existing failure paths.
- [x] Add the tests.

## Technical Notes

Both helpers are shared by the shim and the hook, so existing shim tests must pass unchanged.

## Blockers

None.

---

*Created: 2026-12-04*
