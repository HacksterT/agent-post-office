---
type: prd
feature: F08
status: completed
created: 2026-12-06
priority: high
---

# F08: Open counter

## Overview

**Feature:** Open counter, a PIN toggle that lifts the tunnel holds for 60 minutes.
**Problem:** Every letter to or from `claude_ai` (the tunnel box for every claude.ai chat) waits
for the postmaster's model before delivery, and anything it flags or can't screen waits for
Troy's PIN. While Troy works back and forth between claude.ai and the local agents, that wait and
those signatures interrupt every exchange.
**Goal:** Troy opens the counter with his PIN. For the next 60 minutes tunnel mail is delivered
and pushed at once, then screened after delivery like internal mail, with the flagged alert as
the safety net. The counter closes by itself, or when he closes it.

## Context

The tunnel door's two layers (`docs/design.md`, Postmaster v2): layer 1 code rules (allowed
recipients, note and task only, size and file caps, volume limits) and layer 2, screening before
delivery with Certified holds. Since 2026-12-06 `claude_ai` may write to every box, so most of a
working session's mail crosses the tunnel. The open counter relaxes only layer 2's
screen-before-delivery; layer 1 and the volume limits stay. Each story file is the agent's whole
prompt.

## Stories

| ID | Title | Priority | Status |
|----|-------|----------|--------|
| F08-S01 | Open counter in the store, the server and the CLI | Must-Have | completed |
| F08-S02 | Open counter toggle in the window | Must-Have | completed |

Two stories, not three to six: the feature is one toggle, split only so the server rule and the
window can be reviewed apart. S02 depends on S01.

## Agent handoff

Each story file is the whole prompt for one pull request. It carries its own context, scope, out
of scope, acceptance criteria, test plan, and files likely touched.

## Non-Goals

- No change to layer 1: recipients, kinds, size and file caps and the `put_file` limits stay.
- No change to internal mail or to Troy's own letters, which are never held already.
- Opening the counter does not release letters already Certified; Troy still signs for those.
- Agents can't see, open or close the counter: no MCP tool, header or field reveals it.
- No other duration than 60 minutes, and no schedule.

## Dependencies

- The release PIN (`pin.py`, `postoffice admin set-pin`).
- The postmaster's after-delivery screening and flagged alert, for mail sent while open.

## Success Metrics

- With the counter open, a `claude_ai` send returns as fast as an internal send and is pushed at
  once; with it closed, behavior is unchanged.
- Every open and close is in the audit log, and the counter is closed 60 minutes after opening
  with nothing running to close it.

## Open Design Decisions

- **Volume limits while open.** The stories keep them: a `claude_ai` letter over 20 an hour or
  100 a day is still Certified. That is the guard against a steered cloud session sending in
  bulk. If real sessions hit 20 an hour, raise the limit rather than lift it.
- **The tradeoff.** For 60 minutes a letter from a prompt-injected claude.ai chat reaches its
  recipient before the postmaster reads it, and a flag becomes an alert after the fact instead
  of a hold. The window shows the counter open the whole time so it is never left open by
  accident.
- **Alert on open.** Not in scope. A Telegram ping when the counter opens would catch a PIN used
  by someone else, at the cost of a ping Troy causes himself every time.

---

*Created: 2026-12-06*
