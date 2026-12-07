---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-06
priority: should-have
---

# F03-S88: A malformed counter_open_until value reads as closed

**Feature:** F03 — Parking Lot
**Captured from:** factory job 116-f08-s01-open-counter (#324, PR #332), round-1/review-security.md Notes ("Malformed setting")
**Priority:** Should-Have

## Summary

`counter.open_until` passes the stored `counter_open_until` settings value to `pin._later`, which raises `ValueError` when the value is not a valid timestamp. `screener.held` calls `open_until` inside every `send` transaction, so one bad row makes every tunnel send raise instead of falling back to the normal hold. Only the owner can write the row, so this is a robustness gap, not an exposure. An unparsable value should count as a closed counter, which is the strict direction.

## Acceptance Criteria

- [ ] With `counter_open_until` set to a non-timestamp string, `counter.open_until` returns None and does not raise.
- [ ] With that value set, a tunnel send is held for screening before delivery, as with a closed counter.
- [ ] `postoffice admin counter-status` prints the closed state with that value set.
- [ ] A valid future value still reads as open and a past one as closed.

## Tasks

- [ ] In `src/postoffice/counter.py`, catch the parse failure in `open_until` and return None.
- [ ] Add tests in `tests/test_counter.py` for the module, the held send and `counter-status`.

## Technical Notes

`pin._later` is in `src/postoffice/pin.py`; do not change `pin.py` behaviour, handle the error in `counter.py`.

## Blockers

None.

---

*Created: 2026-12-06*
