---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S07: check_env_file must not allow a write when git stopped at a mount point

**Feature:** F03 — Parking Lot
**Captured from:** factory job 007-f03-s04-check-env (#22, PR #30), round-1/review-security.md Notes (pre-existing, not worsened)
**Priority:** Should-Have

## Summary

`check_env_file` in `src/postoffice/cli.py` allows an `--env-file` write when `git rev-parse --is-inside-work-tree` fails with stderr starting `fatal: not a git repository`. When `GIT_DISCOVERY_ACROSS_FILESYSTEM` is unset and the env file's directory sits on a different filesystem from a repository above it, git stops at the mount point and prints `fatal: not a git repository (or any parent up to mount point ...)`. That matches the prefix, so the write is allowed even though a repository may exist above the mount point and may not ignore the file. The check should refuse in that case.

## Acceptance Criteria

- [x] When rev-parse fails with a "not a git repository (or any parent up to mount point ...)" message, `issue-token --env-file` exits non-zero, writes no file and leaves no live credential. A test stubs that stderr and asserts this.
- [x] A path genuinely outside any work tree (plain "not a git repository (or any of the parent directories): .git") is still allowed, as the existing real-git tests show.

## Tasks

- [x] In `check_env_file`, allow only the "or any of the parent directories" form, or retry with `GIT_DISCOVERY_ACROSS_FILESYSTEM=1` and decide from that result; refuse the mount-point form.
- [x] Add the stubbed test beside `test_env_file_refused_when_rev_parse_fails` in `tests/test_admin_cli.py`.

## Technical Notes

Keep the `LC_ALL=C` pin on the rev-parse call. Do not echo git's stderr in the refusal message.

## Blockers

None.

---

*Created: 2026-12-04*
