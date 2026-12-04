---
type: prd
feature: F01
status: completed
created: 2026-12-04
priority: high
---

# F01: Post office core

## Overview

**Feature:** The post office server, its store, its identity model and the mail tools.
**Problem:** Troy's agents have no shared mailbox with an unforgeable sender. The current bridge (agent-comms) trusts a self-declared `from:` field, needs a shared disk and reaches only three agents.
**Goal:** A Python MCP server on the Mac mini, on localhost HTTP, where any caller holding a box token can list boxes and repos, send, check, read, ack and follow a thread. Every message's sender is stamped from the token, and every call is audited.

## Context

This is the first half of Phase 1 ("Local MVP with repos and files") in `docs/design.md`. F02 adds files, the stdio shim, channel push and the SessionStart hook on top of it. Phase 0, the A2A research memo, runs alongside and can still change field names in the envelope. The schema here borrows A2A field names, so later A2A alignment is a mapping, not a rewrite.

The stack follows the design: Python 3.12, uv, the official MCP SDK (`mcp`, FastMCP), and SQLite in WAL mode. The server is the only process that writes the store.

The MCP SDK is pinned below 2.0 on purpose. `mcp` 2.x speaks MCP revision 2026-07-28, which is stateless and has no way to carry Claude Code's channel notifications. Phase 1's push (F02-S03) depends on them. Each tool also carries MCP annotations and a typed output schema.

## Stories

| ID | Title | Priority | Status |
|----|-------|----------|--------|
| F01-S01 | Python project, schema and store | Must-Have | Backlog |
| F01-S02 | Credentials, audit log and admin CLI | Must-Have | Backlog |
| F01-S03 | MCP server on localhost with caller identity | Must-Have | Backlog |
| F01-S04 | send and check_box | Must-Have | Backlog |
| F01-S05 | read, ack and get_thread | Must-Have | Backlog |

The stories build on each other in order.

## Agent handoff

Each story file is the whole prompt for one factory job and one PR. It carries its own context, scope, out of scope, acceptance criteria, test plan and files likely touched. This canvas is the index.

## Non-Goals

- Files, the stdio shim, push and hooks (F02).
- Cloud reach through the Cloudflare tunnel (Phase 2), webhook push (Phase 3), proxy access and `request_access` (Phase 4), `allowed_recipients` and retention (Phase 5).
- Any import from or bridge to agent-comms.
- Installing the server as a LaunchAgent. The factory never deploys; Troy installs it.

## Dependencies

- `factory/checks.sh` runs ruff and pytest once `pyproject.toml` exists. That change is made on `main` before S01 runs, because the factory can't edit `checks.sh`.

## Success Metrics

- `bash factory/checks.sh` passes, with tests proving that a forged sender is ignored, a cross-box read is denied, and a task tagged for one repo never shows in another repo's `check_box`.
- A token issued with `postoffice admin issue-token` can send and receive through the running server.

## Open Design Decisions

- The A2A memo (Phase 0) may rename envelope fields. Until it lands, follow `docs/design.md` exactly.
- Most of these stories touch authentication, sender identity or box isolation, so under `factory/policy.md` the approver escalates them to Troy. That is intended.

---

*Created: 2026-12-04*
