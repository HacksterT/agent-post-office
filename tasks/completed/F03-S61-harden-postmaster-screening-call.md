---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-05
priority: must-have
---

# F03-S61: Harden the postmaster screening call before it goes on the send path

**Feature:** F03 - Parking Lot
**Captured from:** factory job 076-f06-s01-postal-rules (#210), round-1/review-security.md Notes 1 to 5, and decision.md Summary
**Priority:** Must-Have

## Summary

F06-S01 added `postmaster.screen` (`src/postoffice/postmaster.py`), which sends a letter to a loopback Ollama model and records a verdict in `screenings`. Nothing calls it yet. Once F06-S02 and later stories wire it into send, five gaps become real: a padded letter can push the rules out of the model's context, a self-contradicting `clear` is trusted, the response body is read without a cap, re-screening can overwrite held statuses, and only the configured model name is checked for cloud models. This story closes them. It must be built before F06-S02.

## Acceptance Criteria

- [ ] The serialized letter block put into the prompt has a fixed byte cap, with a total cap on file content from `url` parts. A letter over the cap is recorded as `flagged` with the fixed reason `letter too long to screen`, never `unscreened`, and no request is sent for it.
- [ ] A model answer with verdict `clear` that lists any rule id is recorded as `flagged` (reason `unparseable verdict`).
- [ ] The model response body is read with a cap of a few KiB. An answer over the cap is recorded as `flagged` / `unparseable verdict`.
- [ ] Re-screening a delivery whose existing `screenings` status is not one of `queued`, `clear`, `flagged` or `unscreened` leaves that row unchanged (a `certified`, `released` or `rejected` row is never overwritten), and a test proves it.
- [ ] A 200 response whose reported `model` ends in `:cloud` or `-cloud` is refused like a configured cloud name (`unscreened`, nothing sent onward). `AGENTS.md` says that aliases of cloud models are not otherwise detected.
- [ ] Each case has a test using the in-process stub, a temporary data home and no real Ollama, Keychain, `~/PostOffice` or `~/.config/postoffice`.

## Tasks

- [ ] Add the letter-block cap and file-content cap in `build_prompt` / `screen`, with the fixed reason.
- [ ] Treat `clear` with rule ids as `flagged` in the answer parsing.
- [ ] Read the response as a capped stream in `_post`.
- [ ] Restrict the `screenings` upsert to rows in `queued`, `clear`, `flagged` or `unscreened`.
- [ ] Check the response's reported model against `CLOUD_SUFFIXES`.
- [ ] Update the Postmaster section of `AGENTS.md` and add tests.

## Technical Notes

The review's reasoning: Ollama may truncate an over-long prompt and keep its tail (not verified against the current version), which would leave only the letter's own text and the closing instruction. The design accepts that a fooled `clear` grants only delivery, but on the tunnel door it would defeat layer 2. A suggested letter cap is 32 KiB, matching the tunnel text cap. A 64 KiB `parts_json` budget with up to 16 KiB per `url` part can otherwise give a multi-megabyte prompt.

## Blockers

None. It blocks F06-S02 (build this first).

---

*Created: 2026-12-05*
