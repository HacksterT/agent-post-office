---
type: story
feature: F04
status: completed
created: 2026-12-04
priority: high
---

# F04-S02: The window page: box columns, envelopes, letter modal

**Feature:** F04 — Post office window
**Priority:** Must-Have

## Summary

Build the page Troy sees when he opens `postoffice window`: a post office counter window with one column per active box, an envelope for each piece of mail, and a modal that opens the envelope to show the header and the body. It is read-only and refreshes itself. Every message string is untrusted, so the page builds the DOM with text only and loads nothing from outside the window server.

## Context

F04-S01 delivers `postoffice window`: a loopback Starlette app that admits a browser with a launch key and cookie, sets a strict CSP (`default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; font-src 'self'; ...`), serves `/` from `src/postoffice/window/index.html`, static files from `/static/` (package data in `src/postoffice/window/`), and these read-only JSON endpoints:

- `GET /api/boxes` → `[{box_id, display_name}]`, `troy` first.
- `GET /api/mail[?since=<message_id>]` → delivery headers: `message_id, thread_id, sender_box, recipient_box, recipient_repo, kind, summary, task_state, created_at, read_at, acked_at, notified_at, has_files`. Per box: unacked deliveries plus the 20 most recent acked.
- `GET /api/messages/<id>` → all headers, `parts` (text strings, data JSON, file parts as `{filename, media_type, size_bytes}`), all deliveries, and `thread` (`[{message_id, sender_box, summary, created_at}]`).

The CSP forbids inline scripts and styles, so all script goes in `window.js` and all style in `window.css`. No build step, no npm, no third-party libraries, no web fonts from outside (system font stacks, or a font file shipped in `src/postoffice/window/` under a permissive licence noted in `NOTICE.md`). The repo checks are `bash factory/checks.sh` (ruff, mypy, pytest); there is no JavaScript test runner, so the page's safety rules are enforced by Python tests that read the static files.

Message summaries and bodies may be written by an agent that read a poisoned web page. An HTML string rendered as markup on this page would run with the page's cookie. Text-only DOM building plus the CSP is the defence.

## Scope

- **The counter.** A full-width post office window: wood-and-brass counter frame, a header plate "Agent Post Office", and under it a row of columns. Each column head is a numbered brass PO box door with the box's display name and id and a count of unacked mail.
- **Envelopes.** Each delivery in a column is a small envelope showing sender, summary (one line, ellipsis when long), time ("2m ago", full timestamp on hover via `title`), and, when present, a repo tag and a paper-clip mark for files. States: sealed (unread), opened flap (read, not acked), and a "HANDLED" postmark (acked). A task gets a red "TASK" stamp and its `task_state` when set. Newest at the top.
- **The letter modal.** Clicking or pressing Enter/Space on an envelope opens a modal styled as an unfolded letter. Header block: From, To (every recipient with its repo and read/acked times), Repo, Kind, Task state, Thread, In reply to, Sent, Message id. Body: each text part as preformatted text that wraps; each data part as pretty-printed JSON; each file part as an "Enclosure" line (filename, type, size). Below, the thread as a list of earlier and later messages; clicking one loads it in the same modal.
- **Behaviour.** Polls `/api/mail?since=<newest id>` every 5 s and adds new envelopes with a short drop-in animation (none under `prefers-reduced-motion`); a full `/api/mail` reload every 60 s picks up state changes (read, acked). A banner shows when the window server stops answering, and a 401 shows "Session ended: open the link postoffice window printed." An empty column shows "No mail."
- **Accessibility.** Envelopes are buttons with an accessible name (`From <sender>: <summary>`); the modal is `role="dialog"` with `aria-modal`, traps focus, closes on Esc and on the close button, and returns focus to the envelope. Contrast meets WCAG AA. Columns scroll horizontally on narrow windows.
- **Safety in code.** Message-derived strings reach the DOM only through `textContent`, `createTextNode` or attribute setters for `title`/`aria-label`. `window.js` uses none of `innerHTML`, `outerHTML`, `insertAdjacentHTML`, `document.write`, `eval`, `new Function`, or string arguments to `setTimeout`/`setInterval`. No `href` or `src` is ever built from message data.

## Out of Scope

- Writing, replying, acking or marking read (F04-S03 adds writing; acking is a non-goal).
- Server endpoints or headers (F04-S01); change them only to fix a bug found here, noted in the PR.
- Blob downloads, search, filters, settings.

## Acceptance Criteria

- [ ] Opening the window with seeded mail shows one column per active box, `troy` first, each with its envelopes newest first and its unacked count.
- [ ] Sealed, opened and handled envelopes look different, and tasks carry the TASK stamp and state.
- [ ] Clicking an envelope opens the letter modal with every header field above and every part; file parts show as enclosures with no link.
- [ ] Thread entries in the modal open that message in place.
- [ ] A new send appears in its column within 5 s without a reload; an ack changes its envelope within 60 s.
- [ ] A message whose summary and text part are `<img src=x onerror=alert(1)><script>alert(2)</script>` shows those characters literally, and nothing runs.
- [ ] `window.js` contains none of the forbidden sinks listed in Scope (test reads the file), and `index.html` has no inline `<script>` body, no `style=` attribute, no `<style>` element and no external URL.
- [ ] Keyboard: Tab reaches every envelope, Enter opens, Esc closes and focus returns.
- [ ] Server stopped → banner; restarted window (new key) → session-ended message.

## Test Plan

### Automated

- [ ] `tests/test_window_static.py`: forbidden-sink scan of `window.js`; inline script/style and external-URL scan of `index.html` and `window.css` (no `http:`/`https:` URLs, no `@import`); the files are served with the CSP from F04-S01.
- [ ] Extend `tests/test_window.py` if any endpoint changes.
- [ ] `bash factory/checks.sh` passes.

### Manual (Troy's Mac)

- [ ] On the Mac mini, open the window in Safari with a few boxes of mail; send one note from a Claude Code session and watch it drop in; open it; check the HTML-injection message shows as text.

## Tasks

### Frontend
- [ ] `index.html`: counter frame, header plate, column container, modal skeleton, banner; links to `window.css` and `window.js` only.
- [ ] `window.css`: counter, brass doors, envelope states and stamps, letter modal, reduced-motion and narrow-screen rules.
- [ ] `window.js`: fetch boxes and mail, render columns and envelopes with text-only DOM building, polling and full refresh, the modal with headers, parts and thread, focus handling, error banner.
- [ ] Any image (stamps, brass texture) as inline SVG in `window.css` via `data:` URIs or as files in `src/postoffice/window/`; nothing remote.

### Backend
- [ ] `tests/test_window_static.py`.

### Branch and pull request
- [ ] One branch, one PR whose title starts with `F04-S02`, with screenshots of the counter, an open letter, and the injection test message.

## PR checklist

- [ ] Each acceptance criterion mapped to its test, or marked manual with the reason
- [ ] How to verify: `bash factory/checks.sh`, then the dev steps in AGENTS.md "Window"
- [ ] Screenshots: the counter with mail, an open letter, the injection message rendered as text
- [ ] Mac-only follow-up: the manual check above

## Files likely touched

- `src/postoffice/window/index.html`, `window.css`, `window.js`
- `tests/test_window_static.py` (new)
- `AGENTS.md`: a line on the page in the Window section

## Technical Notes

The look is a default to build from until Troy's own design notes arrive; keep colours and sizes in CSS custom properties at the top of `window.css` so a restyle is a small diff. Keep `window.js` plain ES2020 in one file with small render functions; no framework. Timestamps in the store are UTC ISO strings; show local time.

## Blockers

F04-S01 (the window server and its endpoints). Troy's design input on the look, if he wants it before the build.

---

*Created: 2026-12-04*
