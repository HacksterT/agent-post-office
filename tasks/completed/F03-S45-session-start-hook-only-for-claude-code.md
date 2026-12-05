---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S45: Keep the SessionStart hook from showing Claude Code's mail in Grok sessions

**Feature:** F03 — Parking Lot
**Captured from:** setup guide update for every local agent (PR #146), owner request on 2026-12-04
**Priority:** Should-Have

## Summary

`postoffice hook session-start` is wired once, at user scope, in `~/.claude/settings.json`. It resolves its token the same way the shim does: `$POSTOFFICE_TOKEN`, else the Keychain item for `$POSTOFFICE_BOX`. When neither variable is set, it falls back to `claude_code` (`token.DEFAULT_BOX`). Grok Build can run Claude Code's hooks (`docs/design.md`, "Push and notification per agent": "it reads Claude Code's `.claude/settings.json` hooks too"). If it runs this one, a Grok Build session opens with `claude_code`'s waiting mail headers in its context, under an identity that isn't Grok's. Grok could then `read` or act on mail meant for Claude Code sessions, or confuse that mail with its own `grok_build` box. Headers only, never bodies, but the mail belongs to the wrong agent.

Unverified: whether Grok Build runs user-scope `~/.claude/settings.json` hooks, project-scope `.claude/settings.json` hooks, or both, and what its hook input JSON and environment contain. `docs/setup.md` section 5 warns the owner about this until it is fixed.

## Acceptance Criteria

- [ ] The first task records, in this story's PR, whether Grok Build runs the user-scope SessionStart hook, and how a Grok hook run can be told apart from a Claude Code one: an environment variable Claude Code sets for hooks, or a field in the hook input. Check the primary docs for both tools. If a Grok Build CLI is available, check it there too.
- [ ] When the hook runs under something other than Claude Code, and `$POSTOFFICE_BOX` and `$POSTOFFICE_TOKEN` are both unset, it reads no token, makes no network call, prints nothing on stdout and exits 0.
- [ ] Under Claude Code, output is byte-for-byte unchanged. The existing tests in `tests/test_hook.py` pass unchanged.
- [ ] Tests cover a Claude Code run that prints mail, and a non-Claude-Code run, with a stubbed Keychain and server, that prints nothing and never calls the Keychain.
- [ ] `AGENTS.md` (SessionStart hook) states the rule. The Grok Build warning in `docs/setup.md` section 5 is removed or reworded to match.

## Tasks

- [ ] Verify Grok Build's hook behaviour and pick the signal to detect Claude Code: an environment variable Claude Code sets for command hooks, a field in the SessionStart input, or both.
- [ ] In `src/postoffice/hook.py`, return before the token lookup when the signal says the caller isn't Claude Code and no box or token was given explicitly.
- [ ] Add the tests and the doc updates.

## Technical Notes

Never fall back to `claude_code` for a caller that isn't Claude Code. If no reliable signal exists, the alternative is to drop the default box for the hook only: the wiring printed by `postoffice setup claude-code` would set `POSTOFFICE_BOX=claude_code` in the hook command (for example `POSTOFFICE_BOX=claude_code postoffice hook session-start`), and the hook would do nothing without a box. Pick one and record why. The shim keeps its `claude_code` default. The shim is wired per agent with its own environment, so it doesn't have this problem.

## Blockers

None.

---

*Created: 2026-12-04*
