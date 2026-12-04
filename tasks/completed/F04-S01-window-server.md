---
type: story
feature: F04
status: completed
created: 2026-12-04
priority: high
---

# F04-S01: Window server: loopback, launch key, read-only mail API

**Feature:** F04 — Post office window
**Priority:** Must-Have

## Summary

Add `postoffice window`, a small local web server that lets Troy look at every box's mail from a browser on the Mac mini. It binds to loopback only, admits a browser only after it presents a random key printed at launch, and answers a few JSON endpoints from a read-only SQLite connection, so viewing never changes delivery state. It serves the static files of the window page (F04-S02 fills them in; this story ships a placeholder page). This is the owner's view of all boxes, so it is a separate process from the MCP server and is never exposed through it.

## Context

The project is the `postoffice` Python package (`src/postoffice/`), managed with uv, Python >=3.12, checked by `bash factory/checks.sh` (ruff, ruff format, mypy strict on `src/` and `tests/`, pytest). The CLI is `src/postoffice/cli.py` (argparse, groups `admin`, `serve`, `shim`). `postoffice serve` runs the MCP server with uvicorn and Starlette and already restricts `--host` to `127.0.0.1` (default), `::1` or `localhost`; reuse that check. The data home is `$POSTOFFICE_HOME`, else `~/PostOffice`; `src/postoffice/db.py` opens `postoffice.db` there (WAL). Tests always use a temporary home (autouse fixture in `tests/conftest.py`).

Tables the window reads (see `src/postoffice/schema.sql`):

- `boxes(box_id, display_name, ..., active)`
- `repos(repo_id, path, remote, ...)`
- `messages(message_id ULID, thread_id, in_reply_to, sender_box, origin, kind, repo_id, summary, parts_json, task_id, task_state, response_expected, created_at, expires_at)`. `parts_json` is a JSON list of A2A parts, each with exactly one of `text`, `data` or `url` (`blob:sha256:<hex>`), plus optional `mediaType`, `filename`, `metadata`.
- `deliveries(message_id, recipient_box, recipient_repo, read_at, acked_at, notified_at)`
- `blobs(blob_id, filename, media_type, size_bytes, uploaded_by, created_at)`
- `audit_log(id, at, box_id, action, message_id, detail)`, append-only.

Any web page open in the same browser can send requests to `127.0.0.1`, and a DNS-rebinding page can make them look same-origin. The launch key, the Host check and the cookie settings below exist for that reason.

## Scope

- `postoffice window [--host H] [--port P]`: default host `127.0.0.1`, default port `7312`, same host rule as `serve`.
- At start: generate a key with `secrets.token_urlsafe(32)`, held in memory only, and print one line `Post office window: http://<host>:<port>/?key=<key>`. Write one audit row, action `window_open`, box NULL, detail `port=<port>`.
- Admission: `GET /?key=<key>` with the right key sets cookie `po_window=<session>` (a second random value, not the key; `HttpOnly`, `SameSite=Strict`, `Path=/`) and redirects 303 to `/`. Every other request needs that cookie; without it the answer is 401 with a short text body `Open the link postoffice window printed.` A wrong key is 401 too. Compare with `hmac.compare_digest`.
- Host check on every request: the `Host` header must be `127.0.0.1:<port>`, `localhost:<port>` or `[::1]:<port>`; otherwise 421 with no body detail.
- Read-only access: open `file:<home>/postoffice.db?mode=ro` with `uri=True` for every request. The window never writes to the store except the one `window_open` audit row at start. If `postoffice.db` doesn't exist, exit 1 with `No post office store at <home>. Run postoffice serve or postoffice admin first.`
- Endpoints (all JSON, all `GET`):
  - `/api/boxes`: active boxes, `[{box_id, display_name}]`, `troy` first then by box id.
  - `/api/mail`: per active box, every delivery not yet acked plus the 20 most recently acked, newest first, as headers only: `message_id, thread_id, sender_box, recipient_box, recipient_repo, kind, summary, task_state, created_at, read_at, acked_at, notified_at, has_files`. Optional `?since=<message_id>` returns only deliveries of messages with a larger id, for polling.
  - `/api/messages/<message_id>`: one message: every header column, `parts` (text parts as strings, data parts as their JSON, url parts as `{filename, media_type, size_bytes}` from `blobs`, never the blob content or path), every delivery row for it, and `thread`: the messages in its thread as `[{message_id, sender_box, summary, created_at}]` in id order. 404 for an unknown id or one that isn't a ULID.
  - Static files under `/static/` from package data `src/postoffice/window/`, and `/` serving `window/index.html`. This story ships a placeholder `index.html` that lists the boxes from `/api/boxes`, plus an empty `window.css` and `window.js`; F04-S02 replaces them.
- Response headers on every response: `Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; font-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`.
- `postoffice window --help`, and a "Window" section in AGENTS.md: the command, the printed link, that it is loopback-only, read-only, and separate from `serve`.

## Out of Scope

- The real page design and its JavaScript (F04-S02).
- Sending or replying (F04-S03). This story adds no `POST` endpoint.
- Blob downloads, the audit log in the page, admin actions.
- Any change to the MCP server, `mail.py` behaviour, or the schema.

## Acceptance Criteria

- [ ] `postoffice window` binds only to loopback; `--host 0.0.0.0` exits non-zero with the same message `serve` gives.
- [ ] Start prints the link with a fresh key each launch and writes exactly one `window_open` audit row.
- [ ] Without the cookie, `/`, `/api/*` and `/static/*` answer 401; `/?key=<wrong>` answers 401; `/?key=<right>` sets an `HttpOnly; SameSite=Strict` cookie that isn't the key and redirects to `/`.
- [ ] A request whose `Host` is not loopback with the window's port answers 421, even with a valid cookie.
- [ ] `/api/boxes`, `/api/mail` and `/api/messages/<id>` return the shapes above for seeded mail, including a multi-recipient message, a task with a repo, and a message with a file part (file part shows filename, media type and size only).
- [ ] `/api/mail?since=<id>` returns only newer deliveries.
- [ ] Calling every endpoint leaves `postoffice.db` unchanged: `read_at`, `acked_at` and `notified_at` stay NULL on unread mail, and no audit rows are added after start.
- [ ] Every response carries the four security headers above.
- [ ] Missing store exits 1 with the message above and creates nothing in the data home.
- [ ] No new runtime dependencies (Starlette and uvicorn are already installed with `mcp`); if one is added it is pinned in `uv.lock` and audited with `uvx pip-audit`.

## Test Plan

### Automated

- [ ] `tests/test_window.py` with Starlette's `TestClient` against an app built on a temporary home seeded through `mail.send`: admission (no cookie, wrong key, right key and cookie flags), Host check, each endpoint's shape, `since`, 404s, security headers, and the before/after comparison of every table row that proves no writes.
- [ ] CLI tests in `tests/test_cli.py`: host refusal, missing store message, `--help`.
- [ ] `bash factory/checks.sh` passes.

### Manual (Troy's Mac)

- [ ] On the Mac mini, run `postoffice window`, open the printed link in Safari, and see the placeholder list of boxes.

## Tasks

### Backend
- [ ] `src/postoffice/window.py`: app factory `build_window_app(home, key)` with the admission middleware, Host check and security headers.
- [ ] Read-only connection helper (`mode=ro` URI) and the three queries; keep them in `window.py` unless they belong in `mail.py` as pure reads.
- [ ] The `window` CLI group in `cli.py`: host rule shared with `serve`, key generation, the printed link, the `window_open` audit row, uvicorn run.
- [ ] Package data `src/postoffice/window/index.html`, `window.css`, `window.js` (placeholder), included in the built wheel by `uv_build`.
- [ ] AGENTS.md "Window" section.

### Branch and pull request
- [ ] One branch, one PR whose title starts with `F04-S01`.

## PR checklist

- [ ] Each acceptance criterion mapped to its test
- [ ] How to verify: `bash factory/checks.sh`, then `POSTOFFICE_HOME=$(mktemp -d) uv run postoffice admin add-box troy --name Troy && uv run postoffice window`
- [ ] Mac-only follow-up: open the link on the Mac mini

## Files likely touched

- `src/postoffice/window.py` (new): the app
- `src/postoffice/window/` (new): static placeholder files
- `src/postoffice/cli.py`: the `window` command
- `tests/test_window.py` (new), `tests/test_cli.py`
- `AGENTS.md`: Window section

## Technical Notes

A separate process keeps the owner's all-box view off the MCP server, which Phase 2 exposes through a tunnel. The read-only URI connection is the guarantee that viewing has no side effects; don't rely on "the code doesn't write". The key is a launch secret like Jupyter's: it stops other pages in the browser and other local users from reading mail through the port. The cookie is a separate value so the key, which sits in terminal scrollback and browser history, stops mattering once used; a new launch makes both invalid.

## Blockers

None.

---

*Created: 2026-12-04*
