---
type: story
feature: F01
status: draft
created: 2026-12-04
priority: high
---

# F01-S04: send and check_box

**Feature:** F01 — Post office core
**Priority:** Must-Have

## Summary

Let agents send mail and see what's waiting for them. `send` writes one message row and one delivery row per recipient, with the sender always stamped from the caller's token. Tasks can be addressed to a box in one repo (`claude_code@oig-mcp`). A task to a repo-addressed box without a repo is rejected with a structured `repo_required` error that lists the valid repos. The stdio shim (F02-S02) turns that error into a question for the human. `check_box` returns headers only, filtered to the caller's box and, by default, its current repo. This is where the design's two core guarantees become code: an unforgeable sender and repo isolation.

## Context

Earlier stories built the store (`db.connect`, the full schema from `docs/design.md`), tokens and `audit.record`, and a FastMCP server over localhost Streamable HTTP (`server.create_app(home)`). In that server, `context.current_caller()` gives the caller's box id and `context.current_repo()` the registered repo of the caller's git checkout, or `None`. Tools are thin wrappers over plain functions in `src/postoffice/mail.py`. Read "Data model", "Tool API" and "Security" in `docs/design.md`.

Key rules from the design:

- `sender_box` comes only from the caller's credential, and `origin` is `agent` for MCP calls.
- One message row per send. One `deliveries` row per recipient box. `deliveries.recipient_repo` set means only that repo's sessions see it; NULL means any session of that box. The key is `(message_id, recipient_box)`, so a message reaches a given box in at most one repo.
- Messages are capped at 64 KB (summary plus serialised parts), and `send` rejects content matching common secret patterns.
- Unknown and unauthorised ids return the same error, so ids can't be probed.

Some boxes are repo-addressed: one identity serves many repos. In Phase 1 that is `claude_code` alone. Keep the set in one constant, `REPO_ADDRESSED_BOXES` in `mail.py`.

The server itself never elicits. Asking the human which repo is the shim's job, on the local side, because:

- claude.ai connectors' elicitation support is unconfirmed;
- MCP revision 2026-07-28 replaces server-to-client requests;
- a client can answer an elicitation automatically, so an answer is never proof of a human.

The server's part is an error the shim can recognise without parsing prose.

## Scope

- `src/postoffice/scan.py`: `find_secret(text)` returns a pattern name or `None`. Cover at least private-key PEM blocks, AWS access key ids, GitHub tokens (`ghp_`, `gho_`, `ghs_`, `github_pat_`), Anthropic (`sk-ant-`) and other `sk-` API keys, Slack `xox` tokens, Google `AIza` keys, JWTs, and this server's own `po_` tokens. F02 reuses it for files.
- `send` tool. Inputs:
  - `to`: a box id, `box@repo`, or a list of those.
  - `summary`: required, one line, at most 200 characters.
  - `parts`: a list of `{type: "text", text}`, `{type: "data", data}` (any JSON) or `{type: "file", blob_id}`.
  - Optional: `kind` (`note` or `task`, default `note`), `repo`, `thread_id`, `in_reply_to`, `response_expected` (bool), `task_state` (only with `kind=task`; the design's lowercase A2A states).

  Validation, each failure a clear tool error:
  - An unknown or inactive box gives the same `unknown box` error.
  - An unknown repo gives an error listing the valid repo ids.
  - A `repo` argument that conflicts with a `@repo` in `to` is an error.
  - A `file` part whose `blob_id` isn't in `blobs` is an error.
  - Over 64 KB is an error.
  - A secret pattern rejects the send, names the pattern type (never the match), and writes a `send_rejected` audit row.
  - Callers can't send `access_request` or `access_result` kinds.
- Threading:
  - With `in_reply_to`, the thread is that message's thread, and the caller must have sent or received it; otherwise it's the same error as an unknown id.
  - With `thread_id` alone, the caller must have sent or received a message in that thread.
  - Otherwise a new ULID thread.
- A task to a repo-addressed box with no repo (from `@repo` or `repo`) fails with a tool error.
  - Its text starts with `repo_required:` and lists the registered repo ids.
  - Its structured content is `{error: "repo_required", box, repos: [...]}`.
  - Nothing is written.
- `send` returns `{message_id, thread_id, recipients}` and writes a `send` audit row.
- `check_box` tool. Inputs:
  - `repo`: optional. Omitted means the caller's current repo plus untagged deliveries, or untagged only when there is no current repo. `*` means all. A repo id means that repo plus untagged.
  - `include_read`: default false.
  - `limit`: default 20, max 100.

  It returns headers for the caller's un-acked deliveries, newest first: `message_id, thread_id, sender_box, origin, kind, repo_id, recipient_repo, summary, created_at, read_at, response_expected, task_state, has_files`. It never returns parts or bodies, and writes a `check` audit row.
- Annotations:
  - `send`: not read-only, not idempotent, not destructive.
  - `check_box`: read-only. It writes only an audit row.
- Both tools return typed results, as F01-S03 set up.

## Out of Scope

- `read`, `ack` and `get_thread` (F01-S05).
- `put_file` and `get_file` (F02-S01). File parts are validated only against the `blobs` table here.
- Push notifications (F02-S03). `notified_at` stays NULL.
- `allowed_recipients` per box (Phase 5).

## Acceptance Criteria

- [ ] A `send` from box A's token stores `sender_box = A` even when the parts or extra arguments contain `from: "B"` or `sender_box: "B"`. Unknown arguments are rejected or ignored, never used.
- [ ] `send(to="claude_code@repo-a", kind="task", ...)` shows in `check_box` for a `claude_code` caller whose current repo is `repo-a`, and **never** for a caller whose current repo is `repo-b`, including with `repo="repo-b"`. It does show with `repo="*"`.
- [ ] An untagged note to `claude_code` shows in every repo's default `check_box`.
- [ ] A task to `claude_code` with no repo fails with `repo_required:` text and structured content `{error: "repo_required", box: "claude_code", repos: [...]}` listing every registered repo id, and no rows are written. A `note` to `claude_code` with no repo succeeds untagged.
- [ ] Sending to an unknown box and to an inactive box returns the same error text.
- [ ] A summary or part containing a fake `ghp_` token, or a PEM private-key header, is rejected. The audit row names the pattern type, and neither the message table nor the audit log holds the matched text.
- [ ] A 65 KB message is rejected; a 63 KB one is accepted.
- [ ] Replying with `in_reply_to` keeps the thread id. Replying to a message the caller never saw gives the same error as a nonexistent id.
- [ ] `check_box` returns no `parts` field under any input, honours `limit` (capped at 100), and leaves acked deliveries out.
- [ ] A broadcast to three boxes creates one message row and three delivery rows.
- [ ] `bash factory/checks.sh` passes.

## Test Plan

### Automated

- [ ] `tests/test_scan.py`: every pattern, plus clean text that must not match (ordinary prose, git SHAs, ULIDs).
- [ ] `tests/test_mail_send.py`: sender stamping, addressing, threading, validation and size against `mail.py` directly.
- [ ] `tests/test_repo_isolation.py`: the repo-isolation criteria, end to end through the MCP client with two tokens and two repo headers.
- [ ] Command: `bash factory/checks.sh`.

### Manual (Troy's Mac)

None.

## Tasks

### Backend
- [ ] Write `scan.py`
- [ ] Write the send and check logic in `mail.py` (validation, threading, deliveries, audit)
- [ ] Register the `send` and `check_box` tools in `server.py`
- [ ] Add the structured `repo_required` error
- [ ] Add `whoami`-style test helpers for issuing tokens and registering repos in tests

### Branch and pull request
- [ ] The factory's branch and PR rules apply.

## PR checklist

- [ ] Each acceptance criterion mapped to its test
- [ ] How to verify: `bash factory/checks.sh`
- [ ] Mac-only follow-up: None

## Files likely touched

- `src/postoffice/scan.py`, `src/postoffice/mail.py` — new or extended
- `src/postoffice/server.py` — two tools
- `tests/test_scan.py`, `tests/test_mail_send.py`, `tests/test_repo_isolation.py` — new

## Technical Notes

Write the message and its deliveries in one transaction. The `repo_required` error is a contract with the shim (F02-S02): keep its `error` key and `repos` list stable. Repo isolation is the property Troy will demo, so the isolation tests go through the real MCP client, not only through `mail.py`.

## Blockers

F01-S03 (server, caller context, repo resolution).

---

*Created: 2026-12-04*
