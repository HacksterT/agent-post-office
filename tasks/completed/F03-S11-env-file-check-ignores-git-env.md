---
type: parking-lot-item
feature: F03
status: rejected
created: 2026-12-04
priority: should-have
---

# F03-S11: check_env_file must not let an inherited GIT_DIR or GIT_WORK_TREE redirect git

**Feature:** F03 — Parking Lot
**Captured from:** factory job 009-f03-s07-check-env (#32, PR pending), round-1/review-security.md Notes (pre-existing, from job 007)
**Priority:** Should-Have

## Summary

`check_env_file` in `src/postoffice/cli.py` runs `git rev-parse` and `git check-ignore` with `{**os.environ, "LC_ALL": "C"}`. If the owner's shell exports `GIT_DIR` or `GIT_WORK_TREE`, git discovers that repository instead of the one containing the env file's directory. The check then answers for the wrong repository, so it can allow a write into a work tree that does not ignore the file, or refuse a safe one. The check should ask about the env file's own location.

## Acceptance Criteria

- [ ] With `GIT_DIR` (and separately `GIT_WORK_TREE`) set in the environment to an unrelated repository, `issue-token --env-file` decides from the repository that contains the env file's directory. A real-git test covers an env file inside a work tree that does not ignore it and expects a refusal.
- [ ] The existing env-file tests still pass, including the `LC_ALL=C` pin and the rule that git's stderr is never echoed.

## Tasks

- [ ] Remove `GIT_DIR`, `GIT_WORK_TREE`, `GIT_INDEX_FILE` and `GIT_COMMON_DIR` from the env passed to both git calls.
- [ ] Add the real-git test in `tests/test_admin_cli.py`.

## Technical Notes

Keep `GIT_CEILING_DIRECTORIES` and `GIT_DISCOVERY_ACROSS_FILESYSTEM` passed through; they are deliberate owner choices.

## Blockers

None.

---

*Created: 2026-12-04*
