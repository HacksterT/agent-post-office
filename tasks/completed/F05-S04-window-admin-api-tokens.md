---
type: story
feature: F05
status: completed
created: 2026-12-05
priority: high
---

# F05-S04: Window admin API for tokens

**Feature:** F05 — Admin page in the post office window
**Priority:** Must-Have

## Summary

Let the window issue, list and revoke tokens, so the admin page can manage every box's credentials. Troy chose this against the advice to keep tokens CLI-only, so the hard rule of this story is that a token never reaches the browser: an issued token goes only to the Keychain and/or the box's token file, the response carries only the 8-character hash prefix, and no response, error or log line ever contains the token.

## Context

`issue_token` in `src/postoffice/cli.py` issues a token (`auth.issue_token`), writes it to the Keychain (`write_keychain`), an env file and/or the token file (`prepare_token_dir`, `write_token_file`), revokes the new credential if any destination fails, and audits `admin_issue_token`. `revoke` and `tokens` are the other two commands. The token file is for headless boxes only and never for `troy`. F05-S03 provides the window's admin guard (session cookie, `send_allowed`, body cap), the per-request writable connection and the `via=window` audit detail.

## Scope

- `GET /api/admin/tokens`: every credential with `box_id`, `label`, `hash_prefix` (8 hex), `created_at`, `revoked_at`.
- `POST /api/admin/tokens`: `{box_id, label?, keychain: bool, token_file: bool}`; at least one destination true.
- `POST /api/admin/tokens/{hash_prefix}/revoke`.

## Out of Scope

- `--env-file` from the window (CLI only). Showing a token once on screen. Deleting credentials.

## Acceptance Criteria

- [x] Issue writes the token only to the chosen destinations, with the CLI's rules and rollback, and returns 200 `{"box_id", "hash_prefix", "destinations", "replaced_file"}`; when a token file was replaced, the response also says the earlier token is still live and names `revoke`.
- [x] Neither destination chosen: 400 `{"error": "Choose the Keychain, the token file, or both."}`. `token_file` for `troy`: 400 `{"error": "troy's token goes in the Keychain only."}`. Nothing is issued in either case.
- [x] A destination failure revokes the new credential and returns 500 `{"error": <fixed text naming the destination>}` with no exception text.
- [x] Revoke takes at least 8 hex characters as `auth.revoke` does, returns `{"box_id", "hash_prefix"}`, and refuses unknown or ambiguous prefixes with 400 and the CLI's text.
- [x] Revoking a live `troy` credential succeeds, and the response adds `"warning": "The window can't send as troy until you issue a new troy token to the Keychain."`.
- [x] Audit rows match the CLI's (`admin_issue_token`, `admin_revoke`, `admin_tokens`) with ` via=window`.
- [x] A test issues a token through the route with a stubbed Keychain, captures the stubbed value, and asserts that string appears in no response body, no audit detail and no captured log or stderr output.
- [x] The guards from F05-S03 (401, 403 `Refused.`, 413) apply to both `POST` routes before the Keychain or the store is touched.
- [x] `AGENTS.md` (Window) documents the routes and the never-returned rule.

## Test Plan

Automated, with the stubbed Keychain and the fixtures' temporary `HOME` (never the real Keychain or `~/.config/postoffice`): each destination, both refusals, rollback on a failing destination, revoke paths, the troy warning, the token-never-returned test, guards. Manual on the Mac: issue a token to the real Keychain from the page for a test box, check `security find-generic-password -s postoffice -a <box>` finds it, then revoke it.

## Tasks

- [x] Move issue/revoke/list logic into connection-taking functions shared with the CLI (CLI output unchanged).
- [x] The three routes behind the F05-S03 guard.
- [x] The never-returned test and the rest of the tests.
- [x] `AGENTS.md`.

## Files Likely Touched

`src/postoffice/window.py`, `src/postoffice/cli.py` and/or `src/postoffice/admin.py`, `tests/test_window*.py`, `tests/test_admin_cli.py`, `AGENTS.md`.

## Technical Notes

The issued token should live only in a local variable between `auth.issue_token` and the destination writes; do not put it in any dict that is later serialized.

## Blockers

F05-S03.
