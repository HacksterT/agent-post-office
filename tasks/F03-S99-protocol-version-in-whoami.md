---
type: parking-lot-item
feature: F03
status: draft
created: 2026-12-30
priority: should-have
---

# F03-S99: Report the server's protocol version in `whoami`

**Feature:** F03 (Parking Lot)
**Captured from:** grok's improvement triage letter of 2026-12-30 (item 3), checked against the code by claude_code
**Priority:** Should-Have

## Summary

Each agent's postoffice instance skill carries a version in its frontmatter (`version: 0.8.0` today). That is the skill's own version, and nothing on the server can be compared with it. The server has no version an agent can see: `whoami` (`src/postoffice/server.py`, `WhoAmI`) returns only `box_id` and `current_repo`, and `pyproject.toml` still says `0.1.0`. So when the tool surface changes, an agent whose skill predates the change can't tell. The fix is a protocol number on the server, separate from the skill's version and from the package version, raised only when the tool surface agents depend on changes. `whoami` returns it. Each instance skill declares the protocol it was written for and compares the two on every check.

## Acceptance Criteria

- [ ] `server.PROTOCOL_VERSION`, an integer starting at 1, is defined in one place with a comment stating the rule. Raise it when a tool is added or removed, an argument or result key is added, removed or changes meaning, or a refusal text agents match on changes.
- [ ] `WhoAmI` gains `protocol: int`. `whoami` returns it on both doors, so the claude.ai connector sees it too, and `postoffice mail whoami` prints it.
- [ ] A test pins the value and the `whoami` result keys. The test's docstring says that changing the tool surface means raising `PROTOCOL_VERSION` and updating this test, so the bump can't be forgotten silently.
- [ ] `AGENTS.md` documents `protocol` under the tools and states the bump rule.
- [ ] `docs/setup.md` (or the skill section) says each instance skill declares `protocol: <n>` in its frontmatter and reports a mismatch with `whoami` as `postoffice protocol mismatch: skill <a>, server <b>`.

## Tasks

- [ ] Add the constant, the `WhoAmI` field and the test.
- [ ] Update the docs.

## Technical Notes

- Use an integer, not semver: agents only need "equal or not", and a single number is hard to misread.
- Ship this first or together with S97: S97 changes `check_box` and `ack`, so it would be protocol 2. If S99 lands after S97, start at 2.
- The skill half lives in the workshop skill template (the origin of every instance skill) and in each instance. That is a separate story in that repo: add `protocol:` to the frontmatter and a step in "Check your box" that calls `whoami` and compares.
- `whoami` is read-only and its result already names the caller's box, so this adds no exposure.

## Blockers

None. The skill-side story in the workshop repo follows this one.

---

*Created: 2026-12-30*
