---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-05
priority: should-have
---

# F03-S62: Cap the postmaster response before it is decompressed

**Feature:** F03 - Parking Lot
**Captured from:** factory job 079-f03-s61-harden-the (#226), round-1/review-security.md Notes
**Priority:** Should-Have

## Summary

`postmaster._post` (`src/postoffice/postmaster.py`) reads the model response with `response.aiter_bytes()`, which yields decoded content. A gzip- or deflate-encoded 200 can expand a single raw chunk far past `RESPONSE_MAX_BYTES` (8192) before the size check runs, so the cap bounds the bytes kept but not the peak memory of one decompressed chunk. The endpoint is a loopback model the owner configures, so the risk is low, but the cap should hold as written before screening goes on the send path.

## Acceptance Criteria

- [x] The screening request asks for an uncompressed body (`Accept-Encoding: identity`), or the read counts raw bytes (`aiter_raw()`), so no single chunk larger than the cap is decoded in memory.
- [x] A test using the in-process stub, a temporary data home and no real Ollama sends a gzip-encoded 200 whose decoded size is far over `RESPONSE_MAX_BYTES` and sees it recorded as `flagged` / `unparseable verdict` without the decoded body being held.
- [x] Existing cap tests (8192 parses, 8193 flagged, endless body cut) still pass.

## Tasks

- [x] Change the request headers or the read loop in `_post`.
- [x] Add the gzip test.

## Technical Notes

Do not change the cap value, the prompt or the deadline.

## Blockers

None.

---

*Created: 2026-12-05*
