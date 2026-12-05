---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S37: Refuse a non-loopback server URL for the window's send

**Feature:** F03 — Parking Lot
**Captured from:** factory job 033-f04-s03-write-and (#66, PR #111), round-2/review-security.md Notes
**Priority:** Should-Have

## Summary

`postoffice window --server URL` (or `$POSTOFFICE_URL`) names where the window sends mail, and `call_send` in `src/postoffice/window.py` puts the `troy` bearer token on that request. Nothing restricts the URL to loopback, so a misconfigured value would send the token in clear text over plain http to another host. The window and `serve` are both loopback-only by design, so the window should refuse a server URL whose host is not a loopback name.

## Acceptance Criteria

- [ ] `postoffice window` with a `--server` or `$POSTOFFICE_URL` host other than `127.0.0.1`, `::1` or `localhost` exits with a clear message and starts nothing; loopback URLs still work, and a test covers both.

## Tasks

- [ ] Validate the host of the resolved server URL in the `window` command in `src/postoffice/cli.py` (reuse the host rule `serve` and `window` already apply to `--host`).
- [ ] Add tests in `tests/test_window_send.py` or the CLI tests; note the rule in the AGENTS.md "Window" section.

## Technical Notes

If the owner ever needs a remote server, that is a separate decision; this story only closes the accidental case.

## Blockers

None.

---

*Created: 2026-12-04*
