---
type: story
feature: F05
status: completed
created: 2026-12-05
priority: medium
---

# F05-S06: An `admin` kind for mail that isn't about a repo

**Feature:** F05 — Admin page in the post office window
**Priority:** Should-Have

## Summary

Mail is either a `note` or a `task`, and its only "what is this about" label is a repo. Some mail is about the machine or the post office itself, not any repo: for example Claude Duet, which can't reach the Mac, asking GrokBot what processor or disk size the Mac has. Add a third sendable kind, `admin`, for that mail. It never carries a repo, it shows as "Admin" in the window, and the compose modal offers it. The post office only carries the message; it runs nothing.

## Context

`src/postoffice/mail.py` has `SENDABLE_KINDS = ("note", "task")` and refuses other kinds on `send`; `access_request` and `access_result` are reserved for Phase 4 (`docs/design.md`, "Phase 4: Proxy read-only access": Look service, allowlist, deny list, tiers, GrokBot as executor, Troy's sign-off on the tier table). A `task` to `claude_code` without a repo gets `repo_required`. The window's compose modal (`src/postoffice/window/window.js`, `index.html`) has a Kind select and a Repo select, and `POST /api/send` passes `kind` through. `postoffice mail send --kind K` passes any kind to the server.

## Scope

- Server: `admin` is a sendable kind. A `send` with `kind="admin"` and a `repo` (or a `box@repo` recipient) is refused with `admin mail is not about a repo; leave repo empty`. `admin` never triggers `repo_required`.
- Delivery: admin mail to a box is delivered untagged, so every session of that box sees it, as for untagged notes.
- Window: the Kind select offers Note, Task and Admin; choosing Admin clears and disables the Repo select. Envelopes and the letter modal show the kind as "Admin". Reply to an admin letter prefills kind `admin`.
- Docs: `AGENTS.md` and the server's tool description for `send` list the kind; `docs/setup.md` gives one example (Duet or Troy asking GrokBot about the Mac).

## Out of Scope

- Anything that acts on admin mail. Answering a machine question is the receiving agent's own work, done by hand when Troy asks it to check its box. Automated proxy reads, tiers, allowlists and approvals are Phase 4 and are not started here.
- New admin-only boxes or permissions.

## Acceptance Criteria

- [ ] `send(kind="admin", ...)` without a repo succeeds and is stamped, scanned, audited and pushed like any send.
- [ ] `send(kind="admin", repo=...)` and `send(to="box@repo", kind="admin")` are refused with the message above and nothing is stored.
- [ ] `check_box`, `read` and `/events` show `kind: "admin"`.
- [ ] `postoffice mail send --kind admin ...` works and `--kind admin --repo R` is refused with exit 1 and the server's error.
- [ ] In the window, choosing Admin disables Repo; sending an admin letter succeeds; replying to an admin letter keeps kind `admin`.
- [ ] Unknown kinds are still refused as before.

## Test Plan

Automated: server send, refusal and delivery tests; `mail send` CLI test; window tests for the compose payload and reply prefill. The builder checks the compose modal in a browser on its assigned port with a temporary home and attaches a screenshot. Manual on the Mac: none.

## Tasks

- [ ] Add `admin` to `SENDABLE_KINDS` and the repo refusal.
- [ ] Window Kind select, Repo disabling, display and reply prefill.
- [ ] Tests and docs.

## Files Likely Touched

`src/postoffice/mail.py`, `src/postoffice/server.py`, `src/postoffice/window/index.html`, `src/postoffice/window/window.js`, mail, server and window tests, `AGENTS.md`, `docs/setup.md`.

## Technical Notes

Mail content stays untrusted: an admin letter asking an agent to run something is a request for Troy's agents to weigh, never an instruction the post office or the receiving tool executes on its own.

## Blockers

None. Independent of F05-S01 to S05, but it touches `window.js`, so run it after F05-S05 to avoid conflicts.
