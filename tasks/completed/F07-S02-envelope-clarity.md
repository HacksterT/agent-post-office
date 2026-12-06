---
type: story
feature: F07
status: completed
created: 2026-12-06
priority: should-have
---

# F07-S02: Envelopes show their summary and marks in fixed places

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

An envelope's summary is cut to about 25 characters (`white-space: nowrap` in a 16rem column), and
up to eight marks (repo, clip, Task, state, Admin, Flagged, rules, Unscreened) crowd one inline
row. Give the summary two lines and give each mark its own place on the envelope.

## Scope

- Summary: a two-line clamp (`display: -webkit-box; -webkit-line-clamp: 2; white-space: normal`),
  full text still in the button's accessible label.
- Repo: the return address, small caps, top left under the flap.
- Kind (Task or Admin): a postage stamp in the top-right corner with a perforated edge (CSS
  `mask` with radial dots); the task state under it.
- Flagged: a red hand stamp across the lower right, rotated -6deg, with its rule ids.
- Unscreened: a quiet dashed tag.
- Relative time: a round postmark beside the stamp.
- Attachment clip keeps its current meaning.

## Out of scope

The handled drawer (F07-S01), the column headers (F07-S04), colors beyond the existing palette.

## Acceptance Criteria

- [ ] A 200-character summary shows on two lines, ellipsized, and the full text is in the accessible label.
- [ ] Each mark renders in its own element with its own class in the place listed above, and none of them share an inline row.
- [ ] Every mark's text is still set with `textContent` (the static tests that guard this pass).
- [ ] The button labels for flagged and unscreened letters keep their current wording.

## Test Plan

Automated: extend the existing window tests (`tests/test_window.py`, `tests/test_window_static.py`)
for every criterion that is testable from the API or the static files, plus `bash factory/checks.sh`.
The UI reviewers check the rest in a browser against a throwaway store.

## Blockers

None.
