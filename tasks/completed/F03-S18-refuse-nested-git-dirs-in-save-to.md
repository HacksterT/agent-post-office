---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S18: Refuse save_to paths under any nested .git directory

**Feature:** F03 — Parking Lot
**Captured from:** factory job 016-f02-s02-stdio-shim (#8, PR #57), round-1/review-security.md Notes 1
**Priority:** Should-Have

## Summary

`resolve_save_to` in `src/postoffice/shim.py` refuses a target only when the first path component under the repo top level is `.git`. A nested repo (a vendored clone or submodule checkout) has its own `.git`, so `get_file(save_to="vendor/lib/.git/hooks/post-checkout", overwrite=true)` is accepted and writes untrusted mail content into a hooks directory. This is defense in depth: git runs those hooks inside the nested repo.

## Acceptance Criteria

- [ ] `save_to` is refused when any component of the relative path equals `.git` in any letter case, for example `vendor/lib/.git/hooks/post-checkout` and `a/.GIT/config`. Nothing is written.
- [ ] A symlink whose real path lands under a nested `.git` is refused too.
- [ ] `bash factory/checks.sh` passes, with a case for each refusal in `tests/test_save_to.py`.

## Tasks

- [ ] Change the `.git` check in `resolve_save_to` to look at every component of the relative path and of the resolved real path.
- [ ] Add the test cases.

## Technical Notes

Suggested form: `any(p.lower() == ".git" for p in PurePath(rel).parts)`.

## Blockers

None.

---

*Created: 2026-12-04*
