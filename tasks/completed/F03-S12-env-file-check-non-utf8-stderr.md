---
type: parking-lot-item
feature: F03
status: rejected
created: 2026-12-04
priority: nice-to-have
---

# F03-S12: check_env_file must refuse cleanly when git prints non-UTF-8 output

**Feature:** F03 — Parking Lot
**Captured from:** factory job 009-f03-s07-check-env (#32, PR pending), round-1/review-security.md Notes (pre-existing, from job 007)
**Priority:** Nice-to-Have

## Summary

`check_env_file` runs `git rev-parse` with `text=True`. If git's output contains bytes that are not valid UTF-8 (for example a path with such bytes in an error message), `subprocess.run` raises `UnicodeDecodeError`, which `check_env_file` does not catch. The command crashes with a traceback instead of the normal `postoffice: <message>` refusal. It fails closed (no write), but the owner sees a stack trace and the admin command's usual error handling is bypassed.

## Acceptance Criteria

- [ ] When the rev-parse call returns non-UTF-8 stderr or stdout, `issue-token --env-file` exits 1 with a `postoffice: ...` refusal, writes no file, leaves no live credential and prints no traceback. A test stubs the non-UTF-8 output and asserts this.
- [ ] Git's output is still never echoed in the refusal message.

## Tasks

- [ ] Decode with `errors="replace"` (or capture bytes and decode explicitly) in `check_env_file`, or catch `UnicodeDecodeError` and raise `Refused`.
- [ ] Add the stubbed test beside `test_env_file_refused_when_rev_parse_fails` in `tests/test_admin_cli.py`.

## Technical Notes

Keep the `LC_ALL=C` pin and the prefix match on the plain "or any of the parent directories" form.

## Blockers

None.

---

*Created: 2026-12-04*
