---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-06
priority: must-have
---

# F03-S76: A screening log and a strictness review for the postmaster

**Feature:** F03 - Parking Lot (F06 Postmaster follow-up)
**Captured from:** Troy, 2026-12-06: "messages to and from tunnels are not ALL converted to certified...but they undergo a postmaster check and a set of rules is applied...and we need to keep a log to test how strict the rules are"
**Priority:** Must-Have

## Summary

Every letter the postmaster screens is recorded today, but only as raw rows:

- the `screenings` row (status, rule ids, reason, model, rules-file hash);
- one `postmaster_screen` audit row per verdict (status, rules, latency, hash).

Troy has no way to read them together, or to judge whether the rules are too strict (clean letters flagged and held) or too loose (letters that should have been flagged went through). Add a local, owner-only screening log and a strictness review. Troy can then mark verdicts, compare one version of the rules file against the next, and tune `postal-rules.md` from evidence.

## Scope

- **`postoffice postmaster log [--since YYYY-MM-DD] [--status S] [--rule Rn] [--door internal|tunnel] [--limit N] [--json]`**
  - One line per screened letter, newest first: screened time, message id, sender, recipients (`box` or `box@repo`), whether it touched a tunnel box, kind, verdict status, rule ids, reason, model, latency in ms (from its latest `postmaster_screen` audit row), the first 8 hex of `rules_sha256`, and Troy's review mark (below) if any.
  - A released or rejected letter also shows the verdict that held it (`flagged` or `unscreened`, from its audit rows) and Troy's decision.
  - It never prints the summary, parts or files.
  - `--json` prints one JSON object per line.
- **`postoffice postmaster review <message_id> agree|too-strict|too-lenient [--note TEXT]`**
  - Records Troy's judgment of one verdict:
    - `too-strict`: a flag or hold that should have been clear;
    - `too-lenient`: a clear that should have been flagged;
    - `agree`: the verdict was right.
  - Reviewing again replaces the mark.
  - It writes one `postmaster_review` audit row with detail `mark=<m>` and never the note.
  - The note is at most 200 characters.
- **`postoffice postmaster stats [--since YYYY-MM-DD] [--json]`**, totals grouped by `rules_sha256` prefix (so a rules edit starts a new group), each split by door:
  - letters screened;
  - counts per status (`clear`, `flagged`, `unscreened`, and for tunnel letters how many ended `certified`, `released` or `rejected`);
  - flag rate;
  - count per rule id;
  - median and 95th-percentile latency;
  - reviewed count;
  - counts of `agree`, `too-strict` and `too-lenient`;
  - "held then released" as a strictness signal. Released after a flag suggests the flag was too strict, unless Troy's review says otherwise.
- **Storage:** a new `screening_reviews` table (message_id primary key referencing messages, mark, note, reviewed_at), added by a schema version step after the current one.
- **Local only:** owner commands, never exposed over MCP or to agents; the window is out of scope for this story.
- **Docs:** AGENTS.md (Postmaster section) and `docs/setup.md` ("Tune the postal rules": run the log, review a sample, read the stats, edit `postal-rules.md`, compare the next group).

## Out of Scope

- Changing what the postmaster screens or how it decides.
- Showing the log or the review in the window (a later story).
- Keeping every past verdict of a re-screened letter. The audit rows already keep each verdict's status and rules; the log shows the current reason only.

## Acceptance Criteria

- [ ] In a temporary home with seeded letters and screenings (internal and tunnel, `clear`, `flagged`, `unscreened`, and Certified ones released and rejected), `log` prints one line per letter with the fields above, newest first. Each filter narrows the lines correctly.
- [ ] `log` output never contains a letter's summary or text part, which the test seeds with a unique marker.
- [ ] `review` stores, replaces and shows the mark, writes one `postmaster_review` audit row without the note, refuses an unknown message id or an unscreened letter with a fixed text, and refuses a note over 200 characters.
- [ ] `stats` groups by `rules_sha256` prefix and door, with correct per-status counts, flag rate, per-rule counts, latency percentiles and review tallies. Changing the rules hash in the seed data produces a second group.
- [ ] The schema step creates `screening_reviews` on an existing store at the previous version without touching other data.
- [ ] None of the three commands is reachable over MCP (the tool list is unchanged).
- [ ] AGENTS.md and setup.md say what Scope says.

## Test Plan

Unit tests with a temporary home and seeded rows, plus a CLI test of each command's output and exit codes. No model calls.

## Files Likely Touched

- `src/postoffice/postmaster.py` (or a new `src/postoffice/screening_log.py`)
- `src/postoffice/cli.py`
- `src/postoffice/db.py`
- `src/postoffice/schema.sql`
- `tests/test_screening_log.py`
- `tests/test_db.py`
- `AGENTS.md`
- `docs/setup.md`

## Technical Notes

- The held verdict of a released or rejected letter is the `status` of its latest `postmaster_screen` audit row before the decision.
- Door is `boxes.door` of the sender or any recipient at read time. Say in the docs that a door changed later changes the grouping.

## Blockers

None. It builds on F06-S06 (#259, merged).

---

*Created: 2026-12-06*
