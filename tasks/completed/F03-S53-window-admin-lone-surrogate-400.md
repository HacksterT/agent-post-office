---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-05
priority: should-have
---

# F03-S53: Window admin POST gives 400, not 500, for a lone surrogate in a text field

**Feature:** F03 — Parking Lot
**Captured from:** factory job 065-f05-s03-window-admin (#179, PR #186), build.md and round-1/review-code.md and review-security.md Notes
**Priority:** Should-Have

## Summary

The window's admin POST routes (`/api/admin/boxes`, `/api/admin/repos`) accept a JSON body whose `name` or `description` holds a lone UTF-16 surrogate (for example `"\ud800"`). JSON parsing accepts it, but the SQLite insert raises, so the caller gets Starlette's generic 500 `Internal Server Error` and uvicorn logs a traceback. The transaction rolls back, so nothing is stored and nothing leaks, but every other malformed body gets a fixed 400 text. The body should be refused with a 400 as well.

## Acceptance Criteria

- [x] `POST /api/admin/boxes` and `POST /api/admin/repos` with a lone surrogate in any text field return 400 with a fixed `{"error"}` text, not 500.
- [x] No row is written to the store and no audit row is added for that request.
- [x] A test covers both routes and every text field that is stored.

## Tasks

- [x] In `admin_fields` (`src/postoffice/window.py`), reject any string value that cannot be encoded as UTF-8, with the same 400 path as other malformed bodies.
- [x] Add tests to `tests/test_window_admin.py`.

## Technical Notes

Run the check before the store is opened, as the other body checks do. Keep the `db.connect` spy test pattern already in `tests/test_window_admin.py`.

## Blockers

None.

---

*Created: 2026-12-05*
