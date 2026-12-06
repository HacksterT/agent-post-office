---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-05
priority: should-have
---

# F03-S65: Stop an abandoned screening thread committing after shutdown

**Feature:** F03 - Parking Lot
**Captured from:** factory job 081-f06-s02-screen-internal (#211, PR #234), round-2/review-security.md Notes

## Summary

On cancel the worker abandons its thread (`abandon_on_cancel=True`), so a screening already running can still write its verdict and `postmaster_alert` row after the server has shut down or while a restarted server screens the same row. `postoffice postmaster check` can also replace a worker's verdict on the same letter at the same time. A verdict should be written once per queued row.

## Acceptance Criteria

- [ ] A verdict is written only if the row is still `queued` when the write happens, so a late or racing screening cannot replace an earlier verdict or write a second `postmaster_alert` row.
- [ ] A test that runs two screenings of one queued letter shows one verdict and at most one alert row.
- [ ] Shutdown still does not wait for the model.

## Tasks

- [ ] Make the verdict write conditional on `status = 'queued'` (or take a write lock before checking it) in the worker's path.
- [ ] Add the two-screening test with a gated stub.

## Technical Notes

`postoffice postmaster check` is meant to replace verdicts (`REPLACEABLE` in `postmaster.py`), so the guard belongs to the worker's write, not to `postmaster.screen` in general.

## Blockers

None.

---

*Created: 2026-12-05*
