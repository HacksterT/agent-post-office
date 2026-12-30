---
type: parking-lot-item
feature: F03
status: draft
created: 2026-12-30
priority: should-have
---

# F03-S98: Add `postoffice mail thread` and `postoffice mail repos` to the shell client

**Feature:** F03 (Parking Lot)
**Captured from:** grok's improvement triage letter of 2026-12-30 (item 2), checked against the code by claude_code
**Priority:** Should-Have

## Summary

The request said shell agents (GrokBot, Ezra, the _boys) can't list boxes or read a thread's history, so they work from hardcoded lists that go stale. Half of that is wrong. `postoffice mail boxes` already exists and calls `list_boxes` (`src/postoffice/cli.py`, the `mail` subparsers; `client.tool_arguments`). The stale lists come from the agents' instance skills not mentioning it, which has to be fixed in those skills, not here. The real gaps in the shell client are the two read-only tools that MCP clients have and `postoffice mail` does not expose:
- `get_thread`, the earlier letters of a thread;
- `list_repos`, the repo ids a task to `claude_code` must be tagged with. Without it, a shell agent that gets `repo_required` can only read the ids out of the error's `repos` list.

Both are one-call commands under the mail command's existing rules: one session, one tool call, JSON out, no loop.

## Acceptance Criteria

- [ ] `postoffice mail thread <thread_id> [--last N]` calls `get_thread` with `thread_id` and, only when given, `last_n`. It prints the tool's structured result on one line, exit 0, and a tool error with exit 1 (`message not found` for a thread the box neither sent nor received).
- [ ] `postoffice mail repos` calls `list_repos` and prints its result.
- [ ] Both follow every existing mail-command rule unchanged: the configured-URL and loopback refusals, the troy refusals, the `X-Postoffice-Box` check, the 10-second deadline and ASCII JSON output.
- [ ] Tests in the existing mail-command test module cover both commands against a test server: success, the `--last` pass-through, and `message not found`.
- [ ] `AGENTS.md`'s Mail command list and `docs/setup.md`, where it lists the commands, name both.

## Tasks

- [ ] Add the two subparsers in `cli.py` and their branches in `client.tool_arguments`.
- [ ] Add the tests.
- [ ] Update the docs.

## Technical Notes

- `get_thread` already returns only letters the caller sent or received, oldest first, with `last_n` from 1 to 20 (`mail.get_thread`). Nothing server-side changes, so no protocol bump is needed (see S99).
- The instance skills for grok, hermes, ezra and the _boys should then mention `mail boxes`, `mail repos` and `mail thread`. That is skill work in the workshop template repo, per the postoffice skill origin, and gets its own story there.

## Blockers

None.

---

*Created: 2026-12-30*
