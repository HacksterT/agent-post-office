---
type: story
feature: F05
status: completed
created: 2026-12-05
priority: high
---

# F05-S03: Window admin API for repos and boxes

**Feature:** F05 — Admin page in the post office window
**Priority:** Must-Have

## Summary

Give the post office window JSON endpoints to list, add, deactivate and reactivate repos and boxes, calling the same functions as the admin CLI, so F05-S05 can put a page on them. This is the first time the window writes the store: each admin request opens its own writable connection with `db.connect`, does one transaction and closes it, and every admin `POST` passes the same CSRF, Origin and JSON checks as `POST /api/send`. The mail views keep their read-only connection.

## Context

`src/postoffice/window.py` builds a Starlette app (`build_window_app`) behind a `Gate` middleware that checks the Host and the `po_window` session cookie (401 without it). `send_allowed(request, csrf)` checks `X-Window-CSRF` against the in-memory CSRF value, `Origin` exactly `http://` plus Host, and a JSON `Content-Type`; failures get 403 `Refused.`. `send_body` caps the body. Mail views use `read_only(home)` (`mode=ro`). `AGENTS.md` (Window) states the window never writes the store after its `window_open` audit row; this story changes that sentence.

F05-S01 adds repo deactivate and reactivate functions and F05-S02 adds box ones, both taking a connection and raising `Refused` (or a shared error) on refusal. `add_repo` and `add_box` in `src/postoffice/cli.py` hold the add logic; move it into connection-taking functions in `src/postoffice/admin.py` (F05-S01 created it, with the shared `Refused`), keeping the CLI's output and audit rows unchanged.

## Scope

Routes (all behind the session cookie; every `POST` behind `send_allowed` and a 16384-byte body cap, checked before the body is parsed or the store opened):
- `GET /api/admin/repos`: every repo with `repo_id`, `path`, `remote`, `description`, `active`.
- `POST /api/admin/repos`: `{path, description?}`. Troy gives only the absolute path, such as `/Users/<you>/Projects/<repo>`; every repo lives directly in the Projects folder (`~/Projects`). The repo id is derived from the folder name (lowercased, each character outside `[a-z0-9_-]` replaced by `-`, leading `-` or `_` dropped), and the remote is read from the repo's `origin` (`git -C <path> remote get-url origin`, 0.5-second limit, userinfo stripped as `add-repo` does; none when there is no `origin` or it isn't a git repo). Then the same rules as `add-repo` apply.
- `POST /api/admin/repos/{repo_id}/deactivate` and `/reactivate`.
- `GET /api/admin/boxes`: every box with `box_id`, `display_name`, `active`, live credential count.
- `POST /api/admin/boxes`: `{box_id, name}`, same rules as `add-box`.
- `POST /api/admin/boxes/{box_id}/deactivate` and `/reactivate`.

## Out of Scope

- Tokens (F05-S04). The page (F05-S05). Deleting anything. Editing an existing row.

## Acceptance Criteria

- [x] Each route does what its CLI counterpart does and writes the same audit row, with ` via=window` appended to the detail.
- [x] Adding a repo from its path alone works: `{"path": "<home>/Projects/Eleven-To-Three"}` registers `eleven-to-three` with that path and its `origin` remote, and the response returns `{"repo_id", "path", "remote"}`.
- [x] A path that is not absolute, does not exist, is not a directory, or is not directly inside the Projects folder (after resolving symlinks in both) is refused with 400 and a fixed message naming the rule; a folder name that yields an empty or invalid id is refused the same way.
- [x] `postoffice admin add-repo` accepts `--path` without a repo id (`add-repo --path P`) and derives the id and, when `--remote` is not given, the remote the same way; `add-repo <repo_id> --path P` still works as before.
- [x] A refusal returns 400 `{"error": <the CLI's message without the "postoffice: " prefix>}` and writes no audit row.
- [x] `POST /api/admin/boxes/troy/deactivate` is refused with 400 `{"error": "The window can't deactivate troy. Use postoffice admin deactivate-box troy."}`.
- [x] Missing CSRF header, wrong Origin or a non-JSON content type gets 403 `Refused.` and opens no connection; a body over 16384 bytes gets 413; no cookie gets 401.
- [x] A malformed body (not an object, missing or non-string fields) gets 400 with a fixed message.
- [x] Mail routes still use the read-only connection; an admin write while `postoffice serve` holds the store (same home) succeeds.
- [x] After deactivating a repo from the window, the compose modal's `GET /api/repos` omits it; after deactivating a box, `/api/boxes` omits its column.
- [x] `AGENTS.md` (Window) is updated: the window writes the store only for admin actions, through these routes.

## Test Plan

Automated, with the window app in-process on a temporary home and a temporary `HOME` holding a `Projects` folder with git repos made in the test: each route's success, audit row and refusal; the troy refusal; 401, 403 and 413 guards (and that the store was not opened, by spying `db.connect`); a write with a server connection open on the same home. Manual on the Mac: none.

## Tasks

- [x] Shared admin functions for add repo (with id and remote derivation from the path) and add box, in `src/postoffice/admin.py` (created by F05-S01).
- [x] An admin guard helper reusing `send_allowed` plus the body cap.
- [x] The routes, each opening and closing its own `db.connect`.
- [x] The `via=window` audit detail.
- [x] Tests and `AGENTS.md`.

## Files Likely Touched

`src/postoffice/window.py`, `src/postoffice/cli.py` and/or `src/postoffice/admin.py`, `tests/test_window*.py`, `AGENTS.md`.

## Technical Notes

Keep the `Refused` text identical between CLI and window so one test table can cover both. Do not reuse the read-only connection for writes.

## Blockers

F05-S01 and F05-S02.
