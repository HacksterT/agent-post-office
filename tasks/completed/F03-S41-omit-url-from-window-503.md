---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S41: Keep credentials out of the window's "isn't answering" text

**Feature:** F03 — Parking Lot
**Captured from:** factory job 047-f03-s37-refuse-a (#117, PR pending), round-1/review-security.md Notes
**Priority:** Should-Have

## Summary

When the window's send cannot reach the post office, `call_send` in `src/postoffice/window.py` (around line 284) returns `The post office server isn't answering at {url}.` built from the full server URL. If `--server` or `$POSTOFFICE_URL` carries userinfo (for example `http://user:pw@127.0.0.1:7311/mcp`, which the loopback check still accepts), the credentials reach the browser in that 503 text. The owner supplies the URL and the page is loopback only, so impact is low, but the URL should be shown without userinfo.

## Acceptance Criteria

- [ ] With a server URL containing userinfo and an unreachable server, the 503 `error` text names the URL without the user and password; a URL without userinfo gives the same text as today. A test covers both.

## Tasks

- [ ] Strip userinfo from the URL in the `isn't answering at` message in `src/postoffice/window.py` (reuse the existing userinfo-stripping helper used for the shim's `origin` header and `admin add-repo --remote`, if one exists).
- [ ] Add a test in the window send tests.

## Technical Notes

Keep the message wording in AGENTS.md "Window" unchanged apart from the URL being shown without userinfo.

## Blockers

None.

---

*Created: 2026-12-04*
