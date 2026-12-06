---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-05
priority: should-have
---

# F03-S52: Cap how much of a token file the reader reads

**Feature:** F03 — Parking Lot
**Captured from:** factory job 056-f03-s47-read-a (#154, PR #162), review notes; filed after #162 merged
**Priority:** Should-Have

## Summary

`token.load_file_token` reads `~/.config/postoffice/<box>.token` to the end in 4096-byte chunks before taking its first line. The file is checked to be a regular, user-owned 0600 file, but its size is not bounded, so a very large file (for instance one replaced by mistake, or grown by another process running as the user) makes the shim, the hook and `postoffice mail` read all of it into memory at start-up. The hook has a 5-second budget, and the read is not covered by the 0.5-second Keychain limit. A token is `po_` plus 43 characters and a newline, so a small cap loses nothing.

## Acceptance Criteria

- [x] The reader reads at most a fixed number of bytes (4096 is ample) from the token file and never more.
- [x] A file whose size (from the same `fstat` already made on the open descriptor) is over that cap gives None, without being read, and nothing is logged or printed.
- [x] A file at or under the cap behaves as today: the first line, without `\n` or `\r\n`, strict UTF-8, empty gives None.
- [x] Tests in `tests/test_token.py` cover a file one byte over the cap (None) and a normal token file followed by trailing lines under the cap (the token).
- [x] `AGENTS.md` (Shim section) states the cap.

## Tasks

- [x] In `load_file_token`, check `info.st_size` against a module constant after the existing `fstat` checks, and replace the read loop with reads bounded by that constant.
- [x] Add the tests and the `AGENTS.md` sentence.

## Technical Notes

Bound the read itself too, not only the `st_size` check, since the file can grow between `fstat` and `read`. Keep every failure mode returning None silently, as today. Do not change the writer.

## Blockers

None.

---

*Created: 2026-12-05*
