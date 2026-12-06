---
type: story
feature: F05
status: completed
created: 2026-12-05
priority: high
---

# F05-S05: Admin page in the window

**Feature:** F05 — Admin page in the post office window
**Priority:** Must-Have

## Summary

Add an admin page to the post office window, reached from a button on the counter's plate, with three sections: Repos, Boxes and Tokens. Each lists what exists, marks inactive or revoked rows, and offers the actions the F05-S03 and F05-S04 routes provide. It matches the counter's brass-and-wood look and works with the keyboard.

## Context

The window's static page is `src/postoffice/window/index.html`, `window.css` and `window.js`, served under a strict CSP (no inline script or style). It fetches `/api/session` for `{csrf, can_send, reason}` and sends `X-Window-CSRF` on `POST /api/send`. F05-S03 adds `/api/admin/repos` and `/api/admin/boxes` (list, add, deactivate, reactivate) and F05-S04 adds `/api/admin/tokens` (list, issue, revoke). Errors come back as `{"error"}`; the token routes never return a token.

## Scope

- An "Admin" button on the plate opening the admin view (a separate route such as `/admin` serving the same assets, or a view toggle; builder's choice, but the URL must not carry the launch key).
- Repos: table (id, path, description, status); add form with one required field, the absolute path (placeholder `/Users/<you>/Projects/<repo>`), and an optional description; the page shows the id and remote the server derived; Deactivate or Reactivate per row.
- Boxes: table (id, name, status, live credentials); add form (id, name); Deactivate or Reactivate per row, with no Deactivate on `troy`.
- Tokens: table (box, label, hash prefix, created, revoked); issue form (box from the box list, label, Keychain and Token file checkboxes, Token file disabled for `troy`); Revoke per live row.
- Confirmation before Deactivate box and Revoke, naming the box or prefix.
- Errors and warnings from the API shown next to the action, as text.

## Out of Scope

- Any action the API doesn't offer. Showing a token. Editing rows.

## Acceptance Criteria

- [ ] Every action calls its route with the CSRF header and refreshes its table on success.
- [ ] API errors and the troy revoke warning appear as text near the action; nothing is shown in an `alert()`.
- [ ] Deactivate box and Revoke ask for confirmation, and nothing is sent if Troy cancels.
- [ ] `troy` has no Deactivate button, and the Token file checkbox is disabled when `troy` is chosen.
- [ ] Inactive and revoked rows are visibly distinct (not by colour alone).
- [ ] All controls are reachable and usable by keyboard, with visible focus and labelled inputs.
- [ ] No inline script or style; the existing CSP is unchanged.
- [ ] Returning to the counter shows the effect: a deactivated box's column is gone and a deactivated repo is gone from the compose Repo list.

## Test Plan

Automated: the existing window page tests extended for the admin view (served, assets load under the CSP, the plate button is present). The builder drives the page in a browser on its assigned port with a temporary home and stubbed Keychain, and puts screenshots in the PR. Manual on the Mac: add, deactivate and reactivate a repo and a box; issue a Keychain token for a test box and revoke it.

## Tasks

- [ ] Admin view markup and the plate button.
- [ ] Styles in `window.css`, matching the counter.
- [ ] Repos, Boxes and Tokens sections in `window.js`, with forms, confirmations and error text.
- [ ] Tests and `AGENTS.md` (Window) describing the page.

## Files Likely Touched

`src/postoffice/window/index.html`, `src/postoffice/window/window.css`, `src/postoffice/window/window.js`, possibly `src/postoffice/window.py` for the route, window tests, `AGENTS.md`.

## Technical Notes

Build table rows with DOM methods and `textContent`, never `innerHTML` with API values: repo paths, descriptions and labels are owner input but are still rendered as text.

## Blockers

F05-S03 and F05-S04.
