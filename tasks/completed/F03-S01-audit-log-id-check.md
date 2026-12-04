---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S01: Reject non-positive audit_log ids

**Feature:** F03 — Parking Lot
**Captured from:** factory job 001-f01-s01-python-project (#2, PR #13), round-3/review-security.md Notes
**Priority:** Should-Have

## Summary

The `audit_log_no_replace` trigger in `src/postoffice/schema.sql` aborts any insert whose `NEW.id` already exists. When an insert omits `id`, SQLite sets `NEW.id` to -1 inside a BEFORE INSERT trigger. If a row with id -1 ever exists, the check is true for every auto-id insert, so all later audit writes abort with "audit_log is append-only". The append-only triggers also stop that row being deleted, so the store stays broken until someone drops the trigger. Reaching this needs an explicit negative-id insert, which nothing does today, but the audit writer in F01-S02 makes the log load-bearing.

## Acceptance Criteria

- [x] Inserting an `audit_log` row with an explicit id of -1 (or 0) raises `sqlite3.DatabaseError`.
- [x] Inserts that omit `id` still succeed, before and after the failed insert.
- [x] A test in `tests/test_db.py` covers both, and the "Data model" section of `docs/design.md` matches the DDL.

## Tasks

- [x] Add `CHECK (id > 0)` to `audit_log.id` in `schema.sql`, or make the trigger skip negative `NEW.id` values.
- [x] Add the test.
- [x] If the DDL changed, update `docs/design.md` and decide whether `SCHEMA_VERSION` needs a bump (existing stores keep the old table because of `IF NOT EXISTS`).

## Technical Notes

The security reviewer tested `CHECK (id > 0)` and found it rejects -1 and still allows auto-assigned ids. `docs/design.md` is a protected path, so a DDL change there needs human approval. The trigger-only option leaves the DDL alone. The audit writer must never pass an explicit `id`.

## Blockers

None. Best done with or after F01-S02, which adds the audit writer.

---

*Created: 2026-12-04*
