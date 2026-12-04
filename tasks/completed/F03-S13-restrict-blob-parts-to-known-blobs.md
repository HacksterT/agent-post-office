---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S13: Only let a box attach blobs it uploaded or received

**Feature:** F03 — Parking Lot
**Captured from:** factory job 010-f01-s05-read-ack (#6, PR #42), round-1/review-security.md Note 1
**Priority:** Should-Have

## Summary

`send` accepts a part `{"url": "blob:sha256:<hex>"}` whenever that hash exists in the `blobs` table, without checking that the sender uploaded the blob or received a message carrying it. Since `read` now fills `filename` and `mediaType` from `blobs` and adds `metadata.size_bytes`, a box that knows only a blob's sha256 can attach it to a message to itself and read back the uploader's filename, media type and size. Attaching a blob should require the same relationship `get_file` will require (F02-S01): the sender uploaded it, or has a delivery of a message that references it.

## Acceptance Criteria

- [ ] `send` with a blob part for a hash the sender neither uploaded nor received gives the shared not-found error, identical to the error for a random sha256.
- [ ] `send` with a blob part the sender uploaded, or one carried by a message delivered to the sender, still succeeds.
- [ ] A box can no longer obtain another box's blob filename or media type through `read` by self-sending its hash (a test covers this).
- [ ] `bash factory/checks.sh` passes.

## Tasks

- [ ] Add the "uploaded by or delivered with" blob visibility check next to `visible_to` in `src/postoffice/mail.py`, reusing F02-S01's check if it exists.
- [ ] Call it from `_check_part` in `mail.py`.
- [ ] Add tests in `tests/test_mail_send.py` and `tests/test_mail_read.py`.

## Technical Notes

`blobs.uploaded_by` already exists in the schema. The visibility check should be one function shared with `get_file` so the rules cannot drift.

## Blockers

F02-S01 (`put_file`, `get_file`) provides the blob visibility rule to reuse.

---

*Created: 2026-12-04*
