---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-05
priority: should-have
---

# F03-S54: Bound the Keychain write with a timeout

**Feature:** F03 — Parking Lot
**Captured from:** factory job 066-f05-s04-window-admin (#180, PR #190), round-1/review-security.md Notes 1 and review-code.md Notes
**Priority:** Should-Have

## Summary

`admin.write_keychain` runs `security -i` with no timeout. In the window, issuing a token runs it inside an open SQLite write transaction, so a stalled login Keychain (for example locked) holds the write lock and the server's sends and acks wait behind it. The CLI has the same gap, but the window is a long-lived process.

## Acceptance Criteria

- [ ] When `security -i` runs longer than a short limit (a few seconds), the write counts as a failed Keychain write: the new credential is revoked, the CLI and the window return their existing fixed Keychain failure text, and no exception text or token appears. A test with a stubbed hanging `security` proves it.

## Tasks

- [ ] Add a `timeout=` to the `subprocess.run` in `write_keychain` and treat `TimeoutExpired` as a failure; add the test; note the limit in AGENTS.md (Admin).

## Technical Notes

Keep the token on stdin only. Use the same failure path as a non-zero exit.

## Blockers

None.

---

*Created: 2026-12-05*
