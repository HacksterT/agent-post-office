---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S03: Revoke errors must not echo the input

**Feature:** F03 — Parking Lot
**Captured from:** factory job 002-f01-s02-credentials-audit (#3, PR #19), round-1/review-security.md Notes 1
**Priority:** Should-Have

## Summary

In `src/postoffice/auth.py`, `revoke` echoes the user's input in its "too short" and "not hex" errors. If the owner pastes a raw token (`postoffice admin revoke po_...`) by mistake, the token is printed to the terminal, lower-cased. The error should say what is wrong without repeating the input.

## Acceptance Criteria

- [x] `postoffice admin revoke po_<raw token>` and `revoke abc` exit non-zero with a message that does not contain the argument, and a test asserts the argument is absent from stdout and stderr.

## Tasks

- [x] Remove the input from the two error messages in `revoke`, keeping the stated minimum of 8 hex characters, and add tests.

## Technical Notes

Local exposure only; non-blocking in the review.

## Blockers

Needs the F01-S02 code (PR #19) merged to main first.

---

*Created: 2026-12-04*
