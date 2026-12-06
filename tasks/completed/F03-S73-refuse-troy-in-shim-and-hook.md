---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-06
priority: should-have
---

# F03-S73: Refuse the troy box in the shim and the SessionStart hook

**Feature:** F03 - Parking Lot
**Captured from:** factory job 092-f06-s06-certified-mail (#215, PR #259), round-1/review-security.md Notes 1
**Priority:** Should-Have

## Summary

Letters from `troy` are never held for Certified screening, even to a tunnel box (owner decision in F06-S06). Only `postoffice mail` refuses `POSTOFFICE_BOX=troy` (`client.py`); the shim and the SessionStart hook load the token with `token.load_token()` and do not. A local process that can read the troy Keychain item can start `postoffice shim` as troy and send to a tunnel box without the hold. Making the window the only troy sender closes that path.

## Acceptance Criteria

- [ ] With `POSTOFFICE_BOX=troy`, `postoffice shim` makes no connection and each tool call returns a fixed error saying only the window sends as troy; the token and Keychain are not read.
- [ ] With `POSTOFFICE_BOX=troy`, `postoffice hook session-start` prints nothing on stdout, one fixed `postoffice hook: ...` line on stderr, and exits 0, without reading the token.
- [ ] Other boxes behave as before; the window's own troy token read is unchanged.
- [ ] AGENTS.md Shim and SessionStart hook sections state the refusal.

## Tasks

- [ ] Add the box check in `shim.py` and `hook.py` before `token.load_token()`, reusing the wording of `client.py`.
- [ ] Add tests for the shim and hook with a stubbed Keychain proving it is never read for troy.
- [ ] Update AGENTS.md.

## Technical Notes

`postoffice mail` already refuses troy before the Keychain is read (client.py:172). The window reads the troy token through its own path, not `load_token` as shim/hook do; keep it working.

## Blockers

None.

---

*Created: 2026-12-06*
