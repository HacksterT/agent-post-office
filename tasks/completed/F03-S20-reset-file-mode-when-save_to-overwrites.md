---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: nice-to-have
---

# F03-S20: Reset the file mode when save_to overwrites an existing file

**Feature:** F03 — Parking Lot
**Captured from:** factory job 016-f02-s02-stdio-shim (#8, PR #57), round-1/review-security.md Notes 3
**Priority:** Nice-to-Have

## Summary

With `overwrite=true`, `write_file` in `src/postoffice/shim.py` opens the target with `O_TRUNC`, which keeps the existing file's mode. Overwriting an executable script with received content therefore leaves untrusted content executable.

## Acceptance Criteria

- [ ] After `get_file(save_to=<existing executable file>, overwrite=true)`, the file's mode is 0o644.
- [ ] A newly created file's mode is unchanged from today.
- [ ] `bash factory/checks.sh` passes, with a test for the overwrite case.

## Tasks

- [ ] `fchmod` the opened descriptor to 0o644 when overwriting.
- [ ] Add the test in `tests/test_save_to.py`.

## Technical Notes

Alternative: only document the behaviour in the tool's `save_to` description. Prefer the `fchmod`.

## Blockers

None.

---

*Created: 2026-12-04*
