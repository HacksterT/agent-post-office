---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: nice-to-have
---

# F03-S24: Refuse save_to overwrite of a hard-linked file

**Feature:** F03 — Parking Lot
**Captured from:** factory job 018-f03-s19-refuse-save (#60, PR #71), round-1/review-security.md Notes 2 (carried in rounds 2 and 3)
**Priority:** Nice-to-Have

## Summary

`write_file` in `src/postoffice/shim.py` opens an existing target with `O_TRUNC` when `overwrite` is true. `O_NOFOLLOW` stops symlinks, but a hard link is a normal file entry, so overwriting `docs/x` truncates and rewrites the same inode as a hard-linked protected file (for example `.claude/settings.json` or `.husky/pre-commit`). The protected-path deny list checks only the path, so it cannot see this. Nothing in the shim creates hard links, but a repo can contain them, and the write would bypass the deny list.

## Acceptance Criteria

- [ ] `get_file(save_to=<file with st_nlink > 1>, overwrite=true)` is refused with a message that names the reason, and the file's content is unchanged.
- [ ] A file with a single link still overwrites as before, and new files are created as before.
- [ ] `bash factory/checks.sh` passes, with a test that creates a hard link to a file inside a protected directory and attempts the overwrite through the other name.

## Tasks

- [ ] In `write_file` (or `resolve_save_to`), `fstat` the opened descriptor before truncating and refuse when `st_nlink > 1`. Open without `O_TRUNC`, check, then `ftruncate`, so nothing is truncated before the check.
- [ ] Add the test in `tests/test_save_to.py`.

## Technical Notes

Coordinate with F03-S20 (reset mode on overwrite), which touches the same open call. Both can fstat the same descriptor.

## Blockers

None.

---

*Created: 2026-12-04*
