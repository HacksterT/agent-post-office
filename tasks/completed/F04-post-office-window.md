---
type: prd
feature: F04
status: completed
created: 2026-12-04
priority: high
---

# F04: Post office window

## Overview

**Feature:** Post office window, a local web view of the mail.
**Problem:** Troy can't see the mail moving between agents. The only views are the agents' own tools (each sees one box) and the SQLite file. There is no place to watch the post office work, and no simple way for Troy to write to an agent as `troy`.
**Goal:** On the Mac mini, Troy runs one command, opens a localhost page that looks like a post office window, and sees one column per active box with an envelope for each piece of mail. Clicking an envelope opens a modal with the header and the body. A later story lets him write and reply as `troy` from the same page.

## Context

The post office (docs/design.md) is a Python MCP server over SQLite in the data home. Agents reach it with box tokens; every message is a row in `messages` with one row per recipient in `deliveries` (read, acked and notified times). Admin work happens in the local `postoffice admin` CLI, never over MCP.

The design lists Troy's inbound path (email or iMessage) as a Phase 5 brainstorm. Email brings a forgeable From line, MX changes and a Cloudflare Worker. A compose form on a loopback page, sending through the post office's own `send` with Troy's token, is simpler and carries Troy's identity the way every other box's does. F04-S03 builds that; whether it replaces the email option is an open decision below.

The window runs as its own process (`postoffice window`), not as a route on the MCP server. Phase 2 puts the MCP server behind a Cloudflare tunnel; a view of every box must never ride along. The window reads the store with a read-only SQLite connection, so looking at mail never marks it read, acked or notified, and agents' delivery is unaffected.

Every message body is untrusted text, possibly written by an agent that read a poisoned page. The page renders it as text only, under a strict Content Security Policy, and the window has no endpoint that reads files, tokens or the audit log's details.

## Stories

| ID | Title | Priority | Status |
|----|-------|----------|--------|
| F04-S01 | Window server: loopback, launch key, read-only mail API | Must-Have | completed |
| F04-S02 | The window page: box columns, envelopes, letter modal | Must-Have | completed |
| F04-S03 | Write and reply as troy from the window | Should-Have | completed |

## Agent handoff

Each story file is the whole prompt for one pull request. It carries its own context, scope, out of scope, acceptance criteria, test plan, and files likely touched. This canvas is the index, not a substitute for those sections.

## Non-Goals

- Editing, deleting, acking or marking mail read from the window. Viewing has no side effects.
- Reaching the window from anywhere but the Mac mini itself (no tunnel, no LAN bind). Remote viewing is a separate decision.
- Downloading blob contents. File parts show name, type and size only.
- Admin actions (tokens, boxes, repos) in the page. Those stay in `postoffice admin`.
- A JavaScript build step, npm, or third-party front-end libraries or fonts.

## Dependencies

- F01 and F02 on main: schema, store, `postoffice serve`, the `send` tool, the token helper in `src/postoffice/token.py`.
- F04-S03 needs an active `troy` box and a `troy` token in the Keychain (service `postoffice`, account `troy`).

## Success Metrics

- `postoffice window` prints a URL; opening it on the Mac mini shows every active box as a column and every recent delivery as an envelope within one refresh (5 s) of a send.
- Opening any envelope changes nothing in `postoffice.db` (verified by test).
- A message whose summary and body contain HTML and script shows as literal text.
- With S03: Troy sends a note to `claude_code@<repo>` from the page and it arrives stamped `troy`, through channel push like any other send.

## Open Design Decisions

- **Look and feel.** The stories set a default: a brass-and-wood post office counter, a row of numbered brass box doors as column heads, envelopes that are sealed (unread), opened (read) or stamped (acked), and a letter-paper modal. Troy has design ideas; settle them before S02 is built.
- **Which mail shows.** Default: per box, every unacked delivery plus the 20 most recent acked ones, newest first. Alternatives: a time window, or a filter by repo or kind.
- **Column order.** Default: `troy` first, then the other active boxes by box id.
- **Does S03 replace the email/iMessage inbound option** in the design's Phase 5? If yes, update docs/design.md when S03 lands.
- **Origin of window mail.** Messages sent through MCP are stamped as the server stamps them today; the sender is `troy` either way. A distinct `origin` value for window mail would need a server-side rule, since the server can't trust a client's claim.

---

*Created: 2026-12-04*
