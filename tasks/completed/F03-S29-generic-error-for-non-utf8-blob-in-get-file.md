---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S29: Return a generic error when get_file meets a non-UTF-8 blob

**Feature:** F03 — Parking Lot
**Captured from:** factory job 022-f03-s14-return-a (#49, PR #84), round-1/review-security.md Notes (UnicodeDecodeError in `get_file`)
**Priority:** Should-Have

## Summary

`get_file` in `src/postoffice/server.py` returns `data.decode("utf-8")` as the envelope content. `put` only stores text that decodes as UTF-8, so a stored blob that does not decode (a tampered or corrupted file under `<home>/blobs/`) makes `get_file` raise `UnicodeDecodeError`. FastMCP then shows the agent `Error executing tool get_file: 'utf-8' codec can't decode byte ...`, which leaks byte offsets and internals instead of a fixed error. F03-S14 made every `OSError` from the blob store generic; this closes the same kind of gap for the decode step.

## Acceptance Criteria

- [ ] When a visible blob's file is not valid UTF-8, `get_file` returns a tool error with the fixed text `file store unavailable` (or another short fixed text), containing no `codec`, no byte offset and no data-home path.
- [ ] The failed call writes no `get_file` audit row, and a valid blob still returns its content unchanged.

## Tasks

- [ ] Map `UnicodeDecodeError` from the decode in `get_file` to `mail.MailError(blobs.STORE_UNAVAILABLE) from None`.
- [ ] Add a tool-level test in `tests/test_file_handoff.py` that overwrites a stored blob with invalid UTF-8 bytes and asserts the error text.

## Technical Notes

The decode sits inside `fetched` in `get_file`, so the `call` transaction already rolls back on the raised error. Keep the change to that one handler.

## Blockers

None.

---

*Created: 2026-12-04*
