---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: nice-to-have
---

# F03-S31: Refuse save_to onto non-regular files

**Feature:** F03 — Parking Lot
**Captured from:** factory job 027-f03-s20-reset-the (#61), round-1/review-security.md Notes and round-1/review-code.md Notes (FIFO target)
**Priority:** Nice-to-Have

## Summary

`write_file` in `src/postoffice/shim.py` opens an existing `save_to` target with `O_WRONLY | O_NOFOLLOW` when `overwrite` is true, and `resolve_save_to` does not check that the target is a regular file. If the target is a FIFO (or another special file) inside the repo, the open blocks until a reader appears, hanging the shim's `get_file` call. A device node would be written to directly. Refusing anything that is not a regular file turns a hang into a clear error.

## Acceptance Criteria

- [ ] `get_file(save_to=<FIFO in the repo>, overwrite=true)` returns a "cannot write save_to" style error promptly and does not block.
- [ ] Overwriting an existing regular file still works, with the same mode behaviour as today.
- [ ] `bash factory/checks.sh` passes, with a test for the FIFO case.

## Tasks

- [ ] Open the existing target with `O_NONBLOCK` and check `stat.S_ISREG` on `fstat` of the descriptor before `fchmod` and truncation; refuse otherwise.
- [ ] Add the test in `tests/test_save_to.py`.

## Technical Notes

The check must be on the descriptor (`fstat`), not a separate `lstat` on the path, to avoid adding a check-then-use gap. Related but separate: F03-S24 (hard links) and F03-S30 (check-then-write race on intermediate directories).

## Blockers

None.

---

*Created: 2026-12-04*
