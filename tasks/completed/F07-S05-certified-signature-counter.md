---
type: story
feature: F07
status: completed
created: 2026-12-06
priority: should-have
---

# F07-S05: Certified mail looks and reads like a signature counter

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

The Certified tray and its release dialog look like everything else. Give them the green of a
certified-mail label and the words of signing for a letter.

## Scope

- Tray: a certified green treatment (a green band or border and green heading), distinct from
  flagged red.
- Header count: hidden at 0; a green pill "Certified <n>" above 0.
- Release dialog: heading "Sign for this letter", the existing PIN field and message line
  unchanged in behavior, and a short signature line under the field.

## Out of scope

Any change to the release or reject API, the PIN rules, or the dialog's focus and clearing
behavior.

## Acceptance Criteria

- [ ] With no Certified letters the header count is not shown; with some, it shows as a green pill with the count.
- [ ] The release dialog's heading reads "Sign for this letter"; the PIN field keeps every attribute AGENTS.md lists.
- [ ] The tray's green has at least 4.5:1 contrast for its text.
- [ ] Existing certified window tests pass.

## Test Plan

Automated: extend the existing window tests (`tests/test_window.py`, `tests/test_window_static.py`)
for every criterion that is testable from the API or the static files, plus `bash factory/checks.sh`.
The UI reviewers check the rest in a browser against a throwaway store.

## Blockers

None.
