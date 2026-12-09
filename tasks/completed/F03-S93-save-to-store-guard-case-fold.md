---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-09
priority: should-have
---

# F03-S93: Fold case in the save_to store guard's home-inside-repo branch

**Feature:** F03 — Parking Lot
**Captured from:** factory job 125-move-postoffice-data-home (#354), round-2/review-security.md Notes
**Priority:** Should-Have

## Summary

Job 125 added `in_store` in `src/postoffice/shim.py`, which refuses a `get_file` `save_to` that would write into the post office's store. Its second branch compares `os.path.realpath` strings with `os.path.commonpath`. On macOS `realpath` does not normalize case, so on a case-insensitive APFS volume a case-variant path gets through: with `POSTOFFICE_HOME=<repo>/store`, `store/postoffice.db` is refused but `STORE/postoffice.db` is accepted. The same gap applies to `~/PostOffice` when the home folder is itself a git repo. The default `<checkout>/data` layout is covered by the first, case-folded branch, so this only affects a data home elsewhere inside a repo.

## Acceptance Criteria

- [ ] With `POSTOFFICE_HOME=<repo>/store`, `save_to` of `STORE/postoffice.db` (and any other case variant of the home) is refused, for both the shim and `postoffice mail get-file`, and the filesystem is unchanged.
- [ ] A test covers the case-variant refusal and the existing exact-case refusals still pass.

## Tasks

- [ ] In the second branch of `in_store`, compare `folded_parts` of the home and target paths relative to the root, as the first branch and `is_protected` do, instead of raw `commonpath` strings.
- [ ] Add the tests for the shim and the mail command.

## Technical Notes

Reviewer's suggested fix is in the round-2 security review of job 125. Optionally also catch the `RuntimeError` from `Path.home()` in `config.data_home()` so it surfaces as a `SaveError`; it already fails closed.

## Blockers

Needs the job 125 PR (#354) merged first; `in_store` is not on `main` until then.

---

*Created: 2026-12-09*
