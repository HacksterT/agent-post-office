---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S02: Create the data home 0700 and the database files 0600

**Feature:** F03 — Parking Lot
**Captured from:** factory job 001-f01-s01-python-project (#2, PR #13), round-2/review-security.md Notes (carried forward in round-3/review-security.md)
**Priority:** Should-Have

## Summary

`db.connect` in `src/postoffice/db.py` creates the data home and `postoffice.db` with the process umask, usually 0755 and 0644. The store holds message bodies, token hashes and the audit log, and `$POSTOFFICE_HOME` can point outside the user's home folder, where other local users could read it. The data home should be owner-only. F01-S02 covers the 0600 mode of the `.env` file written by `issue-token`, not the store itself.

## Acceptance Criteria

- [x] After `db.connect(<new dir>)`, the data home has mode 0700 and `postoffice.db` has mode 0600.
- [x] After a write, the `-wal` and `-shm` files have mode 0600.
- [x] Connecting to an existing store with looser modes tightens them, and a test covers both cases.

## Tasks

- [x] Create the home with `mode=0o700` and chmod it when it already exists.
- [x] Create or chmod the database, WAL and SHM files to 0600 (for example by creating the file with `os.open(..., 0o600)` first).
- [x] Add tests in `tests/test_db.py` that use a temporary home and never touch `~/PostOffice`.

## Technical Notes

Watch for a umask that is stricter than the target; chmod explicitly instead of relying on mode arguments. The WAL and SHM files appear only once the database is written to.

## Blockers

None.

---

*Created: 2026-12-04*
