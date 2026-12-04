---
type: story
feature: F01
status: draft
created: 2026-12-04
priority: high
---

# F01-S02: Credentials, audit log and admin CLI

**Feature:** F01 — Post office core
**Priority:** Must-Have

## Summary

Give every box an unforgeable identity. This story adds bearer tokens stored only as hashes, a function that turns a presented token into a box id, an append-only audit writer, and the admin CLI Troy uses on the Mac mini to issue and revoke tokens and register repos. Every later tool resolves its caller through this code, so it is the root of the post office's trust model.

## Context

F01-S01 created the `postoffice` package (`src/postoffice/`), the SQLite store (`db.connect(home)`, data home from `$POSTOFFICE_HOME`, default `~/PostOffice`), the full schema including `credentials`, `repos` (with a nullable `description`) and an append-only `audit_log`, and a stub console script `postoffice`. Read "Auth and identity" and "Security" in `docs/design.md`.

The rules from the design:

- One credential per box. The server stamps the sender from the credential. A `from` field in any input is ignored.
- The raw token is printed once at issue time and never stored or logged. The table holds `sha256(token)` as hex.
- Admin and approval actions exist only in this local CLI, never as MCP tools.
- Every call writes an audit row, including failed authentication (`auth_fail`).

The repository is public. Tests and fixtures use made-up repo paths such as `/tmp/example-repo`, never real ones.

## Scope

- `src/postoffice/auth.py`:
  - `issue_token(conn, box_id, label)` returns a new raw token: 32 random bytes from `secrets`, URL-safe base64, prefixed `po_`.
  - `revoke(conn, token_hash_prefix)` sets `revoked_at`.
  - `resolve_caller(conn, raw_token)` returns the box id or `None`. It hashes the token, looks it up, rejects revoked tokens and inactive boxes, and compares in constant time.
- `src/postoffice/audit.py`: `record(conn, box_id, action, message_id=None, detail=None)`. `detail` is a short string; it never contains a token or a message body.
- Admin CLI under `postoffice admin`:
  - `issue-token <box> [--label L] [--env-file PATH]`. Without `--env-file`, it prints the token once, with a warning that it isn't shown again.
  - With `--env-file`, it doesn't print the token. It writes `POSTOFFICE_TOKEN_<BOX>=<token>` (box id upper-cased) into that file, replacing an existing line for the box and keeping every other line, then prints `token for <box> written to <path>`.
  - It creates the file with mode 0600 and tightens a looser mode to 0600.
  - It refuses, writing nothing to the file and issuing no token, when the file sits inside a git work tree and `git check-ignore` says it isn't ignored. A token must never land in a tracked file.
  - This is how Troy keeps his tokens: in the gitignored `.env` at the root of this repository (`.env.example` lists the keys).
  - `revoke <hash-prefix>` takes at least 8 hex characters and refuses an ambiguous prefix.
  - `tokens` lists box, label, hash prefix (8 characters), created and revoked dates. It never shows a full hash or a token.
  - `add-box <box_id> --name N`.
  - `add-repo <repo_id> --path P [--remote R] [--description D]`. It refuses a duplicate id, a relative path, or a path already registered.
  - `repos` lists the registered repos.
- Box ids and repo ids must match `^[a-z0-9][a-z0-9_-]{0,63}$`. Bad input exits non-zero with a clear message.

## Out of Scope

- The MCP server and HTTP transport (F01-S03).
- Keychain storage. Tokens live in the gitignored `.env`; the shim reads them from there (F02-S02).
- OAuth or per-connector cloud auth (Phase 2).

## Acceptance Criteria

- [ ] `postoffice admin issue-token claude_code` prints a `po_` token. The database holds only its sha256 hex, and the raw token appears nowhere in the database or the audit log.
- [ ] `resolve_caller` returns `claude_code` for that token, `None` for an unknown token, `None` after `revoke`, and `None` when the box is set inactive.
- [ ] Each failed `resolve_caller` can be recorded as an `auth_fail` audit row whose detail holds no token material.
- [ ] `issue-token` for an unknown box exits non-zero with `unknown box: <id>`.
- [ ] `issue-token claude_code --env-file <tmp>/.env` writes `POSTOFFICE_TOKEN_CLAUDE_CODE=po_...` to a 0600 file and prints no token. Running it again replaces that line and leaves other lines untouched. The written token resolves to `claude_code`.
- [ ] `--env-file` pointing at a tracked or non-ignored file in a temp git repo exits non-zero, writes nothing to the file and adds no credential row. An ignored path in the same repo succeeds.
- [ ] `revoke` with an ambiguous or too-short prefix exits non-zero and revokes nothing.
- [ ] `add-repo` refuses relative paths, duplicate ids and duplicate paths, and `repos` lists what was added.
- [ ] Every admin command writes one audit row with `box_id` NULL and an action such as `admin_issue_token`.
- [ ] `bash factory/checks.sh` passes.

## Test Plan

### Automated

- [ ] `tests/test_auth.py`: issue, resolve, revoke, inactive box, hash-only storage, no token in the audit log.
- [ ] `tests/test_admin_cli.py`: each command through `cli.main([...])` with captured output and exit codes, against a temporary data home.
- [ ] Command: `bash factory/checks.sh`.

### Manual (Troy's Mac)

None.

## Tasks

### Backend
- [ ] Write `auth.py` (issue, resolve with constant-time compare, revoke)
- [ ] Write `audit.py`
- [ ] Add the `admin` subcommands to `cli.py` with `argparse`
- [ ] Validate box and repo ids and repo paths
- [ ] Add an Admin section to `AGENTS.md` listing the commands

### Branch and pull request
- [ ] The factory's branch and PR rules apply.

## PR checklist

- [ ] Each acceptance criterion mapped to its test
- [ ] How to verify: `bash factory/checks.sh`
- [ ] Mac-only follow-up: None

## Files likely touched

- `src/postoffice/auth.py`, `src/postoffice/audit.py` — new
- `src/postoffice/cli.py` — admin subcommands
- `tests/test_auth.py`, `tests/test_admin_cli.py` — new
- `AGENTS.md` — Admin section

## Technical Notes

The lookup is by hash, so the constant-time compare is defence in depth: use `hmac.compare_digest` on the hex digests after the lookup. Use only the standard library (`secrets`, `hashlib`, `hmac`, `argparse`). Every security-relevant decision in this story belongs in a test, because the approver escalates identity changes to Troy and he reviews from the tests.

## Blockers

F01-S01 (package and store).

---

*Created: 2026-12-04*
