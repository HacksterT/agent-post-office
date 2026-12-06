---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-06
priority: should-have
---

# F03-S69: Deliver a PIN lockout alert raised from the CLI or window

**Feature:** F03 - Parking Lot
**Captured from:** factory job 086-f06-s05-troy-s (#214, PR #245), round-1/review-security.md Notes 1 and 3, and decision.md "For the human" item 1

## Summary

`pin.verify` raises one `pin_lockout` alert through `alerts.raise_alert`, which hands the alert only to an `Alerter` running in the same process. Today only `postoffice serve` runs one. A lockout reached through `postoffice admin set-pin` (and, after F06-S06, `release` in the CLI or the window process) writes the `postmaster_alert` audit row but never reaches Telegram or the alert command. The lockout alert is the main control against PIN guessing (5 guesses per 15 minutes covers the 10,000 PINs in about 21 days), so it must reach the owner whichever process tripped it.

## Acceptance Criteria

- [ ] A lockout caused by 5 wrong PINs in `admin set-pin` runs the configured alert command once (stub command in a test), and writes exactly one `postmaster_alert event=pin_lockout` row.
- [ ] The same holds for a lockout caused through the window's release route once F06-S06 lands.
- [ ] The alert carries headers only: no PIN, hash or salt.
- [ ] A server-process lockout still alerts exactly once.

## Tasks

- [ ] Decide the delivery path for non-server processes (for example, the CLI and window build a short-lived `Alerter`, or run the alert command directly) and implement it.
- [ ] Add tests with a stub alert command for the CLI path and the window path.

## Technical Notes

`src/postoffice/pin.py` around lines 105-130 calls `raise_alert`; `src/postoffice/alerts.py` holds `Alerter`, built in `server.py`. Check F06-S06 (#215, `tasks/backlog/F06-S06-certified-mail.md`) first: it calls `pin.verify` from the window and CLI and does not itself cover alert delivery. Keep the hand-in after the commit, as F03-S67 does for flag alerts.

## Blockers

None. Best done before or with F06-S06.

---

*Created: 2026-12-06*
