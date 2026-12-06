---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-06
priority: should-have
---

# F03-S71: Count tunnel put_file uploads under the write lock

**Feature:** F03 - Parking Lot
**Captured from:** factory job 093-f03-s63-limit-put (#233, PR for F03-S63), round-1/review-security.md Notes 1
**Priority:** Should-Have

## Summary

F03-S63 limits a tunnel box to 20 `put_file` calls per rolling hour and 100 per rolling day, counted by `mail.check_put_limit` from the box's successful `put_file` audit rows. The count is a plain `SELECT` that runs before the connection's first write, so no transaction is open while it counts. Concurrent tunnel uploads (FastMCP runs the tool on a worker pool) can all read the same count and all commit, overshooting a limit by up to the pool size. The `send` limit does not have this gap, because `over_limit` counts after the letter is inserted, inside the transaction. The AGENTS.md sentence "The door and the count are read in the upload's transaction" also overstates what the code does.

## Acceptance Criteria

- [ ] With 19 successful `put_file` audit rows in the hour for a tunnel box, N concurrent uploads (N of at least 8, each on its own connection) store exactly one and refuse the rest with the fixed limit text and `rule=hour_limit`.
- [ ] The same holds at the day limit (99 rows, then concurrent uploads).
- [ ] Internal boxes' `put_file` behavior is unchanged and takes no extra lock.
- [ ] The AGENTS.md sentence about the door and count matches the code.

## Tasks

- [ ] Take the write lock (`BEGIN IMMEDIATE`) before the door and count are read in the tunnel `put_file` path, only for tunnel boxes, without changing the shared `call` helper's behavior for other tools.
- [ ] Add a concurrency test using separate connections to a temporary home.
- [ ] Correct the AGENTS.md wording if it still differs from the code.

## Technical Notes

`src/postoffice/mail.py` `check_put_limit` and the `put_file` wiring in `src/postoffice/server.py` (`stored`). `db.py` and `pin.py` already use `BEGIN IMMEDIATE`. A refused call must still write its coalesced `put_file_rejected` row, so the refusal path has to commit or record the row correctly after taking the lock.

## Blockers

Needs the F03-S63 PR (#233) merged, since `check_put_limit` is not on the base branch until then.

---

*Created: 2026-12-06*
