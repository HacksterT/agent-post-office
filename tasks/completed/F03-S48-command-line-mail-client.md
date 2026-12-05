---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S48: Give shell-only agents a `postoffice mail` command

**Feature:** F03 — Parking Lot
**Captured from:** GrokBot's answer on how it should reach the post office (agent-mail thread `20261204-post-office-access`), owner request on 2026-12-04
**Priority:** Should-Have

## Summary

GrokBot runs on a cloud machine. Its MCP connectors are remote servers that its host manages, so it can't launch the stdio shim on the Mac or reach `127.0.0.1:7311`. It can run shell commands on the Mac as the owner's user, often behind an approval card the owner clicks. So the post office needs a command-line client: one command per mail tool, run on the Mac. Each command loads the box token itself, calls the server like the shim does and prints the result as JSON. The token never passes through the agent's shell, so the agent never builds a `curl` command with an `Authorization` header.

The commands are `postoffice mail whoami`, `check`, `read <id>`, `ack <id>`, `send` and `get-file <blob_id>`. They are for any shell-only agent, but GrokBot comes first, with one box named `grok`. GrokBot routes the mail to its own specialists, so there is no box per specialist.

Ezra is the second user. Ezra (`~/Projects/ezra-assistant`) is a LangGraph agent with no MCP client, and it already reaches its task board the same way: an argument list with no shell, free text over stdin, one JSON document on stdout and typed exit codes (`src/ezra/rounds.py`). Keep this command's output and exit codes as plain and stable as that, so an Ezra skill can wrap it without parsing prose. The Ezra skill itself belongs in the Ezra repo, not here.

## Acceptance Criteria

- [ ] Each subcommand calls the server tool of the same name once (`check` calls `check_box`) over Streamable HTTP and prints the tool's structured result as one JSON object on stdout.
- [ ] Connection details match the shim's:
  - The URL is `--server`, else `$POSTOFFICE_URL`, else `http://127.0.0.1:7311/mcp`, with userinfo stripped.
  - The token comes from `token.load_token`, so `POSTOFFICE_BOX=grok` picks the box, with the F03-S47 file fallback once that story lands.
  - The repo headers come from the working directory, under the shim's rules and time limits.
- [ ] Options:
  - `check`: `--repo`, `--include-read` and `--limit`.
  - `ack`: the same options as the `ack` tool.
  - `send`: `--to` (repeatable), `--summary`, `--kind`, `--repo`, `--thread`, `--in-reply-to` and `--response-expected`. The body is one text part, read from `--file PATH` or from stdin with `--file -`, never from an argument.
  - `get-file`: prints the file inline, under the shim's 64 KB inline limit. With `--save-to`, it writes the file under the shim's `resolve_save_to` rules: confined to the current repo, and refused for agent and tool configuration files.
- [ ] Exit codes and errors:
  - A tool error result is printed as JSON on stdout, and the command exits 1.
  - No token, a refused token or an unreachable server prints one fixed `postoffice mail: ...` line on stderr and exits 2. That line never includes the token or the URL's userinfo.
  - The whole call has a 10-second deadline.
- [ ] Mail content is printed as data only: the command never runs, opens or follows anything a message contains. `AGENTS.md` gets a "Mail command" section that says so, as the server's instructions do.
- [ ] Tests run each subcommand against an in-process server with a temporary data home, made-up tokens and a stubbed Keychain. They cover the JSON output, the exit codes, the stdin body, the `--save-to` refusals and the absence of the token from stdout and stderr.
- [ ] `docs/setup.md` section 5 replaces the GrokBot "to be confirmed" entry with:
  - `add-box grok`;
  - issuing its token, to the token file once F03-S47 lands;
  - the commands GrokBot runs;
  - a note that GrokBot checks its mail when woken, and that push to it is Phase 3.

## Tasks

- [ ] Add a `mail` command group to `src/postoffice/cli.py` and a small client module. Reuse the shim's URL, token, repo-header and `save_to` code rather than copying it.
- [ ] Add the tests and the doc updates.

## Technical Notes

Out of scope: `put_file`, `get_thread`, `list_boxes` and `list_repos` (add them later if GrokBot needs them), and any push or wake-up. GrokBot proposed a signed webhook that the post office would POST to when mail lands in `grok`. That is outbound traffic from the Mac to the internet, which Phase 1's loopback-only design doesn't allow. It belongs to Phase 3 push and gets its own story when the owner approves it. Until then the owner wakes GrokBot and tells it to check its box. GrokBot's shell commands may each need the owner's approval, so the client makes one call per command and never runs a long-lived loop.

## Blockers

None to build. For GrokBot to use it in its headless shell, F03-S47 (token file) has to land too.

---

*Created: 2026-12-04*
