---
type: prd
feature: F05
status: completed
created: 2026-12-05
priority: high
---

# F05: Admin page in the post office window

## Overview

**Problem.** Every admin task (adding a repo, adding a box, issuing or revoking a token) needs the `postoffice admin` CLI, and there is no way at all to stop a repo or a box once it is added.

**Goal.** Troy manages repos, boxes and tokens from an admin page in the post office window: add, list, deactivate and reactivate repos and boxes, and issue, list and revoke tokens. Deactivating replaces removal, so history stays intact and every change can be undone.

## Context

The window (`postoffice window`, F04) is a loopback-only Starlette app admitted by a launch key, with a session cookie, a Host check, a strict CSP and a CSRF-guarded `POST /api/send`. By design it never writes the store: it reads on a `mode=ro` SQLite connection and sends through the server's MCP `send` tool. This feature deliberately changes that: admin actions write the store from the window process, the same way the admin CLI does. Troy chose this on 2026-12-05, including token management from the browser, against the recommendation to keep tokens CLI-only. The stories below contain that risk: a token never appears in a response, the page or a log; it goes only to the Keychain or the token file.

Boxes already have an `active` column, and an inactive box's tokens get 401 and its `/events` streams end. Repos have no such column yet.

## Stories

| ID | Title | Priority | Status |
| --- | --- | --- | --- |
| F05-S01 | Deactivate and reactivate repos | Must-Have | completed |
| F05-S02 | Deactivate and reactivate boxes from the CLI | Must-Have | completed |
| F05-S03 | Window admin API for repos and boxes | Must-Have | completed |
| F05-S04 | Window admin API for tokens | Must-Have | completed |
| F05-S05 | Admin page in the window | Must-Have | completed |
| F05-S06 | An `admin` kind for mail that isn't about a repo | Should-Have | completed |
| F05-S07 | Write one letter to several boxes from the window | Should-Have | completed |

S01 and S02 are independent. S03 needs S01 and S02. S04 needs S03 (it reuses its guard and write path). S05 needs S03 and S04. S06 is independent but runs after S05 (both touch `window.js`). S07 runs after S06 for the same reason. Each story file is the building agent's whole prompt.

## Non-Goals

- Deleting repos, boxes or credentials. Deactivate and revoke only.
- Writing the `.env` record from the window. `--env-file` stays CLI-only.
- Editing a box's card, notify settings or display name after creation, or a repo's path.
- Any admin action over MCP, or from any agent. The window and the CLI are the only admin surfaces.
- Exposing the window beyond loopback.
- Proxy reads of the Mac for cloud agents (Duet asking GrokBot about hardware, files or settings) as an automated service. That is Phase 4 of `docs/design.md`; S06 only gives such questions a mail kind.

## Dependencies

- F04 (the window) and F03-S47 (token file), both merged.

## Success Metrics

- Troy adds a repo, deactivates it and reactivates it from the page, and a Claude Code session in that repo stops and resumes seeing its repo mail accordingly.
- Troy issues a token for a new box into the Keychain from the page, and that agent's `whoami` works, with no token ever shown in the browser.
- Every admin action from the page writes the same audit row as its CLI form, marked `via=window`.

## Premortem

1. **A token leaks through the browser** (response body, error text, console, server log). S04 forbids it and its tests assert the token string appears in no response and no log line.
2. **A cross-site page drives admin actions.** S03 puts every admin `POST` behind the same CSRF, Origin and JSON checks as `/api/send`, plus a small body cap. Tested.
3. **Troy locks himself out of the window.** S03 refuses deactivating `troy` from the window; revoking a `troy` credential is allowed but the page warns that sending stops until a new `troy` token is issued to the Keychain, which the page can do.
4. **Two writers on one store** (`serve` and the window). Both use `db.connect` (WAL); each admin request opens its own connection and commits in one transaction. S03 tests an admin write while the server holds the store.
5. **Inactive repos half-applied** (hidden from compose but still resolved by the shim, or vice versa). S01 lists every query that reads `repos` and makes each one skip inactive repos.

## Open Design Decisions

- Whether deactivating a repo should also pause delivery of mail already tagged to it. Default in S01: existing deliveries are untouched, but sessions in that repo no longer resolve it, so tagged mail waits until it is reactivated.
