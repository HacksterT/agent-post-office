---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-06
priority: should-have
---

# F03-S75: Isolate held-send screening in its own thread limiter

**Feature:** F03 - Parking Lot
**Captured from:** factory job 092-f06-s06-certified-mail (#215, PR #259), round-1/review-security.md Notes 2
**Priority:** Should-Have

## Summary

Each held send runs `screen_held` in an anyio worker thread for up to 60 seconds (`server.py`, `anyio.to_thread.run_sync`), drawing on the default limiter of 40 threads that the server's other thread work shares. An internal box sending to `duet` has no volume limit, so a misbehaving local agent can fill the pool and stall other tools for a minute at a time. Impact is availability only.

## Acceptance Criteria

- [x] Held screening uses a dedicated `anyio.CapacityLimiter` (a small fixed size), not the default limiter.
- [x] A test starts more held sends than the limiter allows against a slow stub model and shows that `check_box` and `whoami` calls still answer promptly.
- [x] Sends beyond the limiter wait or fail closed (Certified), never delivered unscreened.

## Tasks

- [x] Create the limiter at app start and pass it as `limiter=` to the held-screening `run_sync` call.
- [x] Add the concurrency test.
- [x] Note the limit in AGENTS.md (Dev server held sends).

## Technical Notes

A queued held send still must end held or delivered by the same rules as now; waiting for the limiter counts toward the client deadline (see F03-S74).

## Blockers

None.

---

*Created: 2026-12-06*
