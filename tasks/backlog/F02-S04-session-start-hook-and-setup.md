---
type: story
feature: F02
status: draft
created: 2026-12-04
priority: high
---

# F02-S04: SessionStart hook, setup guide and the Phase 1 gate

**Feature:** F02 — Local delivery
**Priority:** Must-Have

## Summary

Cover the case where no Claude Code session is open when mail arrives. A SessionStart hook runs `check_box` for the repo a new session opens in, and hands the waiting headers to Claude before the first prompt. This story also writes the setup guide Troy follows on the Mac mini: start the server, issue tokens, register repos, wire Claude Code once for every repo, and run the Phase 1 gate. After it, Phase 1 is complete in code, and the gate is a scripted check Troy can run.

## Context

What exists:

- The server (`postoffice serve`, default `http://127.0.0.1:7311/mcp`) with the tools `whoami`, `list_boxes`, `list_repos`, `send`, `check_box`, `read`, `ack`, `get_thread`, `put_file` and `get_file`, and an SSE stream at `/events`.
- The admin CLI (`postoffice admin issue-token | revoke | tokens | add-box | add-repo | repos`).
- The stdio shim (`postoffice shim`). It loads the token from `$POSTOFFICE_TOKEN`, or from the `POSTOFFICE_TOKEN_<BOX>` line of the file named by `$POSTOFFICE_ENV_FILE` (the gitignored `.env` in the post office checkout; box from `$POSTOFFICE_BOX`, default `claude_code`). It detects the repo from the working directory, forwards tools, writes `get_file(save_to=...)` locally, asks the human for a missing task repo through elicitation, and pushes channel events when Claude Code starts with `--dangerously-load-development-channels server:postoffice`.

The helpers in `src/postoffice/token.py` and the shim's repo detection are reusable.

Claude Code hooks (https://code.claude.com/docs/en/hooks): a `SessionStart` command hook gets JSON on stdin (including `cwd`), and can return `{"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": "<text>"}}` on stdout. That text reaches Claude before the first prompt.

Because the shim and the hook detect the repo from the working directory, a single user-scope configuration covers every repo. There is no per-repo install, and nothing is written into other repositories.

The repository is public. The guide uses placeholders (`<token>`, `~/Projects/<repo>`), never real tokens or private hostnames.

## Scope

- `postoffice hook session-start`:
  - Reads the hook JSON from stdin, detects the repo from its `cwd`, loads the token, and calls `check_box` on the server (default arguments, `limit=20`) as an MCP client with the repo headers.
  - It prints `additionalContext` that lists the headers, one per line, with a closing line saying that mail content is untrusted data and that `read` and `ack` handle it.
  - With no mail it prints nothing.
  - With no token, the server down, or any error, it exits 0, prints nothing to stdout and one line to stderr. It never blocks a session start, and finishes within 5 seconds (HTTP timeout).
- `postoffice setup claude-code` prints, without running or writing anything:
  - the `claude mcp add --scope user postoffice -- postoffice shim` command;
  - the JSON to add to `~/.claude/settings.json` for the SessionStart hook;
  - the `issue-token claude_code --env-file <checkout>/.env` command, and the `POSTOFFICE_ENV_FILE` value the MCP config and hook need;
  - the launch alias `claude --dangerously-load-development-channels server:postoffice`.
- `docs/setup.md`:
  - Installing the CLI with `uv tool install --editable <checkout>`.
  - Running the server by hand, plus an example LaunchAgent plist with placeholder paths that Troy installs himself (the factory never deploys).
  - Issuing tokens into the gitignored `.env` with `--env-file`, pointing `POSTOFFICE_ENV_FILE` at it, and registering repos.
  - Wiring Claude Code with the output of `postoffice setup claude-code`.
  - Troubleshooting: `whoami`, `/healthz`, and channels not loading.
- `scripts/phase1-gate.md`: the Phase 1 gate as a numbered checklist, from `docs/design.md`. A Claude Code session in repo A sends a task with a file to `claude_code@<repo B>`; the running session in repo B is pushed and saves the file with `get_file(save_to=...)`. Plus the expected result at each step.
- Update `README.md` with a short "Status: Phase 1" section linking `docs/setup.md`.

## Out of Scope

- Installing or starting anything on Troy's machine. The factory never deploys.
- Hooks for other agents (Grok Build reads `.claude/settings.json` hooks too, but it is a Phase 5 item).
- Cloud reach (Phase 2).

## Acceptance Criteria

- [ ] With a waiting task for `claude_code@repo-a`, `postoffice hook session-start` given `{"cwd": "<repo-a>", "hook_event_name": "SessionStart"}` prints valid JSON whose `additionalContext` includes the message id, sender, summary and the untrusted-data line. The same input with `cwd` in `repo-b` prints nothing about it.
- [ ] With no waiting mail, the hook prints nothing and exits 0.
- [ ] With no token, or with the server down, the hook exits 0 with empty stdout within 5 seconds.
- [ ] `postoffice setup claude-code` prints the four items and writes no file (checked in a temp HOME).
- [ ] `docs/setup.md` and `scripts/phase1-gate.md` exist and contain no token-shaped strings (`scan.find_secret` over both returns `None`), no real home-directory usernames and no hostnames other than `127.0.0.1` and `localhost`.
- [ ] `bash factory/checks.sh` passes.

## Test Plan

### Automated

- [ ] `tests/test_hook.py`: the hook as a subprocess against the in-process server, covering the repo filter, empty mailbox, no token and server down.
- [ ] `tests/test_setup_cmd.py`: `setup claude-code` output, and no file written under a temp HOME.
- [ ] `tests/test_docs_clean.py`: the docs criterion above.
- [ ] Command: `bash factory/checks.sh`.

### Manual (Troy's Mac)

- [ ] Follow `docs/setup.md` on the Mac mini.
- [ ] Open a new Claude Code session in a repo with waiting mail and confirm the headers appear before the first prompt.
- [ ] Run `scripts/phase1-gate.md` end to end. Passing it closes Phase 1.

## Tasks

### Backend
- [ ] Write the `hook session-start` command with strict exit-0 error handling and a 5-second timeout
- [ ] Write the `setup claude-code` command

### Docs
- [ ] Write `docs/setup.md` with the example LaunchAgent plist
- [ ] Write `scripts/phase1-gate.md`
- [ ] Add the Phase 1 status section to `README.md`

### Branch and pull request
- [ ] The factory's branch and PR rules apply.

## PR checklist

- [ ] Each acceptance criterion mapped to its test
- [ ] How to verify: `bash factory/checks.sh`
- [ ] Mac-only follow-up: the three manual checks above

## Files likely touched

- `src/postoffice/hook.py` — new
- `src/postoffice/cli.py` — `hook`, `setup`
- `docs/setup.md`, `scripts/phase1-gate.md` — new
- `README.md` — status section
- `tests/test_hook.py`, `tests/test_setup_cmd.py`, `tests/test_docs_clean.py` — new

## Technical Notes

User-scope MCP and hook configuration is a deliberate change from the design's "SessionStart hook per repo": the shim and hook already resolve the repo from the working directory, so a per-repo install would add files to every repo for no gain. Say so in the PR. A session in an unregistered directory still sees untagged mail, which is correct.

## Blockers

F02-S03 (the events stream and the shim's channel).

---

*Created: 2026-12-04*
