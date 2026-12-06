---
type: story
feature: F05
status: completed
created: 2026-12-05
priority: high
---

# F05-S01: Deactivate and reactivate repos

**Feature:** F05 — Admin page in the post office window
**Priority:** Must-Have

## Summary

A registered repo can't be stopped today: `postoffice admin add-repo` exists, but nothing removes or pauses one. Add an `active` flag to repos and two admin commands, `deactivate-repo <repo_id>` and `reactivate-repo <repo_id>`. An inactive repo keeps its row and its mail history, but every place that reads `repos` treats it as unregistered: it is not listed to agents, sessions in it no longer resolve to it, and new mail can't be tagged to it. Reactivating restores all of that.

## Context

`src/postoffice/schema.sql` defines `repos (repo_id, path, remote, description)` with no active flag; `db.connect` applies the schema on every open and tracks migrations with `PRAGMA user_version` (`SCHEMA_VERSION` in `src/postoffice/db.py`). `CREATE TABLE IF NOT EXISTS` does not add a column to an existing table, so the column needs a migration step for stores below the new version, in the same transaction that sets `user_version`, like the existing version-2 step.

Queries that read `repos` today (all must skip inactive repos):
- `src/postoffice/mail.py` around line 122: `list_repos` results.
- `src/postoffice/mail.py` around line 170: resolving the caller's repo from the shim's repo headers (path and remote).
- `src/postoffice/mail.py` around lines 268 and 276: validating a `repo` argument on `send` and listing repo ids for `repo_required`.
- `src/postoffice/window.py` around line 394: the compose modal's repo list (`GET /api/repos`).
- `src/postoffice/cli.py` `add_repo` and `repos`: admin views, which must still see inactive repos (see criteria).

Boxes already follow this pattern with `boxes.active`.

## Scope

- Schema: `repos.active INTEGER NOT NULL DEFAULT 1`, with a migration for existing stores; bump `SCHEMA_VERSION`.
- Admin CLI: `deactivate-repo <repo_id>` and `reactivate-repo <repo_id>`, each writing one audit row (`admin_deactivate_repo`, `admin_reactivate_repo`, detail `repo=<id>`).
- `admin repos` shows every repo with a status column (`active` or `inactive`).
- Every non-admin read of `repos` skips inactive repos.

## Out of Scope

- Deleting a repo row.
- Any change to existing deliveries tagged with the repo.
- The window admin API and page (F05-S03, F05-S05).

## Acceptance Criteria

- [ ] A store created before this change opens with every existing repo active, and `user_version` is the new `SCHEMA_VERSION`.
- [ ] `postoffice admin deactivate-repo <id>` marks it inactive and prints `deactivated repo <id>`; `reactivate-repo <id>` marks it active and prints `reactivated repo <id>`. Each writes one audit row as above.
- [ ] An unknown repo id is refused with `postoffice: no such repo: <id>` and exit 1; deactivating an inactive repo or reactivating an active one is refused with `postoffice: repo <id> is already inactive` (or `active`), exit 1, and no audit row.
- [ ] `postoffice admin repos` lists inactive repos too, with the status column.
- [ ] `list_repos` omits inactive repos.
- [ ] A shim session whose repo headers match an inactive repo resolves to no repo: `whoami` shows no `current_repo`, and `check_box` returns only untagged mail.
- [ ] `send` with `repo` set to an inactive repo is refused as for an unknown repo, and `repo_required` lists only active repo ids.
- [ ] `GET /api/repos` in the window omits inactive repos.
- [ ] `add-repo` with the id or path of an inactive repo is refused with a message naming the inactive repo and saying to reactivate it.
- [ ] Reactivating restores every behaviour above.
- [ ] `AGENTS.md` (Admin section) documents both commands and what inactive means.

## Test Plan

Automated, with the fixtures' temporary data home: migration from a version-2 store; each CLI command and refusal; `list_repos`, header resolution, `send` validation and `repo_required` against an inactive repo; `/api/repos`; reactivation. Manual on the Mac: none.

## Tasks

- [ ] Add the column, the migration step and the version bump.
- [ ] Add the two admin commands and the status column in `repos`.
- [ ] Filter inactive repos in the mail and window queries listed above.
- [ ] Update `add-repo`'s clash checks.
- [ ] Tests and `AGENTS.md`.

## Files Likely Touched

`src/postoffice/schema.sql`, `src/postoffice/db.py`, `src/postoffice/cli.py`, `src/postoffice/mail.py`, `src/postoffice/window.py`, `tests/test_admin_cli.py`, `tests/test_db.py`, mail and window tests, `AGENTS.md`.

## Technical Notes

Put the deactivate and reactivate logic in functions that take a connection and raise `Refused` (or a shared error type), not inline in the CLI handler: F05-S03 calls the same functions from the window.

## Blockers

None.
