---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S14: Return a generic error when the blob store hits an unexpected OSError

**Feature:** F03 — Parking Lot
**Captured from:** factory job 013-f02-s01-file-handoff (#7, PR pending), round-1/review-security.md Note 2
**Priority:** Should-Have

## Summary

In `src/postoffice/blobs.py`, `get` maps only `FileNotFoundError` to the shared not-found error, and `put` lets `mkdir`/`chmod` errors through. A `PermissionError`, `IsADirectoryError` or other `OSError` from reading or writing under `<home>/blobs/` surfaces through FastMCP as `Error executing tool ...: [Errno ..] ... '<home>/blobs/<id>'`. That shows the absolute data-home path, including the macOS username, to an authenticated agent. It only fires on a broken store, but a generic internal error is a cheap hardening step before the tunnel exposes these tools to cloud agents.

## Acceptance Criteria

- [ ] When reading or writing the blob store raises an `OSError` other than `FileNotFoundError`, `get_file` and `put_file` return a short generic error that contains no filesystem path, and the real error is not echoed to the caller.
- [ ] A test makes the store fail (for example a blob path that is a directory, or a non-writable `blobs/`) and asserts the tool error text contains neither the data home path nor `Errno`.
- [ ] `bash factory/checks.sh` passes.

## Tasks

- [ ] Catch unexpected `OSError` in `blobs.get` and `blobs.put` (or in the `put_file` and `get_file` tool wrappers) and raise a generic error.
- [ ] Add the failing-store tests in `tests/test_file_handoff.py` or `tests/test_blobs.py`.

## Technical Notes

Keep the existing `FileNotFoundError` mapping to `mail.NOT_FOUND`. Do not weaken the atomic-write cleanup: temp files must still be removed on failure.

## Blockers

F02-S01 (`put_file`, `get_file`) must be merged first.

---

*Created: 2026-12-04*
