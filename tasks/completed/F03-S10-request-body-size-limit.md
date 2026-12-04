---
type: parking-lot-item
feature: F03
status: rejected
created: 2026-12-04
priority: nice-to-have
---

# F03-S10: Limit the HTTP request body size before parsing

**Feature:** F03 — Parking Lot
**Captured from:** factory job 008-f01-s04-send-and (#5, PR #33), round-1/review-security.md Note 4
**Priority:** Nice-to-Have

## Summary

`mail.send` shape-checks and serialises `parts` before the 64 KB size cap applies, and the HTTP layer sets no request body limit. An authenticated caller can send a very large `parts` list and cost memory and CPU before the rejection. Only token holders can do this, but it should be closed before Phase 2 tunnel exposure.

## Acceptance Criteria

- [ ] A request body over a fixed limit (comfortably above the 65536-byte message cap, to allow JSON overhead) is rejected with HTTP 413 before the JSON is parsed.
- [ ] A normal maximum-size send (65536 bytes of summary plus parts) still succeeds.
- [ ] A test posts an oversized body and asserts the 413 and that nothing is written.

## Tasks

- [ ] Add the limit in `AuthMiddleware` or the uvicorn configuration, checking `Content-Length` and the streamed size.
- [ ] Add the tests in `tests/test_server.py`.

## Technical Notes

`src/postoffice/server.py`. File uploads (`put_file`, F02-S01) may need a larger limit on their own path; keep the limit configurable per route if so.

## Blockers

Needs PR #33 (F01-S04) merged.

---

*Created: 2026-12-04*
