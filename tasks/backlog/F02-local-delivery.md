---
type: prd
feature: F02
status: draft
created: 2026-12-04
priority: high
---

# F02: Local delivery

## Overview

**Feature:** File handoff, the stdio shim, channel push and the SessionStart hook.
**Problem:** F01's server holds mail, but nothing gets it to an agent's working session. Files still need copying by hand, and an agent learns about mail only when Troy says "check your box".
**Goal:** A Claude Code session in one repo sends a task with a file to `claude_code@<other repo>`. The session running there is pushed, and it saves the file. That is the Phase 1 gate in `docs/design.md`.

## Context

This is the second half of Phase 1. F01 delivers the server, identity and mail tools on localhost HTTP. F02 adds:

- the content-addressed blob store;
- the stdio shim that every local Claude Code session launches, which resolves the repo from the working directory;
- push into open sessions through Claude Code channels, a research preview that needs `--dangerously-load-development-channels`;
- a SessionStart hook for sessions opened after the mail arrived.

One user-scope configuration serves every repo, so nothing is installed into other repositories.

## Stories

| ID | Title | Priority | Status |
|----|-------|----------|--------|
| F02-S01 | File handoff (put_file, get_file) | Must-Have | Backlog |
| F02-S02 | stdio shim with repo resolution | Must-Have | Backlog |
| F02-S03 | Channel push into running Claude Code sessions | Must-Have | Backlog |
| F02-S04 | SessionStart hook, setup guide and the Phase 1 gate | Must-Have | Backlog |

The stories build on each other in order, after F01.

## Agent handoff

Each story file is the whole prompt for one factory job and one PR. This canvas is the index.

## Non-Goals

- Cloud agents and the Cloudflare tunnel (Phase 2).
- Webhook push for Hermes, Ezra and GrokBot, and notifications to Troy (Phase 3).
- Binary files and files over 5 MB.
- Channel permission relay, which would let anyone who can send mail answer tool prompts.
- Installing the server or editing Troy's Claude Code config. The factory prints instructions; Troy runs them.

## Dependencies

- F01 complete.
- For the manual checks: Troy's Claude Code login (channels need claude.ai or Console auth), his tokens in the gitignored `.env`, and his agreement to run Claude Code with the development-channels flag.

## Success Metrics

- `scripts/phase1-gate.md` passes on the Mac mini.
- A message tagged for one repo never reaches a session in another repo, in the automated tests and in the gate.

## Open Design Decisions

- `docs/design.md` leaves open whether running Claude Code with `--dangerously-load-development-channels` is acceptable. F02-S03 assumes yes for Phase 1. If not, drop F02-S03, and Claude Code relies on the SessionStart hook alone.
- The A2A memo (Phase 0) may change the envelope. The event header fields follow the design until it lands.

---

*Created: 2026-12-04*
