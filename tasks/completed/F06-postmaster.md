---
type: prd
feature: F06
status: completed
created: 2026-12-05
priority: high
---

# F06: Postmaster (v2)

## Overview

**Problem.** Every letter is delivered on sender stamping and a secret-pattern scan alone. Once the tunnel opens (Phase 2), a cloud agent that read a poisoned page can mail a local agent with more reach, and nothing between them reads the letter for intent.

**Goal.** A local model, the postmaster, reads mail against Troy's postal rules. Internal mail is delivered at once and only flagged after the fact, with an alert in the window and on Telegram. Tunnel mail, and mail to tunnel boxes, passes code rules and the postmaster before delivery; a letter that breaks a rule becomes Certified and waits for Troy's 4-digit PIN. The postmaster can flag or hold, never release.

## Context

Decided by Troy on 2026-12-05: internal mail gets a single layer with no hold, because he is the only one running agents on his network; tunnel boxes are known in advance and get the two-layer review with a hold. The design is the "Postmaster (v2)" section of `docs/design.md`; read it before any story. The model is Gemma 4 26B-A8B on the Mini, served on loopback through an OpenAI-compatible endpoint. This feature comes before Phase 2's tunnel work.

## Stories

| ID | Title | Priority | Status |
| --- | --- | --- | --- |
| F06-S01 | Postal rules and the screening call | Must-Have | completed |
| F06-S02 | Screen internal mail after delivery and mark flags in the window | Must-Have | completed |
| F06-S03 | Alerts through an alert command and Telegram | Must-Have | completed |
| F06-S04 | Doors per box and tunnel layer 1 | Must-Have | completed |
| F06-S05 | Troy's release PIN | Must-Have | completed |
| F06-S06 | Certified mail: hold before delivery, release with the PIN | Must-Have | completed |

Build them in order: each one touches files the next one needs. S01 to S03 are useful with no tunnel; S04 to S06 are what Phase 2 waits on.

## Agent handoff

Each story file is the whole prompt for one factory PR. Troy approved the plan on 2026-12-05.

## Non-Goals

- The postmaster never releases, approves, edits or reroutes mail.
- No screening of `check_box`, `read` or `get_file` results; only `send`.
- No cloud model, ever, for screening.
- No change to how receivers treat mail: it stays untrusted data.
- The tunnel itself (Phase 2).

## Dependencies

- Ollama serving `gemma4:26b-a4b-it-q8_0` on loopback (installed; tests stub it).
- F05 merged (the window's admin page and the `admin` kind).

## Success Metrics

- An internal letter that breaks R1 is delivered, and flagged in the window within a minute.
- With the model stopped, internal mail is delivered unchanged and recorded as unscreened.
- A flagged or over-limit tunnel letter is Certified: visible to no recipient until Troy releases it with his PIN, and a rejected one never is.

## Decisions (Troy, 2026-12-05)

- Outbound mail to tunnel boxes is screened too.
- Alerts go to the window and to Telegram, through Ezra's existing bot; the token and chat id are in this repo's `.env`, read only by `scripts/telegram-alert.sh`.
- Starter rules R1 to R6; tunnel limits 20 letters an hour and 100 a day.
- Held mail is Certified and is released only with Troy's 4-digit PIN.
- The model is `gemma4:26b-a4b-it-q8_0` under Ollama on loopback.

---

*Created: 2026-12-05*
