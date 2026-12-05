---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S28: Let every box that uploads a blob use it

**Feature:** F03 — Parking Lot
**Captured from:** factory job 021-f03-s13-only-let (#44, PR #81), round-1/review-security.md Notes (duplicate uploads) and decision.md
**Priority:** Should-Have

## Summary

`blobs.put` stores one row per sha256 and keeps only the first uploader (`INSERT OR IGNORE`, `src/postoffice/blobs.py`). When a second box uploads byte-identical content, `put_file` returns the blob id, but `blob_visible_to` only recognizes the first uploader. So the second box then gets `unknown blob` from `send` and not-found from `get_file` for a file it just uploaded. A box that uploads a blob should always be able to attach and fetch it.

## Acceptance Criteria

- [ ] After box A and box B both `put_file` identical bytes, each can `send` a part naming that blob and each can `get_file` it.
- [ ] A box that never uploaded or received the blob still gets the same not-found / `unknown blob` error as for a random sha256.
- [ ] Each uploader reads back its own filename and media type, not the first uploader's.
- [ ] A test covers the two-uploader case in `tests/test_blobs.py`.
- [ ] `bash factory/checks.sh` passes.

## Tasks

- [ ] Record every uploader of a blob (for example a per-box uploads table), keeping the existing blob row and file.
- [ ] Make `mail.blob_visible_to` accept any recorded uploader.
- [ ] Add tests.

## Technical Notes

Changes the schema, so it needs a migration. `blob_visible_to` stays the single shared rule used by `send` and `get_file`. Don't expose one uploader's filename to another box.

## Blockers

None.

---
