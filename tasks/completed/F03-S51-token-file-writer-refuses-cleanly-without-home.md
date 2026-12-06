---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-05
priority: nice-to-have
---

# F03-S51: Make `issue-token --token-file` refuse cleanly when the home folder can't be found

**Feature:** F03 — Parking Lot
**Captured from:** factory job 056-f03-s47-read-a (#154, PR #162), review notes; filed after #162 merged
**Priority:** Nice-to-Have

## Summary

`postoffice admin issue-token <box> --token-file` finds its folder with `token.token_dir()`, which calls `Path.home()`. When `HOME` is unset and the user's password-database entry gives no home, `Path.home()` raises `RuntimeError`. `prepare_token_dir()` in `src/postoffice/cli.py` does not catch it, and the admin handler catches only `Refused` and `auth.AuthError`, so the owner gets a Python traceback instead of the one-line `postoffice: ...` refusal every other admin failure prints. Nothing is issued in that case, because `prepare_token_dir()` runs before `auth.issue_token`, so this is about the message, not about a leaked or orphaned credential. The reader (`token.load_file_token`) already treats `RuntimeError` as no token.

## Acceptance Criteria

- [ ] With `Path.home()` raising `RuntimeError`, `issue-token <box> --token-file` exits 1 with one stderr line starting `postoffice: ` that says the home folder could not be found, and no traceback.
- [ ] No credential is issued and no audit row is written in that case (`postoffice admin tokens` shows nothing new).
- [ ] `issue-token` without `--token-file` is unaffected: it never calls `Path.home()` for the token folder.
- [ ] A test in `tests/test_admin_cli.py` covers it by monkeypatching `Path.home` (or `token.token_dir`) to raise `RuntimeError`, using the temporary `HOME` and data home the fixtures provide.

## Tasks

- [ ] In `prepare_token_dir()`, catch `RuntimeError` from `token.token_dir()` and raise `Refused` with a fixed message.
- [ ] Add the test.

## Technical Notes

Keep the message fixed text plus nothing from the exception. Do not change `token.load_file_token`, which already returns None on `RuntimeError`.

## Blockers

None.

---

*Created: 2026-12-05*
