---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-05
priority: should-have
---

# F03-S56: Make the hanging-security timeout test steady under load

**Feature:** F03 — Parking Lot
**Captured from:** factory job 069-f03-s54-bound-the (#192, PR #198), round-1/review-code.md Notes 2
**Priority:** Should-Have

## Summary

`test_keychain_write_timeout_kills_a_hanging_security` in `tests/test_admin_cli.py` patches the Keychain write limit to 0.5 seconds, runs a stub `security` shell script that writes its pid to a file and then `exec sleep 60`, and reads the pid file after `write_keychain` returns. The 0.5 seconds include shell start-up. On a heavily loaded machine (CI, a parallel suite) the limit can expire before the script writes the file, so the test fails with `FileNotFoundError` instead of checking that the child was killed. It is a flaky gate check.

## Acceptance Criteria

- [ ] The test passes when the stub takes longer than 0.5 seconds to start, for example by running with a stub that sleeps 1 second before writing the pid and a limit that still expires, or by a poll for the pid file, and still proves the stub process is gone after `write_keychain` returns False.

## Tasks

- [ ] Make the pid handling robust (poll for the file for a few seconds, or have the stub write the pid before any slow step and use a larger patched limit), keeping the assertion that `os.kill(pid, 0)` raises `ProcessLookupError`.

## Technical Notes

Keep the suite fast: the test added about 0.5 seconds. Tests must keep using a temporary data home and `HOME`.

## Blockers

None.

---

*Created: 2026-12-05*
