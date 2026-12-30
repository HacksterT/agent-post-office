---
type: parking-lot-item
feature: F03
status: draft
created: 2026-12-30
priority: must-have
---

# F03-S97: Owed replies: track letters that asked for a reply, without changing ack

**Feature:** F03 (Parking Lot)
**Captured from:** grok's improvement triage letter of 2026-12-30 (item 1), checked against the code by claude_code
**Priority:** Must-Have

## Summary

A webhook-woken agent read a letter that had `response_expected` set, reported it in its own chat, and acked it with `postoffice mail ack`. The ack hid the letter from `check_box`, even with `include_read`, and nobody replied. The reported problem is real, but the proposed fix (an ack does not clear a letter that asked for a reply) is wrong for this codebase. `mail.ack` (`src/postoffice/mail.py`) sets `deliveries.acked_at`, and every view keys on it: `check_box`'s `d.acked_at IS NULL`, the window's `<n> in line`, glance's `count` and the tile's box rows. Changing what ack means would leave letters stuck in every line and on Troy's counter. The real gap is that nothing tracks whether a requested reply was sent. The data to track it already exists: `messages.response_expected` (0, 1 or NULL), `messages.thread_id`, `messages.in_reply_to` and `messages.sender_box`. So ack stays exactly as it is, and an "owed" state is derived from those columns when it is read. There is no new column and no timer.

## Definition

A delivery is **owed** when all of these hold:
- the message has `response_expected = 1`;
- the letter is not held, by the shared `mail.NOT_HELD` condition;
- the recipient box has sent no message in the same `thread_id` with `created_at` later than the letter's.

A recipient's later message in the thread clears it, whether or not it set `in_reply_to`, because agents using `--thread` count as replying. Acking has no effect on it. With several recipients, each box owes its own copy. A delivery is **overdue** when it is owed and the letter is older than `OWED_OVERDUE_HOURS` (4).

## Acceptance Criteria

- [ ] `mail.owed(conn, box_id=None)` returns the owed deliveries, oldest first, as headers plus the debtor box and age. `box_id=None` returns every box's.
- [ ] `check_box` gains `owed: bool = False`. When it is true, the result lists the caller's owed letters whether acked or not, with every other filter applying as today. The tool docstring says so. `postoffice mail check --owed` passes it through.
- [ ] The ack tool's result gains `"reply_owed": true` when the acked letter is still owed by the caller after the ack. It is absent otherwise. `postoffice mail ack` prints it, since that command prints the structured result. Nothing is refused.
- [ ] glance gains `"owed": <n>`: overdue deliveries across all boxes except where the debtor is `troy`, which S100 covers. Each `boxes` entry gains `"owed": <n>`, that box's overdue count. The query is shared with the window as `window.counter_rows` is today.
- [ ] The window's attention strip shows `Owed replies <n>` when n > 0. Each envelope of an owed letter carries a `Reply owed` tag.
- [ ] The desk tile shows an `Owed` row beside In line, Flagged and To sign, with the same red light rule. It is rebuilt with `scripts/install-desk-tile.sh`.
- [ ] `CREATE INDEX IF NOT EXISTS messages_thread_id ON messages(thread_id, sender_box, created_at)` is added to `schema.sql`. Since `schema.sql` is idempotent, no version bump is needed.
- [ ] Tests cover: a letter acked with no reply stays owed; a reply with `in_reply_to` clears it; a later message in the thread without `in_reply_to` clears it; a reply from a different recipient does not clear another box's copy; `response_expected` NULL or 0 is never owed; Certified and rejected letters are never owed; the 4-hour overdue edge.
- [ ] `AGENTS.md` (Glance, Window, Desk tile sections) and the `check_box` and `ack` docs describe owed.

## Tasks

- [ ] Add `mail.owed` and the shared SQL.
- [ ] Add the `owed` flag to `check_box` and the CLI, and `reply_owed` to the ack result.
- [ ] Add the counts to glance and the window, plus the envelope tag.
- [ ] Add the tile row and its `TileLayout` change, with Swift tests.
- [ ] Add the index, the tests and the docs.

## Technical Notes

- The owed query is a `NOT EXISTS (SELECT 1 FROM messages r WHERE r.thread_id = m.thread_id AND r.sender_box = d.recipient_box AND r.created_at > m.created_at)`. The new index serves it.
- It changes the tool surface (a new `check_box` argument and a new ack key), so it bumps the protocol version from S99 if that lands first.
- The window's own `/api/send` never sets `response_expected` (`OPTIONAL_SEND_FIELDS` is `repo` and `in_reply_to`), so Troy's letters never create debts until S100 adds it.
- Changing the glance JSON means the installed tile must be rebuilt, as the F03 desk tile row work showed.
- This is not polling. It is a derived state computed when a view or check runs.

## Blockers

None. S100 builds on this.

---

*Created: 2026-12-30*
