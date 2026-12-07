---
type: story
feature: F09
status: completed
created: 2026-12-06
priority: must-have
---

# F09-S01: `postoffice glance`: the counts as one JSON line

**Feature:** F09 - Desk tile
**Priority:** Must-Have

## Summary

Add `postoffice glance`, a local command that prints what is waiting on Troy as one JSON line:
letters in his line, flagged letters he hasn't reviewed, and Certified letters waiting for his
signature. It reads the store read-only and writes nothing. The desk tile (F09-S02) runs it, and
it is useful from a terminal on its own.

## Context

Read AGENTS.md first, above all the Window and Postmaster sections. The three numbers already
appear in the window (`src/postoffice/window.py`):

- **In line:** the `troy` column's `<n> in line`, its unacked deliveries. Certified and rejected
  letters are left out everywhere by the shared condition `mail.NOT_HELD`.
- **Flagged:** the Postmaster column's `Flagged, for your information` list: each flagged letter
  on the counter with no review mark yet (`screening_reviews`), counted once however many boxes
  it went to. "On the counter" is the `/api/mail` set: every unacked delivery plus the acked ones
  from the last 8 hours (`HANDLED_HOLD_HOURS`), at most `HANDLED_CAP_PER_BOX` per box.
- **To sign:** the Certified letters, as `admin.list_certified` lists them.

The window reads the store through a `mode=ro` SQLite URI (the read-only connection helper near
line 453 of `window.py`). The data home is `$POSTOFFICE_HOME`, else `~/PostOffice`.

## Scope

- `postoffice glance`: prints exactly `{"in_line": <n>, "flagged": <n>, "to_sign": <n>}` as one
  line of compact JSON and exits 0.
- The three counts come from the same queries or helpers the window uses, shared rather than
  copied, so the tile and the window can't disagree.
- AGENTS.md (a short Glance section) and `docs/setup.md` (one line).

## Out of Scope

- The tile app (F09-S02, F09-S03).
- Any MCP tool, window route or network call.
- The F08 open counter.

## Acceptance Criteria

- [ ] With mail in troy's line, unreviewed flagged letters and Certified letters, `postoffice
      glance` prints the three counts matching what the window shows for the same store.
- [ ] A flagged letter sent to three boxes counts once; a reviewed one (any mark) doesn't count;
      a flagged letter acked more than 8 hours ago doesn't count.
- [ ] A Certified letter counts in `to_sign` and never in `in_line`; a released one counts in
      `in_line` while unacked; a rejected one counts nowhere.
- [ ] The command opens the store read-only, writes nothing (no audit row, no file mode change)
      and needs no token, Keychain item or server.
- [ ] With no `postoffice.db` in the data home it prints `postoffice: no post office store at
      <home>` on stderr, nothing on stdout, exits 1 and creates nothing.
- [ ] Output never contains a summary, sender, message id or any other mail content.

## Test Plan

### Automated

Command: `bash factory/checks.sh`.

- [ ] `tests/test_glance.py`: each criterion above, on a temporary home seeded through the
      existing helpers; one test compares the counts with the window's `/api/mail` and Certified
      routes on the same store.
- [ ] A test that the store's bytes and the audit log are unchanged after the command.

### Manual (Troy's Mac)

None.

## Tasks

### Backend
- [ ] Factor the window's flagged-list and in-line counting into shared functions if they are
      not already reusable
- [ ] `glance` in `cli.py` (or a small `glance.py`), read-only connection, JSON out
- [ ] AGENTS.md and `docs/setup.md`

### Branch and pull request
- [ ] Branch `cursor/f09-s01-glance-command` from `main`; one PR titled `F09-S01: postoffice glance`

## PR checklist

- [ ] Each acceptance criterion mapped to its test
- [ ] How to verify: `bash factory/checks.sh`; then `postoffice glance` on a test home
- [ ] Mac follow-up: None

## Files likely touched

- `src/postoffice/cli.py`, maybe `src/postoffice/glance.py`
- `src/postoffice/window.py` (shared counting only, no behavior change)
- `tests/test_glance.py`
- `AGENTS.md`, `docs/setup.md`

## Technical Notes

Counts only, by design: the tile is visible to anyone at the desk, and agents can run the
command too. The tile runs it on each store change, so it must stay fast (one read-only
connection, three queries).

## Blockers

None.

---

*Created: 2026-12-06*
