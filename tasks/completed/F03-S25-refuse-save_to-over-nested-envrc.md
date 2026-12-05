---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: nice-to-have
---

# F03-S25: Refuse save_to over nested .envrc files

**Feature:** F03 — Parking Lot
**Captured from:** factory job 018-f03-s19-refuse-save (#60, PR #71), round-3/review-code.md Notes
**Priority:** Nice-to-Have

## Summary

The F03-S19 deny list protects `.envrc` only at the repo top level. direnv loads the `.envrc` of whatever directory a shell is in, so `get_file(save_to="sub/.envrc")` can still write untrusted content that runs shell code when a user enters `sub/` with direnv enabled. `CLAUDE.md`, `AGENTS.md` and `.claude/` are already matched at any depth; `.envrc` should be too.

## Acceptance Criteria

- [ ] `save_to` targets named `.envrc` at any depth (for example `sub/dir/.envrc`, `docs/.ENVRC`) are refused with the protection message, with or without `overwrite`, and nothing is written.
- [ ] Ordinary paths such as `docs/received.md` and `docs/my.envrc.bak` still save.
- [ ] The `get_file` description and the AGENTS.md "Shim" section say `.envrc` is protected at any depth.
- [ ] `bash factory/checks.sh` passes, with a test for the nested case.

## Tasks

- [ ] Move `.envrc` from `PROTECTED_FILES` to the any-depth last-part names (`PROTECTED_NAMES`) in `src/postoffice/shim.py`, and update `SAVE_TO_DOC`, `PROTECTED_LIST` and the `resolve_save_to` docstring.
- [ ] Update AGENTS.md "Shim" and add tests in `tests/test_save_to.py`.

## Technical Notes

Matching goes through `is_protected`, which NFD-normalizes and casefolds each part; keep that.

## Blockers

None.

---

*Created: 2026-12-04*
