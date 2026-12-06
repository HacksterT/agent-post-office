---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-06
priority: should-have
---

# F03-S82: `postoffice mail boxes` lists the boxes for shell agents

**Feature:** F03 - Parking Lot
**Captured from:** the owner's decision on 2026-12-06: no file should have to hold the list of boxes
**Priority:** Should-Have

## Summary

MCP agents call `list_boxes` to see who they can write to. Shell agents (GrokBot, Cortivus Boy,
Repo Boy, Sysops Boy, and Ezra later) use `postoffice mail`, which has no such command. So their
skill copy has to carry a hand-kept list of boxes, and it goes stale whenever the owner adds a
box. Add `postoffice mail boxes`: one call to the existing `list_boxes` tool, printed the same way
as every other mail command. Then the skill tells shell agents to run it, and no file needs a box
list.

## Scope

- `postoffice mail boxes` calls the server's `list_boxes` tool once and prints its structured
  result as one line of JSON on stdout, exit 0, under the same rules as the other mail commands:
  the configured URL only, the `--server` check, the loopback-only host check, the troy refusal,
  the token lookup, the 10-second deadline, and the same exit 1 and exit 2 texts. It takes no
  options besides `--server`.
- `client.py`'s command-to-tool map gains `boxes` → `list_boxes`. No server change.
- AGENTS.md's Mail command section lists the new command.
- `postoffice mail --help` lists it.

## Out of scope

- A shell command for `list_repos` or `get_thread`.
- Any change to what `list_boxes` returns.
- The skill template, which lives in the workshop repo; the owner's agent updates it after merge.

## Acceptance Criteria

- [ ] Against a test server with boxes `claude_code`, `grok` and `troy`, `postoffice mail boxes` run as `grok` exits 0 and prints one line of JSON whose content equals the server's `list_boxes` result.
- [ ] `POSTOFFICE_BOX=troy postoffice mail boxes` exits 2 with the existing troy refusal line, before any token is read or connection made.
- [ ] `--server` naming another URL is refused with the existing line, before the token is read.
- [ ] With no token, it exits 2 with the existing no-token line and makes no connection.
- [ ] `postoffice mail --help` lists `boxes`.
- [ ] AGENTS.md's Mail command section lists `boxes`.

## Test Plan

Automated: add tests beside the existing `tests/test_mail_cli.py` cases, reusing its server and
token fixtures, plus `bash factory/checks.sh`. No Mac-only check.

## Tasks

1. Add `boxes` to the mail parser in `src/postoffice/cli.py` and the tool map in `src/postoffice/client.py`.
2. Add the tests.
3. Update AGENTS.md.
4. Move this story to `tasks/completed/` with `status: completed`.

## Files likely touched

`src/postoffice/cli.py`, `src/postoffice/client.py`, `tests/test_mail_cli.py`, `AGENTS.md`.

## Blockers

None.
