---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-06
priority: should-have
---

# F03-S68: Stop the alert script's base check being bypassed through the curl config

**Feature:** F03 - Parking Lot
**Captured from:** factory job 087-f03-s66-refuse-a (#242, PR pending), round-1/review-security.md Notes 1 and 2
**Priority:** Should-Have

## Summary

`scripts/telegram-alert.sh` builds a curl `--config` from `TELEGRAM_API_BASE`, escaping only `\` and `"`. A base such as `http://127.0.0.1/x<LF>url = http://evil/` passes the loopback/https check (the authority ends at the first `/`), but the newline starts a second `url =` line, so curl also POSTs `/bot<TOKEN>/sendMessage` to another host over plain http. The same works through any `https://` base. Separately, curl reads `~/.curlrc` by default, so a proxy or `url` line there can redirect the request. Only whoever controls the server's environment or home can exploit either, so this is hardening that closes holes in the base rule added by F03-S66.

## Acceptance Criteria

- [ ] A `TELEGRAM_API_BASE` containing any control or whitespace character (including a newline) makes the script exit 1 with one fixed `telegram-alert:` line on stderr, nothing on stdout and no curl run, for `https://` and loopback `http://` bases alike.
- [ ] The script runs curl with `-q` (or `--disable`) as its first argument so `~/.curlrc` is ignored, and a test shows a `.curlrc` in a temporary `HOME` has no effect.
- [ ] The default base, `https://` and loopback `http://` bases without such characters behave as before and the existing tests pass.

## Tasks

- [ ] Add the control/whitespace refusal to `base_allowed()` (for example `case "$1" in *[[:cntrl:][:space:]]*) return 1`).
- [ ] Add `-q` as curl's first argument.
- [ ] Add tests for a newline base and for an ignored `.curlrc`; note the rules in the `scripts/telegram-alert.sh` paragraph of `AGENTS.md`.

## Technical Notes

Test with the recording stub `curl` on `PATH` used by the refusal tests in `tests/test_alerts.py`. No change to `src/postoffice/alerts.py` or the alert command contract.

## Blockers

None. F03-S66 (#242) must be merged first.

---

*Created: 2026-12-06*
