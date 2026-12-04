---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S19: Refuse save_to over agent and tool configuration files

**Feature:** F03 — Parking Lot
**Captured from:** factory job 016-f02-s02-stdio-shim (#8, PR #57), round-1/review-security.md Notes 2
**Priority:** Should-Have

## Summary

`get_file(save_to=..., overwrite=true)` writes received (untrusted) content anywhere inside the repo outside `.git`. That includes files that change what runs or what an agent may do: `.claude/settings.json`, `.mcp.json`, `.envrc`, `.husky/*` and `.github/workflows/*`. An agent following injected instructions in a message could widen its own permissions or plant hooks for the next session. Claude Code confirms its own Write tool's edits to `.claude/`, but a user who allow-lists `get_file` skips that check.

## Acceptance Criteria

- [ ] `save_to` targets under `.claude/`, `.mcp.json`, `.envrc`, `.husky/` and `.github/workflows/` are refused, with or without `overwrite`, and nothing is written.
- [ ] The refusal message names the rule, and the tool's `save_to` description mentions the protected paths.
- [ ] Ordinary paths such as `docs/received.md` still work.
- [ ] `bash factory/checks.sh` passes, with a test per protected path.

## Tasks

- [ ] Add a small constant deny list to `src/postoffice/shim.py` and enforce it in `resolve_save_to` (case-insensitive, on the repo-relative resolved path).
- [ ] Update the `get_file` description paragraph.
- [ ] Add the tests.

## Technical Notes

The reviewer's alternative is to always refuse overwrite of dotfiles. Choose the deny list unless it proves too narrow.

Owner decisions on #60 (Dec 4, 2026): `CLAUDE.md` and `AGENTS.md` are refused at any depth, and so is a `.claude/` directory at any depth (for example `src/foo/.claude/settings.json`). `.mcp.json`, `.envrc`, `.husky/` and `.github/workflows/` stay top level only.

## Blockers

None.

---

*Created: 2026-12-04*
