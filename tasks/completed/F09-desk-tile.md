---
type: prd
feature: F09
status: completed
created: 2026-12-06
priority: medium
---

# F09: Desk tile

## Overview

**Feature:** A small square on the Mac desktop that shows what is waiting on Troy and opens the
post office window with one click.
**Problem:** Troy learns that mail, a flag or a Certified letter waits on him only by opening the
window or from a Telegram alert. The counts belong in sight all day, and opening the window
needs its start-up link from a terminal.
**Goal:** A tile about the size of a small (2x2) macOS widget on the desktop: letters in Troy's
line, flags to review, Certified letters to sign. It updates when the store changes, and a click
opens the window already admitted.

## Context

Built today, the store already knows all three counts: the window's `troy` column (`<n> in
line`), the Postmaster column's `Flagged, for your information` list and its `<n> to sign`. The
window admits a browser by its launch key, printed once at start and valid for the life of the
process. So the tile app starts the window itself, keeps the key in memory and opens the keyed
link on a click. Each story file is the agent's whole prompt.

## Stories

| ID | Title | Priority | Status |
|----|-------|----------|--------|
| F09-S01 | `postoffice glance`: the counts as one JSON line | Must-Have | completed |
| F09-S02 | The desk tile app shows the counts | Must-Have | completed |
| F09-S03 | The tile runs the window and opens it on a click | Must-Have | completed |

## Agent handoff

Each story file is the whole prompt for one pull request.

## Non-Goals

- No WidgetKit widget: it needs full Xcode, which this Mac doesn't have (Command Line Tools
  only), plus code signing and the system's refresh budget, which delays updates by minutes.
- No mail content on the tile: counts only, never a summary, sender or body.
- No actions from the tile besides opening the window: no ack, release or review.
- No timer polling of the store: the tile reacts to changes in the data home.
- No iOS or menu-bar version.

## Dependencies

- Swift 6 and the Command Line Tools (installed) to build a SwiftPM AppKit app.
- The window (`postoffice window`) and its read-only store views.

## Success Metrics

- A new letter to `troy`, a new flag or a new Certified letter shows on the tile within a few
  seconds, with nothing polling.
- One click on the tile opens the window in the browser, admitted, with no terminal.

## Open Design Decisions

- **Native widget instead.** If Troy installs Xcode later, the same counts (S01) can feed a
  WidgetKit small widget. The tile was chosen because it builds with the tools on this Mac and
  updates at once.
- **Owning the window.** S03 makes the tile the window's owner, so a hand-started `postoffice
  window` on port 7312 conflicts with it. Troy starts the window through the tile from then on.
- **Open counter (F08).** Once F08 is merged, the tile could show the counter open. Left for a
  later story.

---

*Created: 2026-12-06*
