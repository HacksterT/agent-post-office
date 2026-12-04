---
type: story
feature: F02
status: draft
created: 2026-12-04
priority: high
---

# F02-S02: stdio shim with repo resolution

**Feature:** F02 — Local delivery
**Priority:** Must-Have

## Summary

Build the thin stdio MCP server that local agents launch, starting with Claude Code. The shim loads its box token, works out which git repo it is running in, and forwards every tool call to the central server over localhost HTTP, adding the repo headers. It adds the tool behaviour that must stay local:

- `get_file(..., save_to=...)` writes a received file into the current repo.
- When a task lacks a repo, the shim asks the human which one with MCP elicitation.

One shim configuration then serves every repo, because the repo comes from the working directory, not from config.

## Context

The server (F01, F02-S01) is a FastMCP app over Streamable HTTP at `http://127.0.0.1:7311/mcp`:

- It authenticates `Authorization: Bearer <token>`.
- It maps `X-PostOffice-Repo-Path` (absolute git top level) and `X-PostOffice-Repo-Remote` (origin URL) to a registered repo, which it uses only to filter.
- Its tools are `whoami`, `list_boxes`, `list_repos`, `send`, `check_box`, `read`, `ack`, `get_thread`, `put_file` and `get_file`.
- `send` rejects a task to `claude_code` without a repo with a tool error whose structured content is `{error: "repo_required", box, repos: [...]}`. The server never elicits.

Read "Architecture" and "Auth and identity" in `docs/design.md`. Tokens are never committed. Troy keeps them in the gitignored `.env` at the root of the post office checkout, one line per box, `POSTOFFICE_TOKEN_<BOX>=<token>` (box id upper-cased), mode 0600, written by `postoffice admin issue-token <box> --env-file <path>`. The repository is public: examples use placeholder paths and tokens.

Claude Code starts a stdio MCP server once per session, in the session's working directory. Several sessions in different repos therefore run several shims at once, all with the same `claude_code` token.

## Scope

- `postoffice shim [--server URL]`. The default URL is `$POSTOFFICE_URL` or `http://127.0.0.1:7311/mcp`.
- `src/postoffice/token.py` `load_token()`:
  - Uses `$POSTOFFICE_TOKEN` if set.
  - Otherwise reads `POSTOFFICE_TOKEN_<BOX>` from the file named by `$POSTOFFICE_ENV_FILE`, where `<BOX>` is `$POSTOFFICE_BOX` (default `claude_code`) upper-cased.
  - The parser is the standard library only: `KEY=VALUE` lines, `#` comments, optional surrounding quotes. It reads only that one key and never puts other lines into the environment.
  - It warns on stderr, without the token, when the file is readable by group or others.
  - It never logs the token. With no token, the shim still starts and every tool returns `postoffice: no token (set POSTOFFICE_TOKEN, or POSTOFFICE_ENV_FILE with a POSTOFFICE_TOKEN_<BOX> line)`.
- Repo detection at start-up: `git rev-parse --show-toplevel` and `git remote get-url origin` from the working directory. Outside a git repo, no repo headers are sent.
- The shim connects to the server as an MCP client (`mcp.client.streamable_http`) with the bearer and repo headers, mirrors the server's tool list, and forwards each call, returning the server's result unchanged.
- If the server is unreachable, the shim still starts and each tool returns `postoffice server not reachable at <url>`. It reconnects on the next call.
- Local `save_to` on `get_file`:
  - The shim adds an optional `save_to` (a path relative to the repo top level) and `overwrite` (default false) to `get_file`'s schema.
  - With `save_to`, it fetches through the server and writes the content locally, returning `{saved_to, size_bytes}` instead of the content.
  - The resolved real path must sit inside the repo top level and outside `.git/`. A path whose parent doesn't exist, or an existing file without `overwrite`, is an error.
  - Outside a git repo, `save_to` is an error.
- Inline size cap: without `save_to`, the shim returns file content inline only up to 64 KB. Above that, it returns an error telling the agent to use `save_to`. Claude Code caps tool results at about 25k tokens, and a received file should go to disk, not into context.
- Elicitation for a missing repo, when the server answers `send` with `repo_required` and Claude Code declared elicitation at initialize:
  - The shim asks the human with a single-choice enum of the repo ids from the error, with the message `Which repo is this task for?`.
  - On an answer, it retries the same `send` once with `repo` set to the answer. The server re-validates it.
  - On decline or cancel, it returns `send cancelled: no repo chosen`.
  - Without elicitation support, it returns the server's error unchanged.
  - The shim never uses elicitation for anything that grants access or approves an action.
- Annotations: the shim passes the server's tool annotations through, except `get_file`, which loses `readOnlyHint` because `save_to` writes.

## Out of Scope

- Channel push and the events stream (F02-S03).
- The SessionStart hook and install instructions (F02-S04).
- A localhost-HTTP or webhook path for Hermes, Ezra or GrokBot (Phase 3).

## Acceptance Criteria

- [ ] Launched over stdio in a registered temp git repo, the shim lists the server's tools plus the extra `save_to` and `overwrite` on `get_file`, and `whoami` through the shim returns the token's box and that repo id.
- [ ] Launched in a directory that isn't a git repo, `whoami` returns `current_repo: null`.
- [ ] With `POSTOFFICE_TOKEN` unset and `POSTOFFICE_ENV_FILE` pointing at a temp file holding `POSTOFFICE_TOKEN_CLAUDE_CODE=<token>` and another box's line, the shim authenticates as `claude_code`. With neither set, the shim starts and each tool returns the no-token message.
- [ ] With the server down, the shim starts and tools return the not-reachable message. After the server starts, the next call succeeds without restarting the shim.
- [ ] `get_file(blob_id, save_to="docs/received.md")` writes the file inside the repo with identical bytes.
  - `save_to="../outside.md"`, an absolute path outside the repo, a symlink that escapes the repo, and `.git/config` are all refused.
  - An existing file without `overwrite=true` is refused.
- [ ] When the client declares elicitation, a `send` of a task to `claude_code` with no repo reaches the client's elicitation callback with an enum of the registered repos, and an answer of `repo-a` delivers it to `claude_code@repo-a`. A declined or cancelled elicitation returns `send cancelled: no repo chosen` and writes nothing. When the client doesn't declare elicitation, the server's `repo_required` error comes back unchanged.
- [ ] `get_file` without `save_to` on a 100 KB file returns the use-save_to error. With `save_to`, it writes all 100 KB.
- [ ] Over raw stdio, a `server/discover` request to the shim gets a JSON-RPC error, not a result, and a following `initialize` succeeds with a protocol version earlier than 2026-07-28. This is the condition for Claude Code to register the channel in F02-S03.
- [ ] No token value appears in the shim's stderr or in any exception text under test.
- [ ] `bash factory/checks.sh` passes.

## Test Plan

### Automated

- [ ] `tests/test_shim.py`: run the server in-process on a free port and the shim as a subprocess over stdio (`mcp.client.stdio`) with `cwd` set to a temp git repo registered with `admin add-repo`. Cover each criterion.
- [ ] `tests/test_token.py`: env var first, env file second, quoting and comments, only the one key read, the permission warning, the no-token path.
- [ ] `tests/test_save_to.py`: the path rules, including the symlink escape.
- [ ] Command: `bash factory/checks.sh`.

### Manual (Troy's Mac)

None.

## Tasks

### Backend
- [ ] Write `token.py`
- [ ] Write `shim.py`: the stdio server, repo detection, the upstream client session and tool mirroring
- [ ] Add the `save_to` handling with path confinement
- [ ] Add the `repo_required` elicitation and retry, and the 64 KB inline cap
- [ ] Handle the no-token and server-down cases
- [ ] Add `shim` to `cli.py`

### Branch and pull request
- [ ] The factory's branch and PR rules apply.

## PR checklist

- [ ] Each acceptance criterion mapped to its test
- [ ] How to verify: `bash factory/checks.sh`
- [ ] Mac-only follow-up: None

## Files likely touched

- `src/postoffice/shim.py`, `src/postoffice/token.py` — new
- `src/postoffice/cli.py` — `shim`
- `tests/test_shim.py`, `tests/test_token.py`, `tests/test_save_to.py` — new

## Technical Notes

Build the shim on the SDK's low-level `mcp.server.lowlevel.Server`, not FastMCP: F02-S03 adds an experimental capability (`claude/channel`) and custom notifications, which the low-level server exposes directly. The project pins `mcp<2` on purpose.

- `mcp` 1.30 answers Claude Code's `server/discover` probe with an error and then completes a classic `initialize` on revision 2025-11-25. Claude Code registers channels only on that path.
- `mcp` 2.x answers the probe on 2026-07-28, which drops the channel. Once a connection has spoken the 2026 protocol, a later `initialize` is refused, so overriding the probe on 2.x doesn't work.
- Never exit or crash on the probe. Claude Code may cache a failed server for days. The shim holds no state beyond its session: everything durable lives in the server.

## Blockers

F02-S01 (`get_file` on the server).

---

*Created: 2026-12-04*
