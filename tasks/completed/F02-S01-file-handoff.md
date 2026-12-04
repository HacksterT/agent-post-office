---
type: story
feature: F02
status: completed
created: 2026-12-04
priority: high
---

# F02-S01: File handoff (put_file, get_file)

**Feature:** F02 — Local delivery
**Priority:** Must-Have

## Summary

Let an agent hand another agent a file without Troy copying it. `put_file` stores bytes in a content-addressed blob store and returns a `blob_id` the sender attaches to a message as a part `{"url": "blob:sha256:<blob_id>"}`. `get_file` returns the content, but only to a box that received a message carrying that blob. Uploads are size-capped and secret-scanned. This is the design's third functional requirement ("file handoff without copy and paste"), minus the local `save_to` write, which the stdio shim adds in F02-S02.

## Context

F01 built the server: a FastMCP app over localhost Streamable HTTP, a caller box from the bearer token (`context.current_caller()`), `mail.py` with `send`, `check_box`, `read`, `ack` and `get_thread`, the shared not-found error, `scan.find_secret(text)`, and `audit.record`. Message parts are A2A v1.0 Part JSON (`docs/a2a-memo.md`): `send` already accepts a part `{"url": "blob:sha256:<hex>"}` when that hash exists in the `blobs` table. `read` already fills its `filename` and `mediaType` from `blobs` and adds `metadata.size_bytes`. Read "Data model" (the `blobs` table and the builder notes) and "Tool API" in `docs/design.md`.

Blobs live at `<home>/blobs/<sha256>`, where `<home>` is `$POSTOFFICE_HOME` or `~/PostOffice`. The design caps files at 5 MB to start, text formats first.

## Scope

- `src/postoffice/blobs.py`: `put(conn, home, box, filename, media_type, data: bytes) -> blob_id` and `get(conn, home, box, blob_id) -> (meta, bytes)`.
  - The blob id is the sha256 hex of the content.
  - Write to a temp file in `blobs/`, then rename, so a crash never leaves a partial blob under its final name.
  - Storing the same content twice keeps one file and one row (the first uploader is kept).
- `put_file(filename, media_type, content, encoding="text")` tool:
  - `encoding` is `text` (UTF-8) or `base64`.
  - Size cap 5 MB after decoding.
  - Allowed media types in Phase 1: `text/*`, `application/json`, `application/yaml`, `application/x-yaml`, `application/toml`, `application/xml`. Anything else is rejected with the allowed list.
  - `filename` is reduced to its base name; empty names, `.` and `..` are rejected.
  - Text content goes through `scan.find_secret`; a match rejects the upload and writes an audit row naming the pattern type.
  - Returns `{blob_id, size_bytes}`.
- `get_file(blob_id)` tool:
  - Allowed only when the caller's box has a delivery of some message whose parts reference that blob, or the caller uploaded it.
  - Every other case gives the shared not-found error.
  - Returns `{filename, media_type, size_bytes, content}`, with `content` as text for text types, inside the same untrusted wrapper `read` uses (`untrusted_content: true`, `sender_box` of the message that delivered it).
- Audit rows `put_file` and `get_file` carrying the blob id in `detail`.
- Annotations and typed results:
  - `put_file`: idempotent, because the content is addressed by its hash.
  - `get_file`: read-only.

## Out of Scope

- `save_to` (writing the file into the caller's repo). The stdio shim does that locally in F02-S02, because the server must never write into repositories.
- Binary types, and caps above 5 MB.
- Purging unreferenced blobs (Phase 5).

## Acceptance Criteria

- [ ] A `put_file` of a Markdown file followed by `send` with a part `{"url": "blob:sha256:<blob_id>"}` lets the recipient `get_file` it, with identical bytes and the original filename and media type.
- [ ] A third box that received no message with that blob gets the shared not-found error from `get_file`, identical to the error for a random sha256.
- [ ] A 5 MB + 1 byte upload is rejected, and nothing is written to `blobs/`.
- [ ] An `image/png` upload is rejected with a message listing the allowed types.
- [ ] A file containing a fake `ghp_` token or a PEM private-key header is rejected; the audit row names the pattern type and holds no matched text.
- [ ] A filename of `../../etc/passwd` is stored as `passwd`; `..` alone is rejected.
- [ ] Uploading identical content twice returns the same `blob_id` and leaves one file on disk.
- [ ] `bash factory/checks.sh` passes.

## Test Plan

### Automated

- [ ] `tests/test_blobs.py`: atomic write, dedupe, caps, media types, filename handling.
- [ ] `tests/test_file_handoff.py`: the round trip and the denial, end to end through the MCP client with two or three tokens.
- [ ] Command: `bash factory/checks.sh`.

### Manual (Troy's Mac)

None.

## Tasks

### Backend
- [ ] Write `blobs.py`
- [ ] Register `put_file` and `get_file` in `server.py`
- [ ] Add the blob visibility check (delivered-with or uploaded-by) next to `visible_to` in `mail.py`
- [ ] Reuse the untrusted wrapper from `read` for `get_file`

### Branch and pull request
- [ ] The factory's branch and PR rules apply.

## PR checklist

- [ ] Each acceptance criterion mapped to its test
- [ ] How to verify: `bash factory/checks.sh`
- [ ] Mac-only follow-up: None

## Files likely touched

- `src/postoffice/blobs.py` — new
- `src/postoffice/mail.py`, `src/postoffice/server.py` — visibility and two tools
- `tests/test_blobs.py`, `tests/test_file_handoff.py` — new

## Technical Notes

The visibility query needs the blob ids inside `messages.parts_json`. Either use SQLite's `json_each` over `parts_json`, or add a `message_blobs(message_id, blob_id)` table written by `send`. The second is simpler to query and to index. If you choose it, add it to `schema.sql` with `CREATE TABLE IF NOT EXISTS` and bump `user_version`.

## Blockers

F01-S05 (the read wrapper and the shared not-found error).

---

*Created: 2026-12-04*
