# Next steps: set up and test on the Mac mini

Written 2026-12-04, at the close of the factory run (see
`tasks/completed/HANDOFF-2026-12-04.md`). All of the code is merged. What
remains needs the real Mac: a real Keychain, real Claude Code sessions and a
browser. The factory never deploys, so you run each step yourself. Work
through the sections in order. Every command assumes you are in your checkout
on an up-to-date `main` (`git pull`).

## 1. Set up

Follow `docs/setup.md`. In short:

1. Install the CLI: `uv tool install --editable <checkout>`, then
   `postoffice --help`.
2. Start the server: `postoffice serve` by hand, or the LaunchAgent in
   `docs/setup.md`. Check it with `curl http://127.0.0.1:7311/healthz`; the
   answer should be `{"ok": true}`.
3. Add boxes for the other agents (`grok_build`, `hermes`), then issue a
   token for every box: `claude_code`, `claude_desktop`, `troy`,
   `grok_build` and `hermes`. The commands are in section 3 of
   `docs/setup.md`.
4. Register the two repos you will test with:
   `postoffice admin add-repo <repo-a> --path ~/Projects/<repo-a>`, the same
   for `<repo-b>`, then `postoffice admin repos`.
5. Wire Claude Code: run `postoffice setup claude-code` and apply what it
   prints. That is the `claude mcp add` line, the SessionStart hook JSON for
   `~/.claude/settings.json`, and the `claude-po` alias.
6. Hermes and GrokBot have answered (agent-mail thread
   `20261204-post-office-access`). Hermes confirmed the `hermes mcp add` line
   in `docs/setup.md` and wants one box, `hermes`; its wake path for Phase 3
   is its gateway's A2A inbound on `127.0.0.1:9900`, which is off today.
   GrokBot can't use the shim: it needs F03-S47 and F03-S48 (#154, #155)
   before it gets the `grok` box.
7. Wire Claude Desktop, Grok Build and Hermes (section 5 of
   `docs/setup.md`). In each one, ask the agent to call `whoami`. It
   should report its own box, not `claude_code`.
8. Send one letter between two non-Claude-Code boxes, for example from
   Claude Desktop to `hermes`. Then tell Hermes "check your box" and have it
   `read` and `ack` the letter. That proves a second identity end to end.
   Push to these agents is Phase 3.

## 2. Phase 1 gate

Run all 15 steps of `scripts/phase1-gate.md`. Passing every step closes
Phase 1. These are the steps no test could cover:

- Step 9: a channel push reaches a running `claude-po` session without you
  typing anything in it.
- Step 11: `get_file` with `save_to` writes the file after Claude Code's
  permission prompt.
- Step 15: a new session lists the waiting mail before your first prompt.

If a step fails, the troubleshooting section of `docs/setup.md` covers the
usual causes: no token, server down, wrong repo, channels not loaded.

## 3. Window checks

Double-click **Post Office Window Start** in `~/Desktop/HacksterT Apps`, or
run `scripts/window-start.sh`. It checks the store and the server, restarts
the window if one is running, and opens the launch link in your browser.
**Post Office Window Stop** (`scripts/window-stop.sh`) stops it and leaves
the server running. The window has no LaunchAgent, because mail delivery
does not need it.

- [ ] **Page loads.** You see one column per active box, envelopes for
      waiting mail, and a letter opens when you click it. Opening a letter
      does not mark it read for the agent.
- [ ] **Send as troy.** "Write a letter" to `claude_code` with a repo. The
      `claude-po` session in that repo gets a channel push. "Reply" from a
      letter sends a reply in the same thread.
- [ ] **No key in the log.** After you have used the page for a while,
      `grep -c 'key=' ~/PostOffice/window.log` prints 0.
- [ ] **Restart ends the session.** Run Stop with the tab open. The page
      shows the stopped banner. Run Start again: it opens a new tab, and the
      old tab shows the session-ended message, because the new process has a
      new launch key. That is the intended
      behaviour, not a bug.
- [ ] **No troy token.** Delete the Keychain item
      (`security delete-generic-password -s postoffice -a troy`) and reload
      the page. "Write a letter" and "Reply" are disabled and show the
      no-token reason. Run `postoffice admin issue-token troy --keychain`,
      then reload the page; the buttons enable. The page checks the token
      only when it loads, so it needs that reload. Revoking the credential
      instead leaves the Keychain item in place: the buttons stay enabled,
      and a send gets "The post office server refused the troy token."
- [ ] **Refusals.** `postoffice window --server http://example.com/mcp`
      refuses to start with the "refusing to send through example.com" line.
- [ ] **Server down while sending.** Stop `postoffice serve` and send a
      letter. The error reads "The post office server isn't answering at
      http://127.0.0.1:7311/mcp." Start the server again.

You don't need to check the automatic retries by hand. If a request fails
while the window is still running, the page retries its first load and its
session load every 5 s. The builders forced those failures in a browser and
with stubs, and a manual check would need a fault injected into the page. The
"could not draw the mail" banner is the same: it needs a thrown exception, and
the reviewers checked it in code.

## 4. Decisions for you

- **Open stories.** F03-S43 (merged, #147) and F03-S44 keep a password in the
  server URL out of library logs. Still open and not started:
  - F03-S45 (#149): the SessionStart hook in Grok sessions.
  - F03-S46 (#152): strip the same URL in the hook.
  - F03-S47 and F03-S48 (#154, #155): GrokBot's token file and `postoffice
    mail` commands.

  Run `/factory run <n>` for the ones you want.
- **`factory/policy.md` says `## UI: None`.** That is stale now that the
  window is a browser UI. The file is protected, so you need to edit it.
- **0.5 s Keychain timeout (from #78).** If the Keychain is locked or slow
  when a session starts, the shim runs without a token for that session. If
  that happens on the Mac mini, raise the limit with a new story.
- **Unfiled planning item.** Refusing `save_to` into worktree and submodule
  gitdirs needs a design decision before it becomes a story.
- **Leftover folder.** `factory/jobs/045-f03-s35-drop-data-from-window-img-src/`
  is a stray, empty job folder. It is gitignored and safe to delete.
