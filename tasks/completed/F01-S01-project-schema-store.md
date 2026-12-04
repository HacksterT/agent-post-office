---
type: story
feature: F01
status: completed
created: 2026-12-04
priority: high
---

# F01-S01: Python project, schema and store

**Feature:** F01 — Post office core
**Priority:** Must-Have

## Summary

Create the Python package and its SQLite store: the project layout, tooling and tests that every later story builds on, plus the full schema from `docs/design.md` and a seed of the Phase 1 boxes. After this story, `bash factory/checks.sh` lints and tests real code, and a fresh store can be created and opened with one function call.

## Context

The repository is empty apart from the software factory (`factory/`, `.claude/`), `docs/design.md` and licensing files. Read the "Data model" section of `docs/design.md`: it gives the exact `CREATE TABLE` statements. The repository is public: no secrets, personal data, private hostnames or real local paths in code, tests or fixtures.

`factory/checks.sh` already runs `uv run --locked ruff check .`, `uv run --locked ruff format --check .` and `uv run --locked pytest -q` whenever `pyproject.toml` exists. Don't edit `checks.sh` (it is a protected path); make the project satisfy it.

The store lives under a data home directory: `$POSTOFFICE_HOME` if set, otherwise `~/PostOffice`. The database is `<home>/postoffice.db`, and blobs (F02) go in `<home>/blobs/`. Tests must always use a temporary home, never the real one.

## Scope

- `pyproject.toml` for a package named `postoffice` with a `src/` layout, Python `>=3.12`, a console script `postoffice = "postoffice.cli:main"` (a stub that prints usage), and `uv.lock`.
- Dependencies: `mcp>=1.30,<2`, locked at 1.30.0. Dev group: `pytest`, `ruff`. The 1.x pin is deliberate, and a comment in `pyproject.toml` must say why:
  - `mcp` 2.x speaks MCP revision 2026-07-28 and answers Claude Code's `server/discover` probe. Claude Code then doesn't register the shim's channel (F02-S03).
  - 2.x also removes `mcp.server.fastmcp`.
  - Revisit when Claude Code documents channels on 2026-07-28.
- Ruff and pytest configuration in `pyproject.toml` (`testpaths = ["tests"]`; ruff excludes `.worktrees`).
- `src/postoffice/schema.sql` holding the design's tables verbatim, plus one addition: a nullable `description TEXT` column on `repos` (the design's `list_repos` returns short descriptions).
- `src/postoffice/db.py`: `connect(home)` creates the home and the database if missing, applies the schema idempotently, turns on WAL mode and foreign keys, and records a schema version in `PRAGMA user_version`.
- A trigger, or triggers, that make `audit_log` append-only: any `UPDATE` or `DELETE` on it raises.
- `src/postoffice/ids.py`: `new_ulid()` (26-character Crockford base32, millisecond timestamp first, sortable; written here, no new dependency) and `short_id()` (5 lowercase letters with no `l`, for later access requests).
- A seed applied on first creation: boxes `claude_code` (Claude Code), `claude_desktop` (Claude Desktop), `troy` (Troy), all active, `notify_kind` `none`.
- Update `AGENTS.md`: Setup (`uv sync`), Validation (what `checks.sh` now runs), and the data-home rule.

## Out of Scope

- Tokens, the audit writer and the admin CLI (F01-S02).
- The MCP server and any tool (F01-S03 onward).
- Any migration framework. One schema file plus `user_version` is enough for now.

## Acceptance Criteria

- [ ] `uv sync` then `bash factory/checks.sh` passes from a fresh clone.
- [ ] `connect(tmp_home)` on an empty directory creates `postoffice.db` with every table in the design, `journal_mode` is `wal`, and `foreign_keys` is on.
- [ ] Calling `connect` twice on the same home doesn't fail or duplicate the seed rows.
- [ ] The three seed boxes exist after the first `connect`.
- [ ] Inserting an `audit_log` row works; updating or deleting one raises `sqlite3.IntegrityError` or `sqlite3.DatabaseError`.
- [ ] `new_ulid()` returns 26 characters from the Crockford alphabet, and 1,000 ids made in a loop sort in creation order.
- [ ] `short_id()` returns 5 characters from `a-z` without `l`.
- [ ] Nothing reads or writes `~/PostOffice` during tests.
- [ ] `uv.lock` resolves `mcp` to a 1.x release (1.30.0 or a later 1.x security fix), and `pyproject.toml` carries the comment explaining the `<2` bound.
- [ ] New dependencies are pinned in `uv.lock` and audited with `uvx pip-audit`.

## Test Plan

### Automated

- [ ] `tests/test_db.py`: creation, WAL, foreign keys, idempotent reconnect, seed rows, append-only audit log.
- [ ] `tests/test_ids.py`: ULID shape and ordering, short id alphabet.
- [ ] A `conftest.py` fixture that sets `POSTOFFICE_HOME` to `tmp_path` for every test.
- [ ] Command: `bash factory/checks.sh`.

### Manual (Troy's Mac)

None.

## Tasks

### Backend
- [ ] Create `pyproject.toml`, the `src/postoffice/` package, `uv.lock`, and ruff and pytest config
- [ ] Write `schema.sql` from the design, with `repos.description` and the append-only trigger
- [ ] Write `config.py` (data home resolution) and `db.py` (`connect`, WAL, foreign keys, `user_version`, seed)
- [ ] Write `ids.py`
- [ ] Add the `cli.py` stub and the console script
- [ ] Update `AGENTS.md` Setup and Validation

### Dependencies
- [ ] Pin `mcp`, `pytest` and `ruff` in `uv.lock`; run `uvx pip-audit`; list the versions in Technical Notes of the PR

### Branch and pull request
- [ ] The factory's branch and PR rules apply.

## PR checklist

- [ ] Each acceptance criterion mapped to its test
- [ ] How to verify: `uv sync && bash factory/checks.sh`
- [ ] Mac-only follow-up: None

## Files likely touched

- `pyproject.toml`, `uv.lock` — new project
- `src/postoffice/__init__.py`, `config.py`, `db.py`, `ids.py`, `cli.py`, `schema.sql` — new
- `tests/conftest.py`, `tests/test_db.py`, `tests/test_ids.py` — new
- `AGENTS.md` — Setup and Validation sections

## Technical Notes

Load `schema.sql` with `importlib.resources`, so it ships inside the package. Use `CREATE TABLE IF NOT EXISTS` and insert the seed with `INSERT OR IGNORE`. Timestamps are UTC ISO 8601 strings with a `Z` suffix; put the one helper that formats them in `db.py`. Unknown booleans are stored as NULL, not 0.

## Blockers

None.

---

*Created: 2026-12-04*
