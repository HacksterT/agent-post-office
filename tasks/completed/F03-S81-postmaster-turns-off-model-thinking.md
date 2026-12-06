---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-06
priority: must-have
---

# F03-S81: The postmaster turns off the model's thinking mode

**Feature:** F03 - Parking Lot
**Captured from:** the owner's decision on 2026-12-06, after the first `postoffice postmaster stats` on the live store
**Priority:** Must-Have

## Summary

The postmaster's request to the local model leaves the model's thinking mode on. The configured
model (a Gemma 4 instruct model served by Ollama) then writes about 1,400 tokens of hidden
reasoning before a 46-token verdict. On the live store, 13 of 33 screenings hit the 60-second
`DEADLINE_SECONDS` and were settled `unscreened` / `model timed out`, and the ones that finished
took 13 to 54 seconds. A direct test with the same prompt took 34.0 s with thinking on, and 1.1 to
1.7 s with it off, giving the same verdict. Held tunnel mail waits on this call, and the background
screener runs one letter at a time, so the delay matters on both paths.

Fix: add `"reasoning_effort": "none"` to the chat-completions request body in
`src/postoffice/postmaster.py`. Ollama's OpenAI-compatible endpoint accepts it and then generates
no reasoning. Keep the 60-second deadline.

## Scope

- `postmaster.screen`'s request body gains exactly one key, `"reasoning_effort": "none"`. Every
  other part of the request (fixed prompt, `temperature` 0, the fixed `seed`, `response_format`
  `{"type": "json_object"}`, `stream` false, `Accept-Encoding: identity`, proxy variables ignored,
  the 60-second deadline, the 8192-byte read cap) is unchanged.
- Response handling is unchanged. A `reasoning` field in the response message is ignored, never
  parsed, stored, logged or returned, and only `choices[0].message.content` is judged, as today.
- AGENTS.md (Postmaster section) states the new key and why it is there.

## Out of scope

- Changing the model, the deadline, the prompt or the rules.
- Ollama's native `/api/chat` endpoint or its `think` option: the postmaster keeps using
  `/v1/chat/completions`.
- Keeping the model loaded between letters (`keep_alive`).

## Acceptance Criteria

- [ ] The stub model in the tests records the request body, and a test asserts that it holds
  `"reasoning_effort": "none"` alongside the existing keys and values, unchanged.
- [ ] A stub response whose message carries a `reasoning` field with any text, plus valid
  `content`, gives the verdict from `content` alone, and the reasoning text appears in no
  screenings row, audit row or output.
- [ ] Every existing postmaster, screener and certified-mail test passes unchanged, apart from
  tests that assert the exact request body, which gain the new key.
- [ ] AGENTS.md's Postmaster section lists `reasoning_effort` `none` among the request settings.

## Test Plan

Automated: the new tests above, plus `bash factory/checks.sh`.

Mac check for the owner (not a merge blocker): after merge and a server restart, run
`postoffice postmaster stats` after a few letters. The latency median should fall from about
42 s to a few seconds, with no new `model timed out` rows.

## Tasks

1. Add the key to the request body in `src/postoffice/postmaster.py`.
2. Extend the stub model tests for the request body and for a response with `reasoning`.
3. Update AGENTS.md.
4. Move this story to `tasks/completed/` with `status: completed`.

## Files likely touched

`src/postoffice/postmaster.py`, `tests/test_postmaster.py` (or wherever the stub model's request
is asserted), `AGENTS.md`.

## Blockers

None.
