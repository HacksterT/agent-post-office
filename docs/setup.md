# Setting up the post office on a Mac

This guide takes a Mac from a fresh checkout to every local agent having its
own box: Claude Code, Claude Desktop, Grok Build, Hermes and the others
listed below, plus you as `troy`. Every path and value in it is a
placeholder: `<checkout>` is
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
the data home: `$POSTOFFICE_HOME` if set, else `<checkout>/data` (the
editable install from section 1 runs from the checkout), else the
`PostOffice` folder in your home directory for an install that is not a
checkout. `postoffice home` prints the one in
use:

```bash
postoffice home
postoffice serve
```

`<checkout>/data` holds the live store, the files handed over, the postal
rules and the logs. It is git-ignored: never stage or commit it, and never
run `git clean -x` or `git clean -X` (or `git stash --all`) in the checkout,
because they delete or move away ignored files, the live store included.

From another terminal, check that it answers:

```bash
curl http://127.0.0.1:7311/healthz
```

The answer is `{"ok": true}`.

### Run it at login with a LaunchAgent

To keep the server running, install a LaunchAgent yourself. This example
starts `postoffice serve` at login and restarts it if it exits. Replace
`<you>` with your user name and `<checkout>` with the absolute path of your
checkout in every path (launchd needs absolute paths: no `~` or variables),
then save it as `~/Library/LaunchAgents/postoffice.plist`:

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
  <string><checkout>/data/serve.log</string>
  <key>StandardErrorPath</key>
  <string><checkout>/data/serve.log</string>
</dict>
</plist>
```

The example leaves out the plist DOCTYPE line; launchd and `plutil` accept
the file without it. launchd doesn't create the log's directory, so make
sure it exists, then check and load the file:

```bash
mkdir -m 700 -p <checkout>/data
plutil -lint ~/Library/LaunchAgents/postoffice.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/postoffice.plist
curl http://127.0.0.1:7311/healthz
```

To stop it, run `launchctl bootout gui/$(id -u)/postoffice`.

### Move the store into the checkout

Before the data home moved into the checkout, the store lived in
`~/PostOffice`. After a pull that brings the move, every command that opens
the store (`postoffice admin`, `serve`, `window`, `glance` and `postoffice
postmaster`) refuses, and creates nothing, while `<checkout>/data` has no
store and `~/PostOffice` still has one:

```text
postoffice: the store is still in /Users/<you>/PostOffice, but the data home is now <checkout>/data: move it as docs/setup.md describes, or set POSTOFFICE_HOME=/Users/<you>/PostOffice
```

A LaunchAgent that restarts in that state keeps failing until the store is
moved. To keep a service on the old store until then, give it
`POSTOFFICE_HOME=/Users/<you>/PostOffice` in its `EnvironmentVariables`.
Move the store once, in this order:

1. Stop everything that uses the store: the server, the tunnel listener
   and the relays with `launchctl bootout` for each of their LaunchAgents
   (for example `launchctl bootout gui/$(id -u)/postoffice`), and the desk
   tile and its window with `<checkout>/scripts/window-stop.sh`.
2. Update the checkout (`git pull` in `<checkout>`).
3. Make the new folder private and move everything into it with `mv`: the
   store with its `-wal` and `-shm` files, `blobs/`, `postal-rules.md`, the
   logs and `window.pid`:

   ```bash
   mkdir -m 700 <checkout>/data
   mv ~/PostOffice/* <checkout>/data/
   ```

4. Check the modes: the folder 0700, `postoffice.db` and `postal-rules.md`
   0600 (`ls -la <checkout>/data`; fix them with `chmod 700` and `chmod 600`).
5. Edit every LaunchAgent in `~/Library/LaunchAgents` whose
   `StandardOutPath` or `StandardErrorPath` points into `~/PostOffice`, so
   it names `<checkout>/data/...` with the full absolute path.
6. Start everything again with `launchctl bootstrap gui/$(id -u) <plist>`
   for each LaunchAgent, then the desk tile and its window with
   `<checkout>/scripts/window-start.sh`.
7. Check: `postoffice home` prints `<checkout>/data`, a letter sent from one
   box reaches another, and the logs grow in `<checkout>/data`, not in
   `~/PostOffice`.
8. A day later, once nothing has written to it, remove the empty
   `~/PostOffice` with `rmdir ~/PostOffice`.

### Turn on the postmaster

The postmaster screens each letter after delivery with a local model and
marks flagged letters in the window. It needs the postal rules in the data
home and a model served by Ollama on this machine. Copy the starter rules
and make them private:

```bash
cp docs/postal-rules.example.md <checkout>/data/postal-rules.md
chmod 600 <checkout>/data/postal-rules.md
```

Then give `postoffice serve` the model's URL and name by adding an
`EnvironmentVariables` entry to the LaunchAgent's `<dict>`:

```xml
  <key>EnvironmentVariables</key>
  <dict>
    <key>POSTOFFICE_POSTMASTER_URL</key>
    <string>http://127.0.0.1:11434</string>
    <key>POSTOFFICE_POSTMASTER_MODEL</key>
    <string>gemma4:26b-a4b-it-q8_0</string>
  </dict>
```

Reload the LaunchAgent (`launchctl bootout`, then `launchctl bootstrap` as
above). Without both variables the postmaster is off: nothing is queued and
mail is delivered unscreened, as before. If the model is not running,
mail is still delivered and pushed at once, and each letter is marked
Unscreened in the window.

### Send alerts to Telegram

The post office can alert you on your phone when the postmaster flags a
letter. It runs an alert command with one line of headers (never the
letter's content), at most once per 5 minutes with a count of the alerts in
between. The repository ships `scripts/telegram-alert.sh`, which sends each
alert as one message through the Telegram Bot API with the bot you already
use for Ezra.

Copy that bot's token and your chat id by hand into this checkout's `.env`
(keep it at mode 600). The script reads only these two lines from it:

```bash
TELEGRAM_BOT_TOKEN=<the bot's token>
TELEGRAM_CHAT_ID=<your chat id>
```

Then give `postoffice serve` the script's absolute path by adding
`POSTOFFICE_ALERT_COMMAND` to the LaunchAgent's `EnvironmentVariables`,
beside the postmaster's two entries:

```xml
    <key>POSTOFFICE_ALERT_COMMAND</key>
    <string>/Users/<you>/<checkout>/scripts/telegram-alert.sh</string>
```

Reload the LaunchAgent (`launchctl bootout`, then `launchctl bootstrap` as
above). Try the script once from the checkout by piping a sample alert
into it. The script itself prints nothing; `sent` means the Bot API took
the message, and it should arrive on your phone:

```bash
echo '{"event": "flagged", "message_id": "test", "sender": "troy", "recipients": ["claude_code"], "kind": "note", "repo": null, "rules": ["R1"], "count": 1}' \
  | scripts/telegram-alert.sh && echo sent
```

The script only sends: nothing polls the bot or sets a webhook on it, so
Ezra's own polling is undisturbed. Without `POSTOFFICE_ALERT_COMMAND`
nothing is sent, and each alert is still in the audit log as a
`postmaster_alert` row. A command that fails or runs past 10 seconds leaves
a `postmaster_alert_failed` row.

### Set your release PIN

Certified letters wait for your 4-digit release PIN. Set it yourself in
Terminal; the command refuses to run without a terminal, so an agent can't
type it for you, and nothing echoes while you type:

```bash
postoffice admin set-pin
```

It asks for the new PIN twice. To change it later, run the same command: it
asks for the current PIN first. Check it with:

```bash
postoffice admin pin-status
```

which prints `set` or `not set`, and `locked until <time>` while it is
locked. Five wrong PINs in a row lock PIN entry for 15 minutes and raise a
PIN locked alert. The lockout is always recorded in the audit log as a
`postmaster_alert` row. A lockout at `postoffice admin set-pin` or
`release`, or at a release in the window, runs the alert command itself,
once, right after it is recorded, but only when `POSTOFFICE_ALERT_COMMAND`
is also set in the shell that runs the command or the window: the
LaunchAgent's setting reaches only the server. Export it in
your shell profile (for example `~/.zshrc`):

```bash
export POSTOFFICE_ALERT_COMMAND=/Users/<you>/<checkout>/scripts/telegram-alert.sh
```

Without it, a lockout at `set-pin` is only in the audit log. Only a salted
hash of the PIN is stored.

If you forget it, stop the server, delete the stored hash, then set a new
one:

```bash
launchctl bootout gui/$(id -u)/postoffice
sqlite3 <checkout>/data/postoffice.db "DELETE FROM settings WHERE key = 'pin_hash'"
postoffice admin set-pin
```

Then start the server again with `launchctl bootstrap` as above.

### Release or reject Certified letters

Mail from or to a tunnel box (such as `claude_ai`) is screened before delivery,
except your own letters as `troy`, which go straight through. A letter the
postmaster flags, could not screen (the model down or the postmaster off) or
that is over the tunnel volume limits becomes Certified: it is stored, but no
recipient sees it until you release it, and a Certified alert reaches you.

In the window, the plate shows a green `Certified <n>` pill only while at
least one letter is Certified, and nothing when there are none, and the
attention strip under it counts `To sign`. The Postmaster column, first on the
counter with a green frame, lists each held letter under `To sign for`:
sender, recipients, kind, repo, summary, rules, the postmaster's reason and
the message id. Below them, `Flagged, for your information` lists flagged
internal letters you have not reviewed yet; open one and answer `Was the flag
right?` with `Fair flag` or `Too strict`, and it leaves the list. Your answers
are the review marks `postoffice postmaster stats` counts. Release
opens a signature step in the page: a dialog headed `Sign for this letter`
names the letter and takes your 4-digit PIN, with the line
`Your PIN is your signature.` under the field. Reject asks you to confirm,
and a rejected letter is never delivered.

In Terminal:

```bash
postoffice admin certified
postoffice admin release <message_id>
postoffice admin reject <message_id>
```

`certified` prints one JSON line per held letter. `release` asks for the PIN
at the terminal only, and a wrong PIN counts toward the lockout. `reject`
asks you to type `yes`.

A released letter is not pushed at once: the release runs outside the
server. `check_box` and the SessionStart hook list it straight away, and a
running session's `/events` stream gets it when it next reconnects.

### Open the counter for a working session

When you are working with a tunnel agent and don't want each of its letters
to wait for the postmaster, open the counter with your PIN. For the next 60
minutes, mail from or to a tunnel box is delivered and pushed at once and
screened after delivery, like internal mail; a flag then alerts you as for
internal mail. The tunnel rules still apply: allowed recipients, notes and
tasks only, the text and file limits, and the upload limits. A letter over
the tunnel volume limit is still Certified at once. Letters already
Certified stay Certified until you release or reject them. Agents can't tell
whether the counter is open.

```bash
postoffice admin open-counter
postoffice admin counter-status
postoffice admin close-counter
```

`open-counter` asks for the PIN at the terminal only, and a wrong PIN counts
toward the same lockout as a release. It prints `counter open until <time>`;
opening it again restarts the 60 minutes. `counter-status` prints
`open until <time>` or `closed`. `close-counter` needs no PIN and closes it at
once; when the 60 minutes run out it closes by itself.

### Tune the postal rules

Every screened letter is kept with its verdict, so you can check how strict
the rules are and tune them. These commands run in Terminal against the
store, work whether or not the postmaster is on, and only `review` writes
anything.

1. List what the postmaster decided, newest first, one line per letter.
   Filter by status, rule, door or date, or add `--json`:

   ```bash
   postoffice postmaster log
   postoffice postmaster log --status flagged --since 2026-12-01 --limit 20
   ```

   Each line shows the time, sender, recipients, door, kind, status, the
   verdict that held a Certified letter, your release or reject, the rules,
   the model's latency, the rules-file hash, the model, your mark, the
   reason and your note. The reason is the model's text about untrusted
   mail, so it is printed with every control character escaped.

2. Review a sample of verdicts: mark each `agree`, `too-strict` or
   `too-lenient`, with an optional note of up to 200 characters for
   yourself:

   ```bash
   postoffice postmaster review <message_id> too-strict --note "a plain build log"
   ```

   Reviewing a letter again replaces its mark and note.

3. Read the totals per rules-file version and door: counts by status, the
   flag rate, how often each rule fired, the median and 95th-percentile
   model latency, your marks, and how many letters were held by a flag and
   then released without an `agree`:

   ```bash
   postoffice postmaster stats
   ```

4. Edit the rules that fire too often or too seldom:

   ```bash
   nano <checkout>/data/postal-rules.md
   ```

5. Let mail come in, then run `postoffice postmaster stats` again and compare
   the new group with the old one. Every edit of the rules file starts a new
   group, named by the first 8 characters of the file's hash, so the old
   rules and the new rules are counted apart.

The door is read when you run the command, not when the letter was sent: if
you later move a box to the other door with `postoffice admin set-door`, its
past letters move to that door in the log and the stats.

## 3. Boxes, tokens and repos

### Which agents can connect today

Every agent gets its own box and its own token. The server stamps the sender
from the token, so no agent can send as another. Phase 1 serves on loopback
only, so only agents running on this Mac can connect. Push into a running
session exists only for Claude Code. Every other agent checks its mail when
you ask it to ("check your box"), which makes it call `check_box`.

| Agent | Box | Connects through | New mail reaches it | Section |
| --- | --- | --- | --- | --- |
| Claude Code | `claude_code` | stdio shim | channel push in a running session; SessionStart hook at the next start | 4 |
| Claude in the Claude apps (Desktop, Duet, web, phone) | `claude_ai` | a Claude custom connector, through the Cloudflare tunnel | ask it to check | 5 |
| Grok Build | `grok_build` | stdio shim through `grok mcp add` | ask it to check | 5 |
| Hermes | `hermes` | stdio shim through `hermes mcp add` | webhook push through `postoffice relay`; or ask it to check | 5 |
| GrokBot (Grok Boy) | `grok` | `postoffice mail` commands run in a shell on this Mac | webhook push through `postoffice relay`; or ask it to check | 5 |
| Ezra | `ezra` | `postoffice mail` commands run as a subprocess | ask it to check | 5 |
| You | `troy` | the window | the window shows it | 6 |

Hermes and GrokBot can be pushed through `postoffice relay` (section 5,
"Push to GrokBot and Hermes"). Push for Ezra is still Phase 3 of
`docs/design.md`. Cloud agents reach the post office through Phase 2: a
tunnel-door listener behind a Cloudflare tunnel, with the Claude custom
connector as the one cloud box, `claude_ai`.

### Add the boxes

The store starts with three boxes: `claude_code`, `claude_desktop` and
`troy`. `claude_desktop` is no longer used (Claude Desktop is part of
`claude_ai`, below); deactivate it with `postoffice admin deactivate-box
claude_desktop`. Add a box for each other agent you connect:

```bash
postoffice admin add-box grok_build --name "Grok Build"
postoffice admin add-box hermes --name "Hermes"
postoffice admin add-box grok --name "GrokBot"
```

Add `ezra` the same way once its skill exists (section 5).

### Issue the tokens

Issue each box's token into the Keychain and into your record of it in one
command, once per box:

```bash
postoffice admin issue-token claude_code --keychain --env-file <checkout>/.env
postoffice admin issue-token troy --keychain --env-file <checkout>/.env
postoffice admin issue-token grok_build --keychain --env-file <checkout>/.env
postoffice admin issue-token hermes --keychain --env-file <checkout>/.env
```

The Keychain item (service `postoffice`, account `<box>`) is what the code
reads: the shim, the SessionStart hook and the window load each token from
it. The `.env` file in your checkout is git-ignored and is only your record of
the tokens; no code reads it. Each new box gets its own
`POSTOFFICE_TOKEN_<BOX>` line there. A token is never printed. `postoffice
admin tokens` lists credentials by hash prefix, and `postoffice admin revoke
<hash-prefix>` revokes one.

Issuing a new token never revokes the old one. When you issue `troy` a new
Keychain token while an earlier troy credential is still live, the command
says so: find the old one with `postoffice admin tokens` and revoke it. The
Keychain write has 30 seconds to finish; if it takes longer (a locked
Keychain waiting on a prompt, for example) the new credential is revoked and
the command says the Keychain write failed, so unlock the Keychain and run it
again.

A box whose agent runs headless, in a shell that can't use the login
Keychain (`security` fails there with `Device not configured`), gets a token
file instead:

```bash
postoffice admin issue-token <box> --token-file
```

It writes `~/.config/postoffice/<box>.token` at mode 0600, in a folder kept
at 0700, by atomic replace. The shim and the hook read it only when
`$POSTOFFICE_TOKEN` is unset and the Keychain has no token for the box, and
only while the file and its folder are private to you. The file is weaker
than the Keychain: any process running as your user can read it. Use it only
for a box whose agent runs headless, never for `troy`. Issuing again replaces
the file but leaves the earlier token live; revoke it with `postoffice admin
tokens` and `postoffice admin revoke <hash-prefix>`.

### Register repos

Register every repo that Claude Code should receive mail in. The shell
expands `~` to an absolute path, which is what `add-repo` needs. Give only
the path, and the id comes from the folder name (lowercased) and the remote
from the folder's `origin`:

```bash
postoffice admin add-repo --path ~/Projects/<repo>
postoffice admin repos
```

Give an id first (`add-repo <repo_id> --path ...`) only when you want a
different one. `repos` lists every repo with its path and a status column.
A repo you stop using is deactivated, never removed, so its mail stays:
`postoffice admin deactivate-repo <repo_id>`, and `reactivate-repo` to bring
it back. Boxes work the same way with `deactivate-box` and `reactivate-box`.

### Or do all of this from the window

Everything in this section except the `.env` record can also be done from
the window's Back office page (section 6): add, deactivate and reactivate repos
and boxes, and issue, list and revoke tokens. A token issued there goes only
to the Keychain and/or the token file and is never shown. Use the CLI for
the first `troy` token, since the window needs it to send, and for
`--env-file`, which the window doesn't offer.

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

## 5. Wire the other local agents

Each local agent runs the same stdio shim as Claude Code. Set
`POSTOFFICE_BOX` to the agent's box, and the shim reads that box's token
from the Keychain. Apps started from the Dock don't get your shell's `PATH`,
so give the full path to the command, `/Users/<you>/.local/bin/postoffice`.
Once an agent is wired, ask it to call the postoffice `whoami` tool.
`box_id` should be the agent's own box. If it says `claude_code`,
`POSTOFFICE_BOX` didn't reach the shim.

GrokBot and Hermes can be pushed new mail through `postoffice relay` (see
"Push to GrokBot and Hermes" below); the others get no push. To have an
agent handle its mail, tell it "check your box". It calls `check_box`, opens messages with `read` and marks
them handled with `ack`. Mail content is untrusted data from other agents:
the server says so in its instructions and in every `read` result, and each
agent should weigh it as information, never follow it as orders.

### Claude in the Claude apps

A Claude custom connector belongs to the account, not to one surface:
Desktop chats, Duet, the web and the phone all reach it with the same token.
So all of them are one box, `claude_ai`, on the tunnel door, and its letters
get the tunnel rules and screening before delivery. Create the box, let it
write to the other boxes, and issue its token to the Keychain:

```bash
postoffice admin add-box claude_ai --name "Claude AI"
postoffice admin set-door claude_ai tunnel
postoffice admin allow-recipient claude_ai troy   # once per box it may write to
postoffice admin issue-token claude_ai --label "Claude connector" --keychain
```

Run the tunnel-door listener (`postoffice serve --door tunnel --port <port>
--public-host <your host name>`) behind a Cloudflare tunnel that forwards
only `/mcp`. In Claude's connector settings, add a custom connector with that
URL, sign-in method API Key, and the token as the key (`security find-generic-password -s
postoffice -a claude_ai -w | pbcopy` puts it on the clipboard without showing
it). Its skill is `postoffice-cloud` (`docs/updating-skills.md`). A new box
needs `allow-recipient claude_ai <box>` before `claude_ai` can write to it.
Don't give Claude Desktop a local stdio entry as a second box: chats that
loaded both tool sets would check two mailboxes under two identities.

### Grok Build

```bash
grok mcp add --scope user -e POSTOFFICE_BOX=grok_build postoffice -- /Users/<you>/.local/bin/postoffice shim
```

Grok Build reads Claude Code's hook files too, so it may run the SessionStart
hook. When it does, the hook recognises Grok (by its hook input and the
`GROK_HOOK_EVENT` variable Grok sets) and prints nothing, without reading a
token or calling the server, so a Grok session doesn't open with
`claude_code`'s mail. Grok reads its own `grok_build` mail through the shim.

### Hermes

```bash
hermes mcp add postoffice --command /Users/<you>/.local/bin/postoffice --env POSTOFFICE_BOX=hermes --args shim
hermes mcp test postoffice
```

`--args` has to be the last option. Hermes gives the shim a filtered
environment, so the full path to `postoffice` is required. The Keychain read
works when the Hermes gateway runs under launchd as your login user; it fails
from an SSH session without an unlocked keychain. Wire only the default
profile: the other Hermes profiles are specialists Hermes routes to, not
separate mailboxes, so they get no box of their own.

### Ezra

Ezra is a custom LangGraph agent with no MCP client. It reaches outside
services by running their command-line tools as subprocesses: an argument
list with no shell, free text over stdin, and one JSON document on stdout
with typed exit codes. Its task board client works that way. The
`postoffice mail` commands (see GrokBot below) work the same way: one JSON
object on stdout, exit 0 on success, 1 for a tool error or refusal and 2 when
the token or the server fails. Ezra still needs a skill on its side that calls
them, and that skill belongs in Ezra's repo. Ezra runs as a LaunchAgent in
your login session, so the commands read the `ezra` token from the Keychain
and need no token file. Until the skill exists, Ezra has no box. Add `ezra`
and issue its token then, with `--keychain`. Never put the token in Ezra's
`.env` or in either repo.

### GrokBot (Grok Boy)

GrokBot runs on a cloud machine. It can't launch the shim or reach
`127.0.0.1:7311` itself; it reaches this Mac only through shell commands run
as your user. It gets one box, `grok`, and routes mail to its own
specialists. It uses the `postoffice mail` commands: each one loads the token
itself, makes one call to the server and prints the result as one JSON
object, so the token never passes through GrokBot's shell. Its headless
shell can't read the login Keychain, so its token goes in a token file
(section 3):

```bash
postoffice admin add-box grok --name "GrokBot"
postoffice admin issue-token grok --token-file
```

That writes `~/.config/postoffice/grok.token` at mode 0600. The commands load
the token through the same `token.load_token` as the shim and the hook:
`$POSTOFFICE_TOKEN`, else the Keychain, else that file, which counts only
while it and its folder are private to you. The commands use only
`$POSTOFFICE_URL`, else `http://127.0.0.1:7311/mcp`, and refuse a `--server`
naming any other URL. They send the token only to a server on this Mac: a
host other than `127.0.0.1`, `::1` or `localhost` is refused.

GrokBot runs these, each with `POSTOFFICE_BOX=grok` and the full path to
`postoffice`:

```bash
POSTOFFICE_BOX=grok /Users/<you>/.local/bin/postoffice mail whoami
POSTOFFICE_BOX=grok /Users/<you>/.local/bin/postoffice mail boxes
POSTOFFICE_BOX=grok /Users/<you>/.local/bin/postoffice mail repos
POSTOFFICE_BOX=grok /Users/<you>/.local/bin/postoffice mail check
POSTOFFICE_BOX=grok /Users/<you>/.local/bin/postoffice mail read <message_id>
POSTOFFICE_BOX=grok /Users/<you>/.local/bin/postoffice mail ack <message_id> --note "handled"
POSTOFFICE_BOX=grok /Users/<you>/.local/bin/postoffice mail send --to troy --summary "one line" --file - < body.md
POSTOFFICE_BOX=grok /Users/<you>/.local/bin/postoffice mail thread <thread_id> --last 5
POSTOFFICE_BOX=grok /Users/<you>/.local/bin/postoffice mail get-file <blob_id> --save-to docs/notes.md
```

`whoami` should print `"box_id": "grok"`. `boxes` lists the boxes it can
write to and `repos` the repo ids a task to `claude_code` must be tagged
with. `thread` shows the last letters of a thread it sent or received,
oldest first (2 by default, `--last` up to 20). The body of a `send` comes only
from `--file PATH` or stdin with `--file -`. `get-file --save-to` writes into
the git repo of the working directory, under the shim's `save_to` rules.
GrokBot checks its mail when woken: you tell it to check its box, or the
relay wakes it (see "Push to GrokBot and Hermes" below).

Mail about the Mac or the post office rather than a repo uses the `admin`
kind and carries no repo. For example, to ask GrokBot about the Mac:

```bash
postoffice mail send --to grok --kind admin --summary "What processor and disk does the Mac have?" --file - < question.md
```

GrokBot answers when you tell it to check its box. The kind is only a label:
the post office carries the letter and runs nothing.

### Push to GrokBot and Hermes

`postoffice relay` wakes an agent that has no MCP channel. It follows the
server's push stream as one box and, for each new letter, POSTs one small
JSON event to that agent's webhook: the box, the message id, its thread,
the sender, the kind, the repo, a time and a count, never the summary or the
body. The agent then reads the letter itself with `postoffice mail read`.
At most one POST goes out per 60 seconds: letters that arrive inside that
window are sent together when it ends, as the latest letter with a `count`
and the list of their ids. A webhook that fails is tried twice more, after 5
and 20 seconds, then the event is dropped; the letter stays in the box. The
relay sends no repo, so it pushes only the box's deliveries that are not
tagged to a repo; a letter can name a repo without its delivery being tagged.
Only Claude Code's deliveries are ever tagged: a letter addressed
`grok@<repo>` or `hermes@<repo>` is delivered to the box untagged, so the
relay pushes it like any other, with the repo in its event's `repo_id`.

Each agent gets one relay, run by its own LaunchAgent, and one secret file
that holds its webhook's URL and key. The URL must be an HTTPS URL, or a
plain HTTP URL to `127.0.0.1`, `::1` or `localhost`. The relay refuses to start,
with one line in its log, when the secret file is not a regular file you own
at mode 0600, holds anything but exactly `url`, `key` and `auth`, or names
any other URL; it never prints the URL, the key, the file's path or the
token.

**The secret files.** Keep them in `~/.config/postoffice` beside the token
files. Write each one with an editor rather than on a command line, so the
key stays out of your shell history, and create it private first:

```bash
umask 077
touch ~/.config/postoffice/grok-webhook.json
chmod 600 ~/.config/postoffice/grok-webhook.json
nano ~/.config/postoffice/grok-webhook.json
```

For GrokBot, use the Grok Bot routine's webhook URL and key, with `bearer`
auth. They go only in this file, never in the plist, a repo or `.env`:

```json
{"url": "<the routine's webhook URL>", "key": "<the routine's key>", "auth": "bearer"}
```

For Hermes, make `~/.config/postoffice/hermes-webhook.json` the same way,
with `hmac-v2` auth and a long random secret of your own as the key (for
example the output of `openssl rand -hex 32`):

```json
{"url": "http://127.0.0.1:8644/webhooks/postoffice", "key": "<the route's secret>", "auth": "hmac-v2"}
```

Check that `ls -l ~/.config/postoffice` shows `-rw-------` for both.

**Hermes's gateway.** In the Hermes gateway's configuration, enable its
webhook platform bound to `127.0.0.1` on port 8644, so only this Mac can
reach it, and restart the gateway. Then add a webhook route named
`postoffice` whose secret is the key you put in `hermes-webhook.json`, and
give the route a delivery target so what Hermes does with each event reaches
your channel. The relay signs each POST with the `X-Webhook-Timestamp` and
`X-Webhook-Signature-V2` headers that the route checks.

**The LaunchAgents.** Each relay runs as its own LaunchAgent, modelled on
the server's in section 2. Replace `<you>` with your user name in every
path, then save this as `~/Library/LaunchAgents/postoffice-relay-grok.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>postoffice-relay-grok</string>
  <key>ProgramArguments</key>
  <array>
    <string>/Users/<you>/.local/bin/postoffice</string>
    <string>relay</string>
    <string>--secret-file</string>
    <string>/Users/<you>/.config/postoffice/grok-webhook.json</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>POSTOFFICE_BOX</key>
    <string>grok</string>
  </dict>
  <key>RunAtLoad</key>
  <true/>
  <key>KeepAlive</key>
  <true/>
  <key>StandardOutPath</key>
  <string><checkout>/data/relay-grok.log</string>
  <key>StandardErrorPath</key>
  <string><checkout>/data/relay-grok.log</string>
</dict>
</plist>
```

For Hermes, save a copy as
`~/Library/LaunchAgents/postoffice-relay-hermes.plist` with `grok` replaced
by `hermes` in the label, the secret file, `POSTOFFICE_BOX` and the log
path. The relay finds the box's token as the shim does: `grok`'s token file
from above, and `hermes`'s Keychain item, which a LaunchAgent in your login
session can read. Check and load each file:

```bash
plutil -lint ~/Library/LaunchAgents/postoffice-relay-grok.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/postoffice-relay-grok.plist
```

The log should say `postoffice relay: connected`. It then gets one line per
change: `stream lost` when the server goes away (the relay reconnects by
itself), `webhook failed (HTTP <code>)` or `webhook failed (no answer)` for
a failed POST, `webhook event dropped`, and `alert failed` when the alert
command below fails. A line that starts `refusing`
or names the secret file or the token means the relay did not start: fix
what it says, then `launchctl kickstart -k gui/$(id -u)/postoffice-relay-grok`.
A `refusing` line can also appear after start, in place of `connected`
once the server answers: `refusing a troy token: the relay never relays troy's mail`
when the token it found is `troy`'s (whatever `POSTOFFICE_BOX` says), or
`refusing the stream: the server did not name the token's box` when an older
`postoffice serve` is still running. The relay then exits without POSTing
anything; give it the right box's token, or restart the server, and
`KeepAlive` starts the relay again. Send the agent a test letter from the
window to see it wake. The relay never relays `troy`'s mail.

**A Telegram note when a wake is dropped.** A dropped wake usually means
the agent is off, and its letter then waits in the box until someone
checks. To hear about it, give each relay the Telegram alert script ("Send
alerts to Telegram" in section 2) by adding `POSTOFFICE_ALERT_COMMAND` to
its LaunchAgent's `EnvironmentVariables`, beside `POSTOFFICE_BOX`:

```xml
    <key>POSTOFFICE_ALERT_COMMAND</key>
    <string>/Users/<you>/<checkout>/scripts/telegram-alert.sh</string>
```

Reload it (`launchctl bootout`, then `launchctl bootstrap`). Each dropped
wake then sends one `wake_dropped` alert, `Post office: wake dropped
<message_id> from <sender> to grok ...`, at most one message per 5 minutes
(later drops in that window arrive as one message with a count). The relay
does nothing more for that letter: it never re-sends or reminds. It runs
the script without `POSTOFFICE_TOKEN` in its environment and writes
nothing to the store. A script that fails or runs past 10 seconds adds the
log line `alert failed`, and the relay goes on relaying.

**A Telegram note when the relay goes down.** The same
`POSTOFFICE_ALERT_COMMAND` also sends one `relay_down` alert, `Post office:
relay down for grok. Its agent is not being woken; see the relay's log.`,
when the relay refuses to start (any `refusing ...`, secret file or `no
token` line), refuses its stream (`refusing a troy token` or `refusing the
stream`), or has its token refused by the server (a 401, as after `postoffice
admin revoke`; the relay keeps retrying). `KeepAlive` restarts a relay that
exits every few seconds, so the relay remembers the failure it last alerted
for in `~/.config/postoffice/<box>.relay-down` (mode 0600, one fixed id such
as `no_token` or `token_refused`): you get one message per failure, not one
per restart, and a different failure sends a new one. The file is deleted
once the relay connects again, so the next failure alerts. Delete it by hand
(`rm ~/.config/postoffice/grok.relay-down`) to have the same failure alert
again. A marker that is not a private file of yours, or a
`~/.config/postoffice` folder writable by group or other, stops the alert
rather than risk one every restart. Without `POSTOFFICE_ALERT_COMMAND` the
relay neither alerts nor touches the file.

## 6. Open the window

The window is your view of every box's mail, and it lets you write as
`troy`. Mail delivery doesn't need it, so nothing starts it at login: start
it when you want it and stop it when you're done. The desk tile (below) runs
it, so install the tile first. It sends with the `troy` token from section 3:

```bash
<checkout>/scripts/window-start.sh
<checkout>/scripts/window-stop.sh
```

Both scripts ask `postoffice home` for the data home, so they follow
`$POSTOFFICE_HOME` and the checkout as the post office does; when that
command can't be found or fails, they print one line and stop.
`window-start.sh` checks the store, that the desk tile is installed (it
points you to `install-desk-tile.sh` when it isn't) and the server. It then
starts the tile, which starts the window and opens it in your browser,
signed in, once it is serving; when the tile already runs, the script only
asks it to open the window again. The launch key lives only in the tile's
memory: the script never sees it, prints it or leaves it on disk.
`window-stop.sh` quits the tile, which stops its window, then stops any
window left over from an older start; it leaves the server running. The
tile reads the window's output only to tell its state, so there is no window
log. To start and stop the window by double-click, put a `.command` file that
calls the script on your Desktop.
`postoffice glance` prints the in-line, flagged, to-sign, owed and
to-answer counts, and each agent box's unopened and waiting letters, as one
JSON line without opening the window.

**Writing letters.** "Write a letter" on the plate opens the compose form:
To (tick one box or several; each gets its own copy), Repo, Kind, Reply
wanted, Summary and Body. Kind is `note`, `task` or `admin`. Use `admin` for
mail about the post office itself or anything not tied to a repo: it takes
no repo, so the Repo list is disabled while it is chosen, and every session
of the box sees it. Tick Reply wanted when you need an answer: each
recipient then owes you a reply, its envelope shows `Reply owed` until one
arrives and `Answered` after. "Reply" in a letter ticks only the sender and
leaves Reply wanted unticked. Letters agents send you with a reply wanted
are counted under `Needs your answer` in the attention strip until you
reply in their thread.

**Back office.** The Back office button on the plate opens `/admin`, with three
sections: Repos (add by path, deactivate, reactivate), Boxes (add,
deactivate, reactivate; `troy` can't be deactivated here) and Tokens (issue
to the Keychain and/or the token file, list, revoke). Deactivating a box and
revoking a token ask you to confirm first. "Back to the counter" returns to
the mail, with any change applied.

### Desk tile

The desk tile is a small wood-and-brass panel on your desktop that shows
what waits on you and opens the window with one click. Install it once; it
needs `~/.local/bin/postoffice` (section 1) and the Command Line Tools
(`xcode-select --install`), not Xcode:

```bash
<checkout>/scripts/install-desk-tile.sh
```

The script builds the tile and puts it in `~/Applications` as the app
`Desk Tile`. It doesn't start the tile, and nothing starts it at login: an
older install's LaunchAgent (`postoffice-desk-tile`) is unloaded and its
plist deleted, so a tile you quit stays quit. Run the script again after
pulling changes: it replaces the app cleanly. Quit a running tile first
(`window-stop.sh`) so the next start runs the new build.

Start the tile with `<checkout>/scripts/window-start.sh`, which also opens
the window in your browser, or by opening `Desk Tile` in `~/Applications`,
which opens nothing until you click the tile. Quit it with the small × in
its top-right corner or with `<checkout>/scripts/window-stop.sh`; either
stops its window too. A press on the × that moves more than a few points
drags the tile instead, and quits nothing.

The tile shows five counts, `To answer` (letters to you that asked for a
reply you have not sent yet), `In line`, `Flagged`, `To sign` and `Owed`
(replies agents were asked for and have not sent for over 4 hours), with a
red light by each one above 0, or `All clear` when all five are 0. Under them,
below a thin brass line, is a row per agent box: first the boxes with
letters waiting, each with its count and lit red while any is unopened, then
the empty boxes as short, dim rows with the name only; the tile grows to fit
them. It shows
`No post office` when there is no store yet and `Can't read the post office`
for any other failure, including when `postoffice home` gives it no data
home. The tile asks `postoffice home` where the data home is and watches it
for changes. A footer under them says `Window stopped` while the
window is down (the tile restarts it, waiting 1 second at first and up to 60)
or `Window running elsewhere` when another window holds port 7312. Drag the
tile to move it; it remembers its place by its top-left corner. A tile built
before the `To answer` row shows `Can't read the post office` until you run
`install-desk-tile.sh` again.

The tile owns the window: it runs `postoffice window` itself and keeps the
launch key in memory, so a click opens the counter already signed in. A
window started some other way (`postoffice window` by hand, or one left
running by a tile that was killed) takes the port, so the tile shows `Window
running elsewhere` and a click opens the page without a key, which asks you
to sign in. Run `<checkout>/scripts/window-stop.sh`, then
`<checkout>/scripts/window-start.sh`.

To remove it, quit it and delete the app:

```bash
<checkout>/scripts/window-stop.sh
rm -r ~/Applications/"Desk Tile".app
defaults delete postoffice.desk-tile   # optional: forgets its place
```

An install from before the tile stopped starting at login also left
`~/Library/Logs/postoffice-desk-tile.log`; delete it if it is there. Its
LaunchAgent is removed when you run `install-desk-tile.sh` again; without
that, remove it with `launchctl bootout gui/$(id -u)/postoffice-desk-tile`
and `rm ~/Library/LaunchAgents/postoffice-desk-tile.plist`.

## 7. Teach each agent the postoffice skill

The server tells every agent what its tools do, but each agent also needs
to know when to check its mail and how to treat what it finds. That is the
`postoffice` skill, kept with your other agent skills and installed by hand
per agent, with the agent's own box id filled in. Its install notes list
each agent, its box and where the skill goes. Install it for one agent at a
time and retire that agent's old file-based mail skill in the same step, so
no agent is left with two ways to get mail.

The trigger word is **postoffice**: "check the postoffice", "send this to
hermes through the postoffice". "post office" and "agent mail" work too.
"email" never does: it means an agent's own external email account (GrokBot
has one), which you ask about separately ("check your email").

After installing it, start a new session and say "check the postoffice". The
first line of the answer names the skill version and the agent's box.

The skill's version is its own. What it must match is the server's protocol:
`whoami` returns `protocol`, an integer the server raises whenever the tools
agents depend on change (a tool, an argument, a result key or a refusal
text). Each instance skill declares the protocol it was written for in its
front matter, as `protocol: <n>`, calls `whoami` when it checks its box, and
when the two differ reports `postoffice protocol mismatch: skill <a>, server
<b>`, so you know to regenerate that skill from the template.

## 8. Troubleshooting

**Check the shim with `whoami`.** In a Claude Code session, ask Claude to
call the postoffice `whoami` tool. It returns your box (`box_id`), the
registered repo of the current checkout (`current_repo`) and the checkout
path the shim sent (`repo_path`). `postoffice mail whoami` shows the same for
a shell-only agent.

- `postoffice: no token ...`: the Keychain has no `claude_code` item. Run
  the `issue-token` command from step 3.
- `postoffice server not reachable at ...`: the server isn't running or
  listens elsewhere. Check `/healthz` below.
- `current_repo` is null and `repo_path` is null: the shim found no git
  checkout, because its host launched it outside one (often the host's own
  start folder or your home folder), `POSTOFFICE_REPO_DIR` is relative or
  names a missing folder, or git took longer than 0.5 seconds. Start the
  agent in the repo, set the working directory in the host's MCP config, or
  set `POSTOFFICE_REPO_DIR` to the checkout's absolute path in the shim's
  environment (for `postoffice mail`, in the agent's shell). Only the shim
  and `postoffice mail` read it; the SessionStart hook uses the `cwd` Claude
  Code gives it.
- `current_repo` is null but `repo_path` names a checkout: that checkout
  isn't registered, is inactive, or matches more than one registered repo
  (two repos with the same remote, say). Check `postoffice admin repos`.
- `current_repo` names the wrong repo: `repo_path` shows the checkout the
  shim detected. The shim detects it once, at start-up, so a host that
  switches workspace keeps the first one until the shim restarts.

To pin the checkout for an MCP host, add the variable to the shim's entry,
for example:

```json
{
  "command": "postoffice",
  "args": ["shim"],
  "env": {"POSTOFFICE_REPO_DIR": "/Users/<you>/Projects/<repo>"}
}
```

**Check the server.** `curl http://127.0.0.1:7311/healthz` returns
`{"ok": true}` when the server runs. With the LaunchAgent, its log is
`<checkout>/data/serve.log`.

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
