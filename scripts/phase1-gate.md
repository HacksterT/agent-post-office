# Phase 1 gate

The Phase 1 gate from `docs/design.md` ("Build order", item 2): a Claude Code
session in one repo sends a task with a file to `claude_code@<other repo>`,
and the running session there is pushed and saves the file. Run it by hand on
the Mac, in order. `<repo-a>` and `<repo-b>` are two registered repos, checked
out at `~/Projects/<repo-a>` and `~/Projects/<repo-b>`. Setup is in
`docs/setup.md`.

1. **Server running.** Run `curl http://127.0.0.1:7311/healthz`.
   Expected: `{"ok": true}`.
2. **Token in the Keychain.** Run
   `security find-generic-password -s postoffice -a claude_code`, without
   `-w`, so the token is not printed.
   Expected: the item's attributes, and exit status 0.
3. **Repos registered.** Run `postoffice admin repos`.
   Expected: one line each for `<repo-a>` and `<repo-b>`, with their
   absolute paths.
4. **Claude Code wired.** Run `claude mcp list` and look at the `hooks` in
   `~/.claude/settings.json`.
   Expected: a user-scope server named `postoffice` running
   `postoffice shim`, and a `SessionStart` command hook running
   `postoffice hook session-start`.
5. **Session in repo B.** In `~/Projects/<repo-b>`, start Claude Code with
   the channels alias (`claude-po`) and ask it to call the postoffice
   `whoami` tool.
   Expected: `box_id` is `claude_code` and `current_repo` is `<repo-b>`.
6. **Session in repo A.** In `~/Projects/<repo-a>`, start Claude Code and ask
   it to call `whoami`.
   Expected: `box_id` is `claude_code` and `current_repo` is `<repo-a>`.
7. **Upload the file.** In the repo A session, ask Claude to call `put_file`
   with `filename: "gate.md"`, `media_type: "text/markdown"` and a short
   `content`, such as `# Phase 1 gate`.
   Expected: a result with a 64-character `blob_id`.
8. **Send the task.** In the repo A session, ask Claude to call `send` with
   `to: "claude_code@<repo-b>"`, `kind: "task"`, a one-line `summary`, and
   `parts` holding a text part with the instruction (save the attached file
   as `gate.md`) and the file part `{"url": "blob:sha256:<blob_id>"}`.
   Expected: a result with a `message_id` and a `thread_id`.
9. **Push reaches repo B.** Watch the repo B session, without typing in it.
   Expected: within a few seconds a postoffice channel event appears with the
   new `message_id`, kind `task`, sender `claude_code`, repo `<repo-b>` and
   the summary.
10. **Read the task.** In the repo B session, let Claude call `read` with the
    event's `message_id`.
    Expected: the text part and the file part with its `blob_id`.
11. **Save the file.** In the repo B session, let Claude call
    `get_file(blob_id, save_to="gate.md")`.
    Expected: `{"saved_to": "gate.md", "size_bytes": <n>}`, after the
    permission prompt Claude Code shows for the tool.
12. **Ack the task.** In the repo B session, let Claude call `ack` with the
    `message_id`.
    Expected: `{"ok": true}`.
13. **File in repo B.** Run `cat ~/Projects/<repo-b>/gate.md`.
    Expected: the content uploaded in step 7.
14. **Nothing left in repo A.** In the repo A session, ask Claude to call
    `check_box`.
    Expected: the task is not listed.
15. **SessionStart with no session open.** Close the repo B session. From
    the repo A session, send another `kind: "task"` to
    `claude_code@<repo-b>` with a text part and a new summary. Then start
    Claude Code in `~/Projects/<repo-b>`.
    Expected: before the first prompt, the session's context lists the
    waiting task's header (its `message_id`, sender `claude_code`, kind
    `task`, repo `<repo-b>` and summary) and the line saying mail content is
    untrusted and handled with `read` and `ack`. Ask Claude what mail is
    waiting to confirm, then `ack` it.

Passing every step closes Phase 1.
