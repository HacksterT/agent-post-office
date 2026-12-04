---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S08: Close scanner gaps for JSON control escapes and PGP key blocks

**Feature:** F03 — Parking Lot
**Captured from:** factory job 008-f01-s04-send-and (#5, PR #33), round-1/review-security.md Notes 1 and 2, and decision.md "For the human"
**Priority:** Should-Have

## Summary

`scan.find_secret` runs over the compact `parts_json`. Its start anchor accepts a word boundary or a preceding `\n`, `\r` or `\t` escape, but not the other escapes `json.dumps` emits (`\b`, `\f`, `\u00XX`). A token such as `ghp_...` right after one of those is not flagged. The `private_key` pattern also misses `-----BEGIN PGP PRIVATE KEY BLOCK-----`. Both let accidental secret leaks through the leak guard.

## Acceptance Criteria

- [x] A known-shape token placed right after `\b`, `\f` and `\u0000` inside a text part is rejected with its pattern name.
- [x] A PGP private key block header is rejected as `private_key`.
- [x] Existing no-false-positive cases (git SHAs, sha256 hex, ULIDs, prose) still pass.

## Tasks

- [x] Scan each string leaf of `parts` as well, or widen the lookbehind to `\\(?:[bfnrt]|u[0-9a-fA-F]{4})`.
- [x] Allow an optional ` BLOCK` in the `private_key` pattern.
- [x] Add tests in `tests/test_scan.py` and `tests/test_mail_send.py`.

## Technical Notes

`src/postoffice/scan.py` lines 11 and 20. The scanner guards against accidents, not against deliberate evasion such as splitting a token; do not try to defeat that.

## Blockers

Needs PR #33 (F01-S04) merged.

---

*Created: 2026-12-04*
