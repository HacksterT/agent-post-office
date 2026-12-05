---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S22: Bound the /events subscriber queues and streams per box

**Feature:** F03 — Parking Lot
**Captured from:** factory job 017-f02-s03-channel-push (#9), round-2/review-security.md Notes (round 1 note on unbounded queues)
**Priority:** Should-Have

## Summary

Each `/events` subscriber has an unbounded queue and a box can open any number of streams. A stalled or abusive client holding a stream open while mail is sent makes the server's memory grow without limit. This is tolerable while the server is loopback-only, but the bound should exist before anything widens exposure.

## Acceptance Criteria

- [x] A subscriber whose queue exceeds a fixed bound is dropped (its stream ends) rather than growing memory; the shim's reconnect and replay catch it up.
- [x] A box opening more than a fixed number of concurrent streams gets a refusal on the extra ones, and existing streams are unaffected.
- [x] `bash factory/checks.sh` passes, with tests for both limits.

## Tasks

- [x] Give the hub's subscriber queues a max size and end the stream on overflow, leaving `notified_at` NULL for undelivered mail.
- [x] Add a per-box concurrent stream cap in `src/postoffice/events.py`.
- [x] Add tests in `tests/test_events.py`.

## Technical Notes

Dropping on overflow must not set `notified_at` for events never written, so replay still covers them. `/events` must stay off the tunnel.

## Blockers

Needs the F02-S03 PR (job 017, issue #9) merged first: `src/postoffice/events.py` and the shim channel consumer are not on `main` until then.

---

*Created: 2026-12-04*
