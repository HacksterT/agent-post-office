---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S04: check_env_file must fail closed when git rev-parse fails

**Feature:** F03 — Parking Lot
**Captured from:** factory job 002-f01-s02-credentials-audit (#3, PR #19), round-1/review-security.md Notes 3
**Priority:** Should-Have

## Summary

In `src/postoffice/cli.py`, `check_env_file` refuses an `--env-file` path unless git ignores it. If `git rev-parse` fails inside a real repository (for example git's `safe.directory` ownership refusal), the check treats the path as outside any work tree and allows the write. That fails open, though narrowly. A rev-parse failure that is not a clean "not a work tree" answer should refuse the write.

## Acceptance Criteria

- [ ] When `git rev-parse` fails for a reason other than the path being outside a work tree, `issue-token --env-file` exits non-zero, writes no file and leaves no live credential. A test simulates the failure and asserts this.

## Tasks

- [ ] Distinguish git's "not a git repository" result from other rev-parse failures in `check_env_file`, refuse on the latter, and add a test.

## Technical Notes

Keep the existing behaviour for a path genuinely outside any work tree.

## Blockers

Needs the F01-S02 code (PR #19) merged to main first.

---

*Created: 2026-12-04*
