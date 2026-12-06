---
type: story
feature: F07
status: completed
created: 2026-12-06
priority: should-have
---

# F07-S04: Each box's column becomes a teller window (look A)

**Feature:** F07 - Window as a teller counter
**Priority:** Should Have

## Context

The post office window (`postoffice window`, `src/postoffice/window.py` and
`src/postoffice/window/` with `index.html`, `window.css`, `window.js`) is Troy's view of every
box. Design Boy reviewed it on 2026-12-06 (review v1, forwarded by grok) and Troy decided: handled
mail is held 8 hours, and the look is A, the vintage brass counter, with condensed sans type for
window signs only. The window must only evoke a post office: no USPS eagle, wordmark or other
trademarked marks. Read AGENTS.md's Window section first; every rule there (read-only mail views,
CSRF and Origin guard, text set with `textContent`, no `alert()`) still holds.

## Summary

The columns read as rows of PO box doors; Troy wants people at a teller window. Turn each column
header into a window sign in look A: wood and brass kept, a marble or terrazzo counter band,
green-shaded lamp dots, and condensed sans type for the signs only (serif stays inside letters).

## Scope

- Header: "Window <n>" sign (n is the column's position), the agent's display name under it, and a
  status lamp, lit "Open" for an active box (inactive boxes are already not shown, so the lamp
  shows Open; keep the element for later use).
- "<n> unacked" becomes "<n> in line", plus "Now serving: <summary of the oldest unacked letter>"
  (one line, ellipsized), or "No one in line".
- A 10px counter ledge with a lighter top edge under the sign; at most a faint 1px glass sheen on
  the header.
- Plate buttons: "Write a letter" stays; "Admin" becomes "Back office" (the `/admin` page and its
  title follow).

## Acceptance Criteria

- [ ] Each column header shows "Window <n>", the display name, the lamp and "<n> in line".
- [ ] "Now serving" shows the oldest unacked letter's summary, or "No one in line".
- [ ] The Admin button reads "Back office" and still opens `/admin`.
- [ ] The sign type is a condensed sans from a local or system font stack (no web font fetched from the network).
- [ ] No USPS eagle, wordmark or other trademarked mark appears.

## Test Plan

Automated: extend the existing window tests (`tests/test_window.py`, `tests/test_window_static.py`)
for every criterion that is testable from the API or the static files, plus `bash factory/checks.sh`.
The UI reviewers check the rest in a browser against a throwaway store.

## Blockers

None.
