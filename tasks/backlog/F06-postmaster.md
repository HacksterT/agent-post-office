---
type: prd
feature: F06
status: draft
created: 2026-12-05
priority: high
---

# F06: Postmaster (v2)

## Overview

**Problem.** Every letter is delivered on sender stamping and a secret-pattern scan alone. Once the tunnel opens (Phase 2), a cloud agent that read a poisoned page can mail a local agent with more reach, and nothing between them reads the letter for intent.

**Goal.** A local model, the postmaster, reads mail against Troy's postal rules. Internal mail is delivered at once and only flagged after the fact, with an alert. Tunnel mail passes code rules and the postmaster before delivery, and a flagged letter is held as certified mail until Troy releases it. The postmaster can flag or hold, never release.

## Context

Decided by Troy on 2026-12-05: internal mail gets a single layer with no hold, because he is the only one running agents on his network; tunnel boxes are known in advance and get the two-layer review with a hold. The design is the "Postmaster (v2)" section of `docs/design.md`; read it before any story. The model is Gemma 4 26B-A8B on the Mini, served on loopback through an OpenAI-compatible endpoint. This feature comes before Phase 2's tunnel work.

## Stories

| ID | Title | Priority | Status |
| --- | --- | --- | --- |
| F06-S01 | Postal rules and the screening call | Must-Have | draft |
| F06-S02 | Screen internal mail after delivery and mark flags in the window | Must-Have | draft |
| F06-S03 | Telegram alerts for flags | Should-Have | draft |
| F06-S04 | Doors per box and tunnel layer 1 | Must-Have | draft |
| F06-S05 | Certified mail: hold, then release or reject from the window | Must-Have | draft |

S01 and S02 are useful with no tunnel. S04 and S05 are what Phase 2 waits on. S03 is independent once S02 lands.

## Agent handoff

Each story file is the whole prompt for one factory PR. Not filed as issues yet: Troy reviews this plan first.

## Non-Goals

- The postmaster never releases, approves, edits or reroutes mail.
- No screening of `check_box`, `read` or `get_file` results; only `send`.
- No cloud model, ever, for screening.
- No change to how receivers treat mail: it stays untrusted data.
- The tunnel itself (Phase 2).

## Dependencies

- A local OpenAI-compatible endpoint serving Gemma on loopback (Troy's setup; tests stub it).
- F05 merged (the window's admin page and the `admin` kind).

## Success Metrics

- An internal letter that breaks R1 is delivered, and flagged in the window within a minute.
- With the model stopped, internal mail is delivered unchanged and recorded as unscreened.
- A tunnel letter that breaks any layer-1 rule or is flagged is visible to no recipient until Troy releases it, and a rejected one never is.

## Open Design Decisions

- Screen outbound mail to tunnel boxes too (recommended) or inbound only.
- Telegram, or the window only, for alerts at first.
- The starter rules R1 to R6 and the tunnel rate (30 letters an hour).
- Which local server runs Gemma, and whether it is always on.

---

*Created: 2026-12-05*
