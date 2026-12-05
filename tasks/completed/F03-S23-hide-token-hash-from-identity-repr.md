---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: nice-to-have
---

# F03-S23: Keep the token hash out of Identity's repr

**Feature:** F03 — Parking Lot
**Captured from:** factory job 017-f02-s03-channel-push (#9), round-2/review-security.md Notes
**Priority:** Nice-to-Have

## Summary

The F02-S03 change added `token_hash` to the frozen `Identity` dataclass in `src/postoffice/context.py`. Its default `repr` now includes the full sha256, so any future log line or error message that formats an identity would leak it. Only the 8-character prefix the admin CLI uses should ever appear.

## Acceptance Criteria

- [ ] `repr(identity)` does not contain the token hash.
- [ ] `identity.token_hash` still works for `auth.credential_live`.
- [ ] `bash factory/checks.sh` passes, with a test on the repr.

## Tasks

- [ ] Mark the field `field(repr=False)`.
- [ ] Add the test.

## Technical Notes

None.

## Blockers

Needs the F02-S03 PR (job 017, issue #9) merged first: `src/postoffice/events.py` and the shim channel consumer are not on `main` until then.

---

*Created: 2026-12-04*
