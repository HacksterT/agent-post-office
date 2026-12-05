---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: nice-to-have
---

# F03-S30: Close the save_to check-then-write race on intermediate directories

**Feature:** F03 — Parking Lot
**Captured from:** factory job 026-f03-s18-refuse-save (#59, PR pending), round-1/review-security.md Notes
**Priority:** Nice-to-Have

## Summary

`write_file` in `src/postoffice/shim.py` opens the target with `O_NOFOLLOW`, which guards only the last path component. `resolve_save_to` validates a real path first, so a local process that swaps an intermediate directory for a symlink between that check and `os.open` can redirect the write to a path the deny checks (outside the repo, `.git`, protected configuration files) would have refused. Exploiting it needs a concurrent local writer inside the repo, so this is defense in depth.

## Acceptance Criteria

- [ ] `write_file` opens the target relative to a directory file descriptor, walking each component of the validated relative path with `O_NOFOLLOW | O_DIRECTORY`, so a symlinked intermediate directory makes the write fail with a `SaveError` and nothing is written.
- [ ] A test replaces an intermediate directory with a symlink after `resolve_save_to` returns and before `write_file` runs, and shows the write is refused and the symlink target is unchanged.
- [ ] Ordinary saves, `overwrite` behaviour and existing error messages in `tests/test_save_to.py` are unchanged.
- [ ] `bash factory/checks.sh` passes.

## Tasks

- [ ] Have `resolve_save_to` return (or let `write_file` derive) the repo-relative path, and open it with `os.open(..., dir_fd=...)` one component at a time.
- [ ] Add the race test.

## Technical Notes

`O_NOFOLLOW` on the final component and `O_EXCL` without `overwrite` stay as they are. Keep the `SaveError` text for failures consistent with the existing "cannot write save_to" message.

## Blockers

None.

---

*Created: 2026-12-04*
