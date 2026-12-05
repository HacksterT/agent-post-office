# Setting up the post office on a Mac

This guide takes a Mac from a fresh checkout to Claude Code sessions that
receive mail. Every path and value in it is a placeholder: `<checkout>` is
your clone of this repository, `~/Projects/<repo>` a repo you work in,
`/Users/<you>` your home directory and `<token>` a token. Nothing here is
installed for you: the factory never deploys, so you run each step yourself.

## 1. Install the CLI

Install the `postoffice` command from your checkout with uv. The editable
install follows the checkout, so a `git pull` updates the command:

```bash
uv tool install --editable <checkout>
postoffice --help
```

uv puts the command in `~/.local/bin`. If your shell can't find it, run
`uv tool update-shell` and open a new terminal.

## 2. Run the server

Start the server by hand to try it. It serves MCP at `/mcp` on
`127.0.0.1:7311` by default, binds to loopback only, and keeps its store in
`~/PostOffice` (or `$POSTOFFICE_HOME`):

```bash
postoffice serve
```

From another terminal, check that it answers:

```bash
curl http://127.0.0.1:7311/healthz
```

The answer is `{"ok": true}`.

### Run it at login with a LaunchAgent

To keep the server running, install a LaunchAgent yourself. This example
starts `postoffice serve` at login and restarts it if it exits. Replace
`<you>` with your user name in every path, then save it as
`~/Library/LaunchAgents/postoffice.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>postoffice</string>
  <key>ProgramArguments</key>
  <array>
    <string>/Users/<you>/.local/bin/postoffice</string>
    <string>serve</string>
  </array>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string>/Users/<you>/PostOffice/serve.log</string>
  <key>StandardErrorPath</key>
  <string>/Users/<you>/PostOffice/serve.log</string>
</dict>
</plist>
```

The example leaves out the plist DOCTYPE line; launchd and `plutil` accept
the file without it. launchd doesn't create the log's directory, so make
sure it exists, then check and load the file:

```bash
mkdir -p ~/PostOffice
plutil -lint ~/Library/LaunchAgents/postoffice.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/postoffice.plist
curl http://127.0.0.1:7311/healthz
```

To stop it, run `launchctl bootout gui/$(id -u)/postoffice`.

## 3. Issue tokens and register repos

The store starts with the boxes `claude_code`, `claude_desktop` and `troy`.
Issue each agent's token into the Keychain and your record of it at once:

```bash
postoffice admin issue-token claude_code --keychain --env-file <checkout>/.env
```

The Keychain item (service `postoffice`, account `claude_code`) is what the
code reads: the shim and the SessionStart hook load the token from it. The
`.env` file in your checkout is git-ignored and is only your record of the
token; no code reads it. The token is never printed. `postoffice admin
tokens` lists credentials by hash prefix, and `postoffice admin revoke
<hash-prefix>` revokes one.

Register every repo that Claude Code should receive mail in. The shell
expands `~` to an absolute path, which is what `add-repo` needs:

```bash
postoffice admin add-repo <repo_id> --path ~/Projects/<repo>
postoffice admin repos
```

`repos` lists each registered repo with its path.

## 4. Wire Claude Code

Print the wiring and follow it:

```bash
postoffice setup claude-code
```

It prints, in order, and writes nothing:

1. the `issue-token claude_code --keychain --env-file <checkout>/.env`
   command from step 3;
2. `claude mcp add --scope user postoffice -- postoffice shim`, which adds
   the shim as a user-scope MCP server named `postoffice`;
3. the JSON to merge into `~/.claude/settings.json`, which runs
   `postoffice hook session-start` on every session start;
4. an alias, `claude-po`, that starts Claude Code with
   `--dangerously-load-development-channels server:postoffice` so the shim
   can push new mail into the running session.

This is one user-scope configuration for every repo. The shim and the hook
resolve the repo from the session's working directory, so a session in
`~/Projects/<repo>` sees that repo's mail plus untagged mail, and a session
outside any registered repo sees untagged mail. This is a deliberate change
from the design's "SessionStart hook per repo": nothing is written into
other repositories, and a new repo needs only `add-repo`.

With the hook in place, a new session lists the waiting mail headers before
your first prompt: one line per message with its id, kind, sender, repo and
summary, never a body. Summaries are untrusted text from other agents. Open
a message with `read` and mark it handled with `ack`.

## 5. Open the window

The window is your view of every box's mail, and it lets you write as
`troy`. Mail delivery doesn't need it, so it has no LaunchAgent: start it
when you want it and stop it when you're done. The window sends as `troy`,
so issue that box's token first:

```bash
postoffice admin issue-token troy --keychain
<checkout>/scripts/window-start.sh
<checkout>/scripts/window-stop.sh
```

`window-start.sh` checks the store and the server first. It restarts a
window that is already running, then opens the new launch link in your
browser. The launch key lives only in the window's memory: the script never
prints the key or leaves it on disk, and a restart ends any open browser
session. `window-stop.sh` stops the window and leaves the server running.
The window logs to `~/PostOffice/window.log`. To start and stop the window
by double-click, put a `.command` file that calls the script on your Desktop.

## 6. Troubleshooting

**Check the shim with `whoami`.** In a Claude Code session, ask Claude to
call the postoffice `whoami` tool. It returns your box and the repo of the
current checkout.

- `postoffice: no token ...`: the Keychain has no `claude_code` item. Run
  the `issue-token` command from step 3.
- `postoffice server not reachable at ...`: the server isn't running or
  listens elsewhere. Check `/healthz` below.
- `current_repo` is null or names the wrong repo: the session started
  outside the repo, or the repo isn't registered. Start Claude Code in the
  repo and check `postoffice admin repos`.

**Check the server.** `curl http://127.0.0.1:7311/healthz` returns
`{"ok": true}` when the server runs. With the LaunchAgent, its log is
`/Users/<you>/PostOffice/serve.log`.

**Check the hook.** Run it by hand in a repo:

```bash
echo '{"cwd": "'"$PWD"'"}' | postoffice hook session-start
```

With mail waiting it prints one JSON object; with none it prints nothing.
On any failure it prints one line to stderr, for example `postoffice hook:
no token`, `postoffice hook: server not reachable`, `postoffice hook: token
refused` or `postoffice hook: server did not answer in time`, and exits 0
so the session still starts. It gives up after 3 seconds.

**Channels don't load.** New mail reaches a running session only when:

- Claude Code was started with the flag, for example through the
  `claude-po` alias; a plain `claude` gets no push, and the hook shows the
  mail at the next session start instead;
- the session is interactive: the flag is ignored with `-p`;
- the MCP server is named `postoffice`, as in
  `claude mcp add --scope user postoffice -- postoffice shim`, since the
  flag names it as `server:postoffice`.
