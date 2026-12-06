---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-06
priority: should-have
---

# F03-S80: `postmaster log --since` rejects ISO week dates

**Feature:** F03 - Parking Lot
**Captured from:** factory job 096-f03-s76-a-screening (#267, PR #270), round-1/review-code.md Notes
**Priority:** Should-Have

## Summary

`utc_date` in `src/postoffice/cli.py` checks that a value is 10 characters and passes `date.fromisoformat`. On Python 3.12 `fromisoformat` also accepts ISO week dates such as `2026-W01-1`, which are 10 characters. The value is then compared as a string with `screened_at[:10]`, so the filter silently returns wrong rows instead of the command exiting 2. The type must accept exactly `YYYY-MM-DD`.

## Acceptance Criteria

- [ ] `postoffice postmaster log --since 2026-W01-1` exits 2 with the `not a YYYY-MM-DD date` message and creates no store.
- [ ] `--since 2026-01-05` and other real `YYYY-MM-DD` dates still work; `2026-02-30` and `20260105` are still refused.

## Tasks

- [ ] Parse with `datetime.strptime(value, "%Y-%m-%d")` (or check `^\d{4}-\d{2}-\d{2}$` first) in `utc_date`.
- [ ] Add the week-date case to the bad-argument test in `tests/test_screening_log.py`.

## Technical Notes

`strptime` also accepts some short forms such as `2026-1-5`, so keep the length check.

## Blockers

None.

---

*Created: 2026-12-06*
