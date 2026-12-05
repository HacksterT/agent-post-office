---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-04
priority: should-have
---

# F03-S33: Keep the channel content line to one line for every Unicode line break

**Feature:** F03 — Parking Lot
**Captured from:** factory job 030-f03-s21-escape-the (#68, PR #101), round-1/review-security.md Notes
**Priority:** Should-Have

## Summary

`mail.send` (`src/postoffice/mail.py`) rejects only `\n` and `\r` in a summary, and `channel_params` in `src/postoffice/shim.py` puts the summary into the `notifications/claude/channel` content line, which is documented as one line. A sender can still include `\v`, `\f`, `\x1c` to `\x1e`, U+0085, U+2028 or U+2029, so the receiving session may see the content split across lines and the summary's tail framed as separate text. The SessionStart hook already handles this: `hook.py` replaces every `str.splitlines()` boundary with a space (`LINE_BREAKS`, `one_line`). The channel path has no equivalent. F03-S21 escaped `& < > "` in the same line but left line breaks out of scope.

## Acceptance Criteria

- [ ] A summary containing `\v`, `\f`, `\x1c`, `\x1d`, `\x1e`, U+0085, U+2028 or U+2029 reaches the channel `content` as a single line, with each such character replaced by a space.
- [ ] A summary without those characters renders exactly as before, and `meta` and the server's `/events` payload are unchanged.
- [ ] `bash factory/checks.sh` passes, with a test in `tests/test_shim_channel.py` for each class of break.

## Tasks

- [ ] Replace every line boundary in the summary inside `channel_params`, reusing the hook's `LINE_BREAKS` table. `hook.py` imports `shim`, so move the table or helper to a place both can import without a cycle.
- [ ] Add tests for the hostile line-break summaries.

## Technical Notes

Normalise in the shim only. The server keeps the stored summary verbatim, as in F03-S21. Apply it before or after the HTML escaping; the characters do not overlap.

## Blockers

None.

---

*Created: 2026-12-04*
