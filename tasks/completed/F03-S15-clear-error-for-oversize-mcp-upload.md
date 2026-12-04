---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S15: Make the MCP upload limit match the 5 MB file cap

**Feature:** F03 — Parking Lot
**Captured from:** factory job 013-f02-s01-file-handoff (#7, PR pending), decision.md For the human and round-1/review-code.md Notes
**Priority:** Should-Have

## Summary

`put_file` caps decoded content at 5 MB (`FILE_MAX_BYTES`), and the store enforces it. Over MCP, the SDK's 4 MiB request-body limit returns HTTP 413 first, so the real cap for a `base64` upload is about 3 MiB (base64 adds a third), and an agent sees a transport error rather than the size error that names the limit. Agents need either a cap that matches what the transport accepts or an error that tells them the real limit.

## Acceptance Criteria

- [ ] An upload whose decoded size is between the effective transport limit and 5 MB either succeeds, or fails with an error that states the real maximum, never a bare 413.
- [ ] The documented cap (`docs/design.md` and the `put_file` tool description) states the same number the server enforces.
- [ ] A test through the MCP client covers an upload just under and just over the limit.
- [ ] `bash factory/checks.sh` passes.

## Tasks

- [ ] Decide the single cap (lower `FILE_MAX_BYTES` or raise the transport limit) and apply it in one place.
- [ ] Update the tool description and docs to match.
- [ ] Add the boundary tests.

## Technical Notes

Coordinate with F03-S10 (request body size limit): both touch the body limit, so do them together or in order, not independently.

## Blockers

F02-S01 (`put_file`) must be merged first.

---

*Created: 2026-12-04*
