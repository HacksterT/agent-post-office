---
type: story
feature: F05
status: completed
created: 2026-12-05
priority: medium
---

# F05-S07: Write one letter to several boxes from the window

**Feature:** F05 — Admin page in the post office window
**Priority:** Should-Have

## Summary

The window's compose modal has a single-choice To select, so the owner can write to only one box per letter. The post office's `send` tool already takes a list of recipients and makes one delivery per recipient. Let the owner pick one or more boxes in To and send them one letter, as agents already can.

## Context

`send` in `src/postoffice/server.py` takes `to` as a box id, `box@repo`, or a list of those; `mail.py` writes one message and one delivery per recipient, and each recipient reads and acks its own copy. The window's compose modal (`src/postoffice/window/index.html`, `window.js`) has `<select id="compose-to">` filled from `/api/boxes`, and `POST /api/send` (`send_arguments` in `src/postoffice/window.py`) requires `to` to be a string. A reply prefills To with the sender's box.

## Scope

- Compose: To becomes a group of checkboxes, one per active box, inside a `<fieldset>` with a `<legend>To</legend>`, so it is keyboard and screen-reader usable. At least one must be ticked to send; with none ticked, the modal shows a message next to the group and does not post. A reply ticks the sender's box only.
- `POST /api/send`: `to` is a string or a non-empty list of distinct strings, at most 16. Anything else gets 400 with a fixed text, before the Keychain is read. The list is passed to `send` as is. All other guards, limits and errors stay as they are.
- The chosen Repo and Kind apply to every recipient. A server `repo_required` for any recipient comes back as today, with `repos`, and nothing is sent.
- Docs: `AGENTS.md` (Window) says `to` may be a list and the compose modal can address several boxes.

## Out of Scope

- Reply-all. A reply still goes to the sender only.
- Per-recipient repos (`box@repo` entries) from the window.
- Changes to `send`, delivery, `check_box` or the CLI.

## Acceptance Criteria

- [ ] Ticking two boxes and sending gives one `message_id` and one delivery for each box; each box's column shows the letter.
- [ ] Sending with no box ticked shows an inline message and makes no request.
- [ ] Replying ticks only the original sender.
- [ ] `POST /api/send` with `to` as a list of strings succeeds; an empty list, a non-string item, a duplicate, or more than 16 items gets 400 and the Keychain is not read.
- [ ] A string `to` still works unchanged.
- [ ] Every existing `/api/send` guard test still passes.

## Test Plan

Automated: `send_arguments` tests for the list forms and refusals; window send tests with a stubbed server checking the arguments passed to `send`; static tests for the fieldset. The builder runs the window on its assigned port with a temporary home, sends one letter to two boxes, and attaches a screenshot. Manual on the Mac: none.

## Tasks

- [ ] Accept and check a list `to` in `send_arguments`.
- [ ] Replace the To select with a checkbox fieldset; send the ticked boxes.
- [ ] Reply prefill ticks the sender.
- [ ] Tests and `AGENTS.md`.

## Files Likely Touched

`src/postoffice/window.py`, `src/postoffice/window/index.html`, `src/postoffice/window/window.js`, `src/postoffice/window/window.css`, window tests, `AGENTS.md`.

## Technical Notes

Build boxes with `textContent` and the existing palette and focus rules (`factory/policy.md`, UI). The CSP stays as it is.

## Blockers

Runs after F05-S06: S05, S06 and S07 all change `window.js`.
