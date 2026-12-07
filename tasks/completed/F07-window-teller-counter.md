---
type: prd
feature: F07
status: completed
created: 2026-12-06
priority: medium
---

# F07: Window as a teller counter

## Overview

**Problem.** The window reads as a lobby of PO box doors, handled mail lingers by count instead of
time, envelopes cut their summaries short and crowd their marks, focus is hard to see on wood, and
Certified mail looks like everything else.

**Goal.** A brass-and-wood teller counter (look A): handled mail folds into a drawer and leaves
after 8 hours, envelopes read cleanly, focus is visible, and Certified mail is a signature counter.

## Context

From Design Boy's window design review v1 (2026-12-06), forwarded by grok, with Troy's decisions:
8-hour hold, look A with condensed sign type. Each story file is the agent's whole prompt.

## Stories

| ID | Title | Priority | Status |
| --- | --- | --- | --- |
| F07-S01 | Handled mail collapses into a drawer and leaves after 8 hours | Must-Have | draft |
| F07-S02 | Envelopes show their summary and marks in fixed places | Should-Have | draft |
| F07-S03 | Visible focus on wood and a grid that uses wide screens | Should-Have | draft |
| F07-S04 | Each box's column becomes a teller window (look A) | Should-Have | draft |
| F07-S05 | Certified mail looks and reads like a signature counter | Should-Have | draft |

## Non-Goals

Look B (modern USPS colors), any USPS trademark, changes to the MCP server, mail rules or the admin
API.

## Dependencies

None outside the window. Stories touch the same three static files, so the factory builds them
one after another in this order.

## Success Metrics

Troy can see who is waiting at each window, handled mail is gone by the next morning, and every
control is visible under keyboard focus.

## Open Design Decisions

None: Troy decided the hold time and the look on 2026-12-06.
