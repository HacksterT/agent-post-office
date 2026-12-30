---
type: parking-lot-item
feature: F03
status: draft
created: 2026-12-30
priority: should-have
---

# F03-S100: Make Troy's box the "needs Troy" queue: reply-wanted letters to troy, no new kind

**Feature:** F03 (Parking Lot)
**Captured from:** grok's improvement triage letter of 2026-12-30 (item 4), checked against the code by claude_code
**Priority:** Should-Have

## Summary

Bots ask Troy for decisions in their own chats, so his decisions are scattered. The request proposes a new `kind=decision` that Grok Boy would turn into Rounds cards. A new kind is the wrong tool here.
- Kinds are fixed (`mail.SENDABLE_KINDS` is `note`, `task`, `admin`), and the tunnel's layer 1 rules, the window's tags and every skill depend on that list.
- Troy's box already is the one queue. Letters to `troy` land on his counter, in the attention strip and in the tile's `In line` count.
- The flag "this needs an answer" already exists as `response_expected`.
- Grok Boy, or any agent, cannot read Troy's box. Only the window reads it, by design, so a bot can't build cards from it without a rights change I won't make.

What is actually missing is in the window:
- it never shows `response_expected` (there is no reference to it in `window.js`);
- Troy can't set it when he writes (`OPTIONAL_SEND_FIELDS` is `repo` and `in_reply_to`);
- nothing counts letters still waiting on his reply.

So "needs Troy" is defined as a letter to `troy` with `response_expected` set that he owes a reply on, using S97's owed rule. The window and the tile surface it, and the bots' instance skills say: send decisions to `troy` with `--response-expected`, never ask in chat.

## Acceptance Criteria

- [ ] Every envelope whose letter has `response_expected` true shows a `Reply wanted` tag. It is a perforated tag like the others, on `--stamp-red`, and its button label adds `, reply wanted`. It stays until a reply exists (S97's owed rule), then reads `Answered`.
- [ ] The attention strip gains `Needs your answer <n>` (troy's owed letters, any age) ahead of `To sign`. It focuses troy's column.
- [ ] glance gains `"to_answer": <n>`, troy's owed count at any age. The tile's `In line` row is joined by a `To answer` row with the same red light rule. Rebuild the tile with `scripts/install-desk-tile.sh`.
- [ ] The compose modal gains a `Reply wanted` checkbox. `/api/send` accepts an optional boolean `response_expected` (400 `response_expected must be true or false.` otherwise) and passes it to the server's `send`. Reply leaves it unticked.
- [ ] Replying from the window to a reply-wanted letter clears it from `Needs your answer` with no extra step, because the reply is in the thread.
- [ ] Tests cover the `/api/send` field, the glance key and the owed-by-troy count. The UI states are checked in the browser.
- [ ] `AGENTS.md` (Window, Glance, Desk tile) is updated.

## Tasks

- [ ] Add the window tag, the attention item and the compose checkbox, plus the `/api/send` field.
- [ ] Add `to_answer` to glance and the tile row.
- [ ] Add the tests and the docs.

## Technical Notes

- This reuses S97's owed query with `recipient_box = 'troy'`. Don't build it twice.
- Rounds cards: if Troy wants a card per decision, the sender adds the Rounds bot's box as a second recipient on the same letter, so it is one letter and one thread, and the card links the message id. That is a convention in the bots' skills, not post office code, and it needs no new rights. Which box is "Grok Boy" is not settled: the active boxes are `cortivus_boy`, `repo_boy` and `sysops_boy`, and there is no `grok_boy`.
- Skill wording, for the workshop template story: "Anything Troy must decide goes to `troy` with response_expected; never ask him in chat."

## Blockers

F03-S97 (the owed rule and query).

---

*Created: 2026-12-30*
