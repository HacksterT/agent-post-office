---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-06
priority: should-have
---

# F03-S70: Fail any test that opens a store outside its temporary folder

**Feature:** F03 - Parking Lot
**Captured from:** factory job 086-f06-s05-troy-s (#214, PR #245), round-1/review-security.md Notes 5, and decision.md "For the human" item 3

## Summary

During the F06-S05 build, one test run opened the real `~/PostOffice/postoffice.db` (a `monkeypatch.undo()` undid the autouse `POSTOFFICE_HOME` and `HOME` fixtures). It added an empty `settings` table and set `user_version` to 5. The autouse fixtures only protect tests that leave them alone. A guard in `tests/conftest.py` that fails any test whose `db.connect` resolves to a path outside that test's temporary folder would make that mistake impossible to miss.

## Acceptance Criteria

- [ ] A test that calls `db.connect()` with `POSTOFFICE_HOME` unset or pointing outside its `tmp_path` fails with a clear message, and the real data home is never opened.
- [ ] A test that undoes the autouse fixtures and then opens a store fails the same way.
- [ ] The existing suite passes with the guard on (`bash factory/checks.sh`).

## Tasks

- [ ] Add an autouse fixture (or a wrapper around `db.connect`) in `tests/conftest.py` that resolves the store path and raises when it is not inside the test's temporary folder.
- [ ] Add a test of the guard itself, using a temporary path so the real home is never touched.

## Technical Notes

`db.connect(home=None)` is in `src/postoffice/db.py` line 50. Tests that deliberately use another temporary folder (for example `tmp_path_factory`) must stay allowed: allow any path under the pytest base temp directory.

## Blockers

None.

---

*Created: 2026-12-06*
