---
type: story
feature: F04
status: completed
created: 2026-12-04
priority: medium
---

# F04-S03: Write and reply as troy from the window

**Feature:** F04 — Post office window
**Priority:** Should-Have

## Summary

Let Troy write to any box, and reply to any message, from the post office window. The window doesn't write to the store: it calls the post office's own `send` tool over MCP with Troy's box token from the Keychain, so the message is stamped `troy`, scanned for secrets, audited and pushed to channel-connected sessions exactly like an agent's send. The new `POST` endpoint is guarded against cross-site requests, because any page in the same browser can reach a loopback port.

## Context

F04-S01 and F04-S02 deliver `postoffice window`: a separate loopback Starlette app (`src/postoffice/window.py`, static page in `src/postoffice/window/`) that admits a browser with a launch key, keeps a session cookie (`po_window`, `HttpOnly`, `SameSite=Strict`), checks the `Host` header, sets a strict CSP, and serves read-only JSON from a `mode=ro` SQLite connection. It has no write path.

The MCP server (`postoffice serve`, default `http://127.0.0.1:7311/mcp`) has the tool `send(to, summary, parts, kind="note", repo=None, thread_id=None, in_reply_to=None, task_id=None, response_expected=None, task_state=None)`. `to` is a box id, `box@repo`, or a list. `summary` is one line, at most 200 characters. `parts` are A2A parts; a text body is `[{"text": "..."}]`. A task to `claude_code` without a repo fails with error `repo_required` listing the registered repo ids. Content matching a secret pattern is rejected. Every request needs `Authorization: Bearer <token>`. The server stamps the sender from the token, writes the audit row, and publishes the channel event after commit.

`src/postoffice/token.py` reads a box token: `$POSTOFFICE_TOKEN`, else the Keychain item (service `postoffice`, account `$POSTOFFICE_BOX`, default `claude_code`), never `.env`, never logged. `src/postoffice/shim.py` already connects to the server as an MCP client over Streamable HTTP (`mcp` SDK `streamablehttp_client` and `ClientSession`); reuse its connection code where it fits. Tests stub the Keychain and run the server in-process on a temporary home (see `tests/conftest.py`, `tests/helpers.py`).

## Scope

- **Token.** The window reads the `troy` token from the Keychain only (service `postoffice`, account `troy`), through a `token.py` helper that takes the box id as an argument. It ignores `$POSTOFFICE_TOKEN` and `$POSTOFFICE_BOX`, so a shell set up for the shim can't make the window send as another box. Read at each send, never cached to disk, never sent to the browser.
- **Server URL.** `postoffice window --server URL`, else `$POSTOFFICE_URL`, else `http://127.0.0.1:7311/mcp`.
- **CSRF guard.** `GET /api/session` returns `{csrf: <random>, can_send: <bool>}`, the value bound to the session cookie. `POST /api/send` requires the session cookie, header `X-Window-CSRF` equal to that value (`hmac.compare_digest`), `Origin` exactly the window's own origin (missing Origin is refused), and `Content-Type: application/json`. Any failure is 403 with `Refused.` and no detail.
- **`POST /api/send`** body `{to: box_id, repo?: repo_id, kind: "note"|"task", summary, text, in_reply_to?}`. The window calls `send` with `to`, `repo`, `kind`, `summary`, `parts=[{"text": text}]` and `in_reply_to`. Responses: 200 `{message_id}`; 400 with the server's error text for validation, `repo_required` (with the repo list) and secret rejections; 503 `The post office server isn't answering at <url>.`; 503 `No token for troy in the Keychain. Run: postoffice admin issue-token troy --keychain`. The token never appears in any response or log.
- **Page.** A "Write a letter" control at the counter opens a compose modal: To (active boxes), Repo (registered repos, optional; required when the server answers `repo_required`), Kind (note or task), Summary (one line, 200-char counter), Body (plain text). The letter modal gains "Reply", which opens compose with To set to the sender, the repo and kind carried over, Summary `Re: <summary>` trimmed to 200, and `in_reply_to` set. Sent → the compose modal closes and the new envelope appears in the recipient's column on the next poll. Errors show inline in the modal as text. When `can_send` is false (no `troy` box active or no token), the controls show disabled with the reason.
- `/api/session` needs the cookie like every other endpoint. The S02 safety rules (text-only DOM, no forbidden sinks, no inline script or style) still hold and the static-file test still passes.
- AGENTS.md "Window": sending as troy, the Keychain item it needs.

## Out of Scope

- Acking, marking read, deleting or editing mail.
- Files in window mail (`put_file`); text body only.
- Writing as any box other than `troy`.
- Changing the MCP server, `send`, the schema, or the `origin` column. The message carries whatever origin the server stamps today.
- Inbound email or iMessage.

## Acceptance Criteria

- [ ] A note sent from the page to `claude_code@<repo>` is stored with `sender_box = troy`, the given repo, kind, summary and one text part, and its audit row and channel event come from the server.
- [ ] Reply sets `in_reply_to` and the message joins the original's thread.
- [ ] `POST /api/send` is refused 403 without the cookie, without or with a wrong `X-Window-CSRF`, with a missing or foreign `Origin`, or with a non-JSON content type, and nothing is sent.
- [ ] A task to `claude_code` without a repo returns 400 with the repo list, and the page asks for the repo.
- [ ] A body containing a secret pattern returns 400 with the server's rejection text and nothing is stored.
- [ ] Server down and missing token each return their 503 text; the page shows it; the token never appears in a response, log line or exception.
- [ ] `$POSTOFFICE_TOKEN` and `$POSTOFFICE_BOX` set to another box's values don't change who the window sends as.
- [ ] Viewing is still side-effect free: the S01 no-writes test still passes.

## Test Plan

### Automated

- [ ] `tests/test_window_send.py`: in-process post office server on a temporary home with a stubbed Keychain holding a `troy` token; the success path, reply threading, every CSRF refusal, `repo_required`, secret rejection, server down, no token, and the env-var override check. Assert on stored rows and audit rows.
- [ ] `tests/test_window_static.py` still passes with the compose UI.
- [ ] `bash factory/checks.sh` passes.

### Manual (Troy's Mac)

- [ ] Issue the real `troy` token into the Keychain (`postoffice admin issue-token troy --keychain`), open the window on the Mac mini, write a note to a Claude Code session running with channels, and see it arrive there.

## Tasks

### Backend
- [ ] `token.py`: a `load_keychain_token(box)` helper; keep `load_token()` behaviour unchanged for the shim.
- [ ] `window.py`: session CSRF value, `/api/session`, the guarded `POST /api/send`, the MCP client call to `send`, error mapping.
- [ ] `cli.py`: `--server` for `postoffice window`.

### Frontend
- [ ] Compose modal, Reply button, `X-Window-CSRF` on the POST, inline errors, disabled state.

### Branch and pull request
- [ ] One branch, one PR whose title starts with `F04-S03`, with screenshots of compose, a reply, and an error.

## PR checklist

- [ ] Each acceptance criterion mapped to its test
- [ ] How to verify: `bash factory/checks.sh`
- [ ] Screenshots: compose, reply, an inline error
- [ ] Mac-only follow-up: the manual check above

## Files likely touched

- `src/postoffice/window.py`, `src/postoffice/token.py`, `src/postoffice/cli.py`
- `src/postoffice/window/index.html`, `window.css`, `window.js`
- `tests/test_window_send.py` (new), `tests/test_window_static.py`
- `AGENTS.md`

## Technical Notes

Sending through MCP rather than calling `mail.send` in-process is deliberate: the window keeps its read-only connection, Troy's identity comes from a credential like every other box's, and the server's live channel hub (in-memory, in the `serve` process) publishes the event. An in-process write from the window would store the mail but not push it. The CSRF guard is belt and braces: `SameSite=Strict` already keeps the cookie off cross-site requests, the custom header forces a CORS preflight the window never approves, and the Origin check catches the rest.

## Blockers

F04-S01 and F04-S02. An active `troy` box and its Keychain token on the Mac mini for the manual check.

---

*Created: 2026-12-04*
