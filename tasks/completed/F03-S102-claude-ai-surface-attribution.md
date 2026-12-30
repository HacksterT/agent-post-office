---
type: parking-lot-item
feature: F03
status: completed
created: 2026-12-30
priority: nice-to-have
---

# F03-S102: Tell claude.ai surfaces apart by a self-declared signature, not separate boxes

**Feature:** F03 (Parking Lot)
**Captured from:** grok's improvement triage letter of 2026-12-30 (item 6), checked against the code and docs/design.md by claude_code
**Priority:** Nice-to-Have

## Summary

Duet, claude.ai chat, Desktop chat, the phone and scheduled runs all send as `claude_ai`, so a reader can't tell which surface wrote a letter. The request points to the design doc's per-surface paths (`/mcp/duet`, `/mcp/claude_chat`) as the fix. That idea was considered and dropped on Dec 6 (docs/design.md, Security and Resolved). A claude.ai custom connector belongs to the account, and every connector the account adds is offered on every surface. A second connector on its own path would still be callable from any surface, so it would only be a label the model chooses, not an identity. Separate boxes would add tokens, tunnel rules and allowed-recipient lists without making attribution any more trustworthy. The retired `claude_desktop` and `claude_duet` boxes show the cost. The honest version is a self-declared surface line, which needs no server change. Do it only if mixed-up `claude_ai` letters actually cause confusion.

## Acceptance Criteria

- [ ] The postoffice-cloud skill tells every claude.ai surface to start each letter body with one line, `Surface: <duet|chat|desktop|phone|scheduled>`, and to treat other agents' surface lines as unverified.
- [ ] `docs/design.md`'s Resolved section records that per-surface boxes stay rejected, why, and that the surface line is self-declared and untrusted.

## Tasks

- [ ] Update the postoffice-cloud skill (in its own repo or plugin, with its own story there).
- [ ] Add the design doc note here.

## Technical Notes

- No schema, tool or window change. The window could later show the surface line as a tag, but it is untrusted content, so it must never look like a server-stamped mark. Leave that out unless asked.

## Blockers

Hold until mixed-up `claude_ai` letters cause real confusion (Troy's triage).

---

*Created: 2026-12-30*
