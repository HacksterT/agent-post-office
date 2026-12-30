# AGENTS.md

Instructions for every coding agent working in this repository, including the
software factory's agents. `CLAUDE.md` imports this file.

## Project

Agent Post Office. Its purpose, scope and architecture are defined in
`docs/design.md`. Read it before changing anything outside `factory/` or
`.claude/`. The repository is public: never commit secrets, personal data,
private hostnames or internal URLs.

Tokens: the code reads them from the macOS Keychain (service `postoffice`,
account `<box>`), or, for a headless box only, from a token file (see Admin
and Shim). `.env` at the repository root is the owner's record of
them (gitignored, mode 600; `.env.example` lists the keys). Agents never
read, print, copy or edit it, and `.claude/settings.json` denies file access
to it. It also holds `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` for alerts:
`scripts/telegram-alert.sh` is the only thing in the repository that reads
`.env`, and only those two keys. The Python code and tests never load it:
tests use temporary data homes, a temporary `HOME`, made-up tokens, a
stubbed Keychain and, for the script, a temporary env file.

## Setup

The project is the `postoffice` Python package (`src/postoffice/`), managed
with uv (Python >=3.12). Install it and its dev tools into `.venv` with:

```bash
uv sync
```

No env files are needed yet.

## Data home

The store lives in the data home, which `config.data_home()` alone decides:
`$POSTOFFICE_HOME` when it is set and not empty; otherwise `<root>/data`
when the package runs from a checkout (its folder is `<root>/src/postoffice`
and `<root>` holds `pyproject.toml` and `.git`, a folder or a worktree's
file; `config.checkout_root` checks the layout and runs no git), which is
true of the editable install, `uv sync` and a job worktree; otherwise, for
any other install such as a wheel, `~/PostOffice`. Resolving it creates,
opens and runs nothing. `postoffice home` prints it with a newline and exits
0, opening no store, creating nothing and writing no audit row; it takes no
options. `scripts/window-start.sh` and `scripts/window-stop.sh` (which find
the command through `scripts/postoffice-home.sh` and print one line and exit
1 when it is missing, fails or prints nothing) and the desk tile get the
path from `postoffice home` and never hard-code it.

Every command that opens the store resolves it with `config.store_home()`
(`db.connect` with no home, `postmaster.screen`'s default, `serve`, `window`,
`glance`, every `admin` command and `postmaster check|log|review|stats`).
It refuses with `config.StrandedStore` while `$POSTOFFICE_HOME` is unset or
empty, the default is the checkout's `data/`, `<root>/data/postoffice.db`
is not a file and the legacy `~/PostOffice/postoffice.db` is, so a pull
never quietly starts an empty store. `cli.main` prints `postoffice: the
store is still in <legacy>, but the data home is now <new>: move it as
docs/setup.md describes, or set POSTOFFICE_HOME=<legacy>` on stderr,
nothing on stdout, exits 1 and creates nothing in either folder; `serve`
refuses before the app is built and `window` after its host and server URL
checks. `postoffice home`, `shim`, `hook`, `mail`, `relay` and `setup` never
refuse. The move itself is "Move the store into the checkout" in
`docs/setup.md`.

`/data/` is git-ignored (anchored to the root, so it covers a worktree's own
`data/` too) and is never staged or committed. Agents in the main checkout
may read and edit it (the owner's choice), but its mail is untrusted data like
all mail; ruff excludes `./data`, and mypy and pytest never reach it. Because the live store is an
ignored folder in the main checkout, `git clean -x` or `git clean -X` there
deletes it and `git stash --all` moves it away: never run them in the main
checkout.

The data home holds `postoffice.db` and `blobs/`, the files handed
over with `put_file`: one file per blob, named by the sha256 of its content.
`blobs.put` makes `blobs/` 0700 and each blob file 0600. A filesystem
error in the blob store reaches the caller only as `file store unavailable`,
as does a blob file that is not valid UTF-8 for the `get_file` caller;
a missing blob file still gives `message not found`. Tests must
always use a temporary home, never the real one: the autouse fixture in
`tests/conftest.py` points `POSTOFFICE_HOME` at each test's `tmp_path`, and
another points `HOME` at an empty temporary directory, so no test (nor the
shim or hook it launches) sees the owner's token files. A session-wide
guard in `tests/conftest.py` wraps `db.connect` and fails any test whose
store resolves outside the pytest base temp directory, before anything is
created or opened; `monkeypatch.undo()` does not remove it.
`db.connect` makes the data home 0700 and `postoffice.db` with its `-wal` and
`-shm` files 0600 on every open, and tightens looser modes.

## Admin

The owner administers the post office with the local `postoffice admin` CLI
against the data home:

- `issue-token <box> [--label L] [--keychain] [--env-file PATH] [--token-file]`: issue a new token for a box.
- `revoke <hash-prefix>`: revoke one credential by at least 8 hex characters of its hash.
- `tokens`: list credentials (box, label, 8-character hash prefix, created and revoked dates).
- `add-box <box_id> --name N`: add an active box.
- `add-repo [<repo_id>] --path P [--remote R] [--description D]`: register a repo by absolute path; any userinfo in a `scheme://` remote is removed before it is stored. Without a repo id, the id is derived from the path's last folder name (lowercased, each character outside `[a-z0-9_-]` replaced by `-`, leading `-` and `_` dropped; a name that gives no valid id is refused with `postoffice: the folder name does not give a valid repo id`) and, when `--remote` is not given, the remote is the folder's `origin` (`git -C P remote get-url origin`, 0.5-second limit, userinfo removed; none when git fails or there is no `origin`). With a repo id, git is never run.
- `repos`: list registered repos, inactive ones included, with a last status column (`active` or `inactive`).
- `deactivate-repo <repo_id>`: make a repo inactive.
- `reactivate-repo <repo_id>`: make an inactive repo active again.
- `boxes`: list every box, inactive ones included: id, display name, `active` or `inactive`, its count of live (unrevoked) credentials and its door, as `id\tname\tstatus\tlive\tdoor`.
- `deactivate-box <box_id>`: make a box inactive; for `troy` it also warns that the window can't send until it is reactivated.
- `reactivate-box <box_id>`: make an inactive box active again.
- `set-door <box_id> {internal,tunnel}`: move a box to a door (see Dev server); its credentials stay as they are. Audit row `admin_set_door` (`box=<b> door=<d>`).
- `allow-recipient <box_id> <recipient>` and `disallow-recipient <box_id> <recipient>`: add a box to, or remove it from, the boxes `box_id` may write to while its door is `tunnel` (the `allowed_recipients` table). Audit rows `admin_allow_recipient` and `admin_disallow_recipient` (`box=<b> recipient=<r>`).
- `set-pin`: set or change Troy's release PIN, typed at the terminal (see Release PIN).
- `pin-status`: print `set` or `not set`, and `locked until <time>` while the PIN is locked.
- `certified`: print one line of compact ASCII JSON per Certified letter, oldest first, with exactly the keys `message_id`, `sender`, `recipients`, `kind`, `repo`, `rules` and `reason` (control characters only as escapes); nothing when there are none. Audit row `admin_certified` (`count=<n>`).
- `release <message_id>`: release a Certified letter with the PIN (see Release PIN). Refused, in this order, with `no Certified letter <message_id>`, `pin.NOT_SET`, `release needs a terminal: run postoffice admin release <message_id> yourself in a terminal` and `PIN entry is locked until <time>`; then it reads the PIN with `getpass` from the terminal only (`no PIN entered` for an empty entry or end of input) and prints `released <message_id>`. A wrong PIN gives `wrong PIN`, or the lock text on the fifth, and still commits its `pin_fail` count.
- `open-counter`: open the counter for 60 minutes with the PIN (see Release PIN), so tunnel mail is not held (see Dev server). Refused, in this order, with `pin.NOT_SET`, `open-counter needs a terminal: run postoffice admin open-counter yourself in a terminal` and `PIN entry is locked until <time>`; then it reads the PIN with `getpass` from the terminal only (`no PIN entered` for an empty entry or end of input) and prints `counter open until <time>`. A wrong PIN gives `wrong PIN`, or the lock text on the fifth, and still commits its `pin_fail` count.
- `close-counter`: close the counter, with no PIN; prints `counter closed`, or `counter was not open` (exit 0, nothing written) when it was closed or had expired.
- `counter-status`: print `open until <time>` or `closed`; it writes no audit row.
- `reject <message_id>`: after `no Certified letter <message_id>` is ruled out, writes `Reject <message_id>? It will never be delivered. Type yes to reject: ` on stderr and reads one line of stdin; only `yes` (surrounding whitespace ignored) rejects and prints `rejected <message_id>`, anything else or end of input is refused with `not rejected` and writes nothing.

Every box has a door, `internal` (the default, and every box's after the
schema version 6 upgrade) or `tunnel`, and a list of allowed recipients, empty
until set. Only `set-door`, `allow-recipient` and `disallow-recipient` change
either; no window route, control or MCP tool does, and neither cares whether
the boxes are active or what the box's door is. Each refuses, printing
`postoffice: <message>`, exiting 1 and writing nothing: an unknown box or
recipient (`no such box: <id>`), `set-door troy tunnel` (`troy stays on the
internal door: the window sends as troy through the local server`), the door a
box already has (`box <box> already has door <door>`), a pair already listed
(`<recipient> is already an allowed recipient of <box>`) and a disallow of a
pair not listed (`<recipient> is not an allowed recipient of <box>`). A door
other than `internal` or `tunnel` is a usage error (exit 2).

An inactive repo keeps its row and its mail: deliveries already tagged with
it are never changed, and `check_box` with `repo="*"` still lists them. Until
it is reactivated, agents no longer see it in `list_repos`, sessions in it
resolve to no repo, mail cannot be tagged to it (a `repo` or `box@repo` naming
it is an unknown repo, and `repo_required` leaves it out) and the window's
compose list omits it. `add-repo` refuses an inactive repo's id or path and
says to reactivate it instead.

An inactive box keeps its row, its credentials and its mail. Until it is
reactivated its tokens get 401, its `/events` streams end, other boxes can't
send to it and the window drops its column. Reactivating restores the same
tokens; nothing is reissued. Deactivating `troy` stops the window from
sending.

A token is shown once on stdout, or, with `--keychain`, `--env-file` and/or
`--token-file`, goes only to the Keychain (service `postoffice`, account
`<box>`), the env file (which must be git-ignored; it ends at mode 0600)
and/or the token file. The env-file
write is refused when git cannot tell whether the file is ignored, that is
when `git rev-parse` fails for any reason other than "not a git repository
(or any of the parent directories)", including when git stops at a
filesystem boundary. An owner who keeps the env file on a separate volume
can set `GIT_DISCOVERY_ACROSS_FILESYSTEM=1` so git checks across it.
`--token-file` writes the token and a newline to
`~/.config/postoffice/<box>.token` at mode 0600, through a temporary file in
the same folder moved into place with `os.replace`, after the Keychain and
env-file writes. Before anything is issued, a missing folder is created at
0700 (with `~/.config` if needed) and a folder you own with any group or
other bits is tightened to 0700; a folder path that is a symlink, isn't a
directory or belongs to another user is refused with `postoffice: <folder>
is not a directory owned by you`, and nothing is issued or written. When the
home folder cannot be found, the command is refused with
`postoffice: cannot find your home folder for ~/.config/postoffice`, and
nothing is issued or written.
Replacing a token file never revokes the token it held: stderr says that
token is still live and to revoke it with `postoffice admin tokens` and
`postoffice admin revoke <hash-prefix>`. The file is weaker than the
Keychain, since any process running as the user can read it: use it only for
a box whose agent runs headless and can't use the login Keychain, never for
`troy`.
Issuing a `troy` token to the Keychain likewise never revokes an earlier
live troy credential: when the issue succeeds and troy had one before it,
stderr says `postoffice: an earlier troy credential is still live; find it
with postoffice admin tokens and revoke it with postoffice admin revoke
<hash-prefix>`, after the token-file notice when both apply.
If a destination fails, the new credential is revoked. The Keychain write
(`security -i`) is limited to 30 seconds; one that runs longer counts as a
failed Keychain write, so the credential is revoked and the usual Keychain
failure text is shown, in the CLI and the window alike. Only sha256 hashes of tokens are
stored. Every successful admin command writes one audit row, except
`counter-status` and `close-counter` on a closed counter, which write none.
Admin commands are never exposed over MCP.

## Dev server

`postoffice serve` runs the MCP server (Streamable HTTP at `/mcp`) with
uvicorn, against the data home. Start it on a given port with a throwaway
home:

```bash
POSTOFFICE_HOME=$(mktemp -d) uv run postoffice serve --port <port>
```

Issue a test token against that same home, then send it on every `/mcp`
request as `Authorization: Bearer <token>`:

```bash
POSTOFFICE_HOME=<that dir> uv run postoffice admin issue-token claude_code
curl -s http://127.0.0.1:<port>/mcp -H "Authorization: Bearer <token>" \
  -H "Accept: application/json, text/event-stream" -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"curl","version":"0"}}}'
```

A request without a valid token gets 401. An unknown, revoked or
inactive-box token writes at most one `auth_fail` audit row per 8-character
hash prefix per 5 minutes, and the next row for that prefix carries the number
of failures suppressed in between as `suppressed=<n>`. Across all prefixes at
most 20 `auth_fail` rows are written per 5-minute window; a failure over that
cap writes nothing and is counted, and the first auth failure after the window
appends a `cap=20 suppressed=<n>` row. A failed audit write or commit leaves
all `auth_fail` counts as they were before that request. A `send`, `ack` or
`put_file` rejected for a secret pattern writes at most one `send_rejected`,
`ack_rejected` or `put_file_rejected` row per box, action and pattern per 5
minutes, and the next row for that group carries `suppressed=<n>`.
A request carrying an `mcp-session-id` opened by another box gets 403.
A `/mcp` request body over 7056044 bytes (a 5 MiB file as base64 plus
64 KiB) gets 413.
`GET /events` is push: an authenticated Server-Sent Events stream of
header-only events (`message_id`, `thread_id`, `sender_box`, `kind`,
`repo_id`, `summary`, `response_expected`; never parts) for the caller's box
and repo, by the same repo rule as `check_box`. Its 200 response carries the
header `X-Postoffice-Box` with the token's box (for every box, `troy`
included), once. Every response to an authenticated request on `/mcp`
carries the same header, once, naming the caller's box, so the clients
learn the token's box from their `initialize` response; the middleware's
401 and 403 answers and `GET /healthz` do not carry it. On connect `/events` replays the
box's un-acked deliveries whose `notified_at` is NULL, oldest first, then
streams each new delivery as `send` commits, with a comment heartbeat every
30 seconds. The first event sent for a delivery sets its `notified_at` and
writes a `notify` audit row. Before each event and heartbeat the stream
rechecks its credential, and it ends once the token is revoked or its box
deactivated. Each stream's queue holds at most 100 unwritten events; a stream
whose queue overflows is ended without writing anything more, and its
unwritten mail keeps `notified_at` NULL, so it is replayed on reconnect. A box
may hold at most 16 concurrent streams; one more gets 429
`{"error": "too many streams"}`.
`GET /healthz` needs no token and
returns `{"ok": true}`. The server binds to loopback only: `--host` accepts
`127.0.0.1` (the default), `::1` or `localhost`, and the default port is 7311.
Factory agents run it on the port they are assigned and stop only the process
listening on that port.

`--door internal|tunnel` (default `internal`) sets the one door a listener
serves; run both doors on one home by giving each its own `--port`. A token
works only on the listener whose door is its box's stored door, read from the
store on every request in the same transaction as the token lookup. Any other
live token gets the same 401 `{"error": "unauthorized"}` as an unknown token,
before any tool or `/events` runs, and goes through the same `auth_fail`
limits with detail `hash=<p8> door=<the box's door>` (then ` suppressed=<n>`).
An open `/events` stream rechecks the door with its credential before each
event and heartbeat, and ends once `set-door` moves its box to the other
door. Each listener process pushes `/events` live only to its own streams,
so mail sent through the other listener reaches a stream through replay when
it reconnects.

Every listener keeps the MCP SDK's DNS-rebinding guard on: `/mcp` answers a
`Host` other than `127.0.0.1`, `localhost` or `[::1]` (any port) with 421,
and an `Origin`, when sent, other than `http://` to those with 403.
`--public-host NAME`, accepted only with `--door tunnel` (otherwise
`postoffice: --public-host is only for --door tunnel`, exit 1, before the
app is built), adds the one host name a Cloudflare tunnel forwards to that
listener, so a cloud connector's requests pass the guard. NAME is
lowercased and must be a plain DNS name with a dot and a letter-led last
label: no scheme, port, path, wildcard or IP address (an argparse error,
exit 2). It is compared with the `Host` header exactly, and it belongs in
the owner's LaunchAgent, never in the repository.

A box whose door is `tunnel` sends under layer 1 rules on top of every
other check, which keep their messages and run first. A broken rule is a
tool error with a fixed text, nothing is stored, delivered or audited as
`send`, and a `send_rejected` row with detail `rule=<rule>` is written,
coalesced per box, action and rule like the secret-pattern rows:

- `recipient`: every addressed box must be on its allowed list; an empty list allows no one. `tunnel mail may go only to this box's allowed recipients`
- `kind`: `note` or `task` only. `tunnel mail must be a note or a task`
- `text_size`: the UTF-8 bytes of its text parts plus the compact JSON of its data parts, at most 32768. `tunnel mail carries at most 32768 bytes of text`
- `file_type`: each file's part `mediaType` (when given) and its stored media type must be `text/<subtype>` or `application/json`. `tunnel mail files must be text/* or application/json`
- `file_size`: each file at most 1048576 bytes. `tunnel mail files must be at most 1048576 bytes (1 MiB)`

A tunnel box's letter that is its 21st or more in the hour, or 101st or more
in the day, ending at its `created_at` (counting every message the box sent
in that window, this one included) gets a `tunnel_over_limit` audit row (the
box, the message id, detail `hour=<n> day=<n>`) and is Certified in the
send's transaction, with no model request: its screenings row is
`certified` with reason `over the tunnel volume limit`, and it gets the
`postmaster_certified` row `cause=over_limit rules=` and the certified alert
(see Postmaster).

A send is held when the sender's door or any addressed box's door is
`tunnel` (read in the send's transaction, whichever listener it arrives on),
except that a send from `troy` is never held: Troy's letters to a tunnel box
are delivered, pushed and queued for screening like internal mail. A held
send's transaction writes the letter, its deliveries and the `send` row as
usual, but instead of queueing it writes a `certified` screenings row
(`rules` `[]`, no reason) that hides the letter from its recipients at once;
it publishes nothing and wakes no worker. The server then screens it before
`send` returns (see Postmaster). Each server app screens at most 4 held sends
at once (`screener.HELD_SCREENING_THREADS`), in its own thread limiter,
separate from the default limiter other thread work uses; a held send beyond
that waits for a slot, hidden behind its hold row, and is then screened as
usual. A held send that ends Certified returns the
usual result plus `"certified": true`; a clear held send and every other
send return exactly the usual result, with no `certified` key. Because the
wait for a slot and the model call (up to 60 seconds) both count,
`postoffice mail send` waits up to 75 seconds for its result; a send that
also waits long for a slot may still outlast it, and the client then reports
its timeout while the server still stores, screens and holds or delivers the
letter. The window never waits on a held screening, because a send from
`troy` is never held. While the counter is open (see Release PIN), read in
the send's transaction, no send is held: tunnel mail is delivered, pushed and
queued for screening like internal mail, and returns no `certified` key.
The one exception is an over-limit tunnel letter (below), which is still
Certified at once. Layer 1 and the `put_file` limits still apply, and no
tool result, header or `/events` event shows whether the counter is open.

A tunnel box's `put_file` is refused once the box already has 20 successful
`put_file` calls in the past hour, or 100 in the past day, counted from its
`put_file` audit rows (a refused call writes none, so it is not counted; a
repeat of identical content is). On the tunnel listener the upload takes
the write lock (`BEGIN IMMEDIATE`) before the door and the count are read,
before the content is decoded, and holds it until its audit row commits, so
concurrent uploads are counted one at a time. An upload that can't get the
lock within the busy timeout gets the tool error `the post office is busy;
try the upload again` and stores and writes nothing. The refusal is the
tool error `tunnel boxes may store at most 20 files an hour and 100 a day`:
nothing is stored and no `put_file` row is written, and a `put_file_rejected`
row with detail `rule=hour_limit` (or `rule=day_limit` when only the day
limit is reached) is written, coalesced per box, action and rule like the
other rejection rows. Internal boxes get none of these rules or counts and
take no extra lock.

`send` takes three kinds: `note` (the default), `task` and `admin`.
`access_request` and `access_result` are reserved and can't be sent. Admin
mail is about the machine or the post office, not a repo: it never carries
one, and a `repo` (even an empty one) or a `box@repo` address is refused with
`admin mail is not about a repo; leave repo empty`. It never gets
`repo_required` and is always delivered untagged, so every session of the box
sees it. The kind is only a label: it gives no extra rights, the post office
runs nothing, and its content is untrusted like all mail.

`whoami` returns `{"box_id", "current_repo", "repo_path", "protocol"}` on both doors (`repo_path` is described under Shim).
`protocol` is `server.PROTOCOL_VERSION`, an integer (1 today) for the tool
surface agents depend on, separate from the package version and from each
skill's own version. It is raised by one when a tool is added or removed,
when a tool argument or result key is added, removed or changes meaning, or
when a refusal text agents match on changes, and `tests/test_protocol.py`
pins it, so a bump means updating that test. Each instance skill declares
the protocol it was written for (`docs/setup.md`, section 7).

A delivery is owed (`mail.OWED`) when its letter has `response_expected = 1`,
passes `mail.NOT_HELD`, and the recipient box has sent no message in the
same `thread_id` later than the letter (by `created_at`, then by message id
for the same instant), with or without `in_reply_to`, that is not itself
held (Certified or rejected: the asker never gets it; once released it
counts). The sender's own
follow-ups and a recipient's earlier messages do not count, each recipient
owes its own copy, and acking has no effect on it: `ack` keeps its meaning
and is never refused. It is overdue when the letter is also older than
`mail.OWED_OVERDUE_HOURS` (4). Both are derived when read, with no column and
no timer; the `messages_thread_id` index (`thread_id, sender_box,
created_at`) serves the check. `mail.owed(conn, box_id=None)` lists owed
deliveries oldest first with the letter's headers, `debtor_box`, the
delivery's `read_at` and `acked_at`, `age_seconds` and `overdue`.
`check_box` takes `owed` (default false): when true it lists the caller's
owed letters, read or not and acked or not, with the same repo rule and
`limit`. `ack` returns `{"ok": true}`, plus `"reply_owed": true` when the
caller still owes the letter a reply after the ack; the key is absent
otherwise.

## Window

`postoffice window [--host H] [--port P] [--server URL]` serves the owner's
view of every box's mail to a browser, and lets the owner write as `troy`.
It is a separate process from `serve` and is never exposed over MCP.
`--host` defaults to `127.0.0.1` and `--port` to `7312`. It binds to
loopback only, with the same host rule as `serve`: `127.0.0.1`, `::1` or
`localhost`. Any other host is refused with the same message
`serve` prints. It also refuses to start when the host of its server URL
(`--server`, `$POSTOFFICE_URL` or the default) is not `127.0.0.1`, `::1` or
`localhost`, printing `postoffice: refusing to send through <host>: the
window sends only to a post office server on this machine (127.0.0.1, ::1 or
localhost)` (`<no host>` when the URL has none or cannot be parsed); nothing
starts and nothing is written.

After those checks it refuses a stranded store (see Data home), then refuses
to start when the data home has no `postoffice.db`, printing
`No post office store at <home>. Run postoffice serve or postoffice admin first.`
and creating nothing. At start it prints one line, `Post office window:
http://<host>:<port>/?key=<key>`, with an IPv6 host in brackets, and writes
one `window_open` audit row (no box, detail `port=<port>`). The launch key
stays in memory and is never written to the audit log. The window runs
uvicorn without its access log, so the key in the link is not written to
stderr either. Opening that link
admits the browser: the right key sets an `HttpOnly`, `SameSite=Strict`
session cookie and redirects to `/`, and every later request presents the
cookie. The mail views read the store on a read-only SQLite connection, so
viewing mail never changes a delivery. Besides the `window_open` row, the
window writes the store only for admin actions, through the `/api/admin/`
routes below, each on its own `db.connect` transaction with the CLI's audit
row plus ` via=window`. Sends and acks as `troy` go through the server
(`/api/send` and `/api/ack`, below), never straight to the store.

The page at / is a brass-and-wood counter, refreshing from /api/boxes,
/api/mail and /api/messages/<id>: a plate pinned to the top of the page, the
Postmaster column, one column per active box, an idle row and a letter modal.
The Postmaster column always comes first. Box columns with letters in line
follow by unacked count, highest first, then box id; a box with no one in
line moves to the idle row below them (`#idle`, by box id), where its
column shrinks to its sign (and its handled drawer, when it has stubs). The busy columns are reordered on first load and on each
60-second full refresh; a 5-second tick moves only a box whose unacked count
went to or from zero, between the busy and idle rows. Keyboard focus survives
every move, and the compose To boxes and the admin tables keep the
`/api/boxes` order. Above 40rem the columns fill the width in a grid
(`repeat(auto-fill, minmax(16rem, 1fr))`) that wraps to new rows and the
idle signs in a grid of `minmax(12rem, 1fr)`; each column is as tall as its
own letters (`align-items: start`). At 40rem and below the columns stay 16rem
wide in one row that scrolls sideways. At 64rem and wider the page has a
2-inch margin each side (`--hall`) where two walls of PO boxes, drawn with
CSS gradients only, run back in perspective (`body::before` and
`body::after`, fixed, turned 46 degrees in a 28rem perspective so their far
edges meet the columns, each box with a light dot, fading into the wood with
a mask); the columns and idle row sit above them. The focus ring is
`--paper` on wood (the column row and everything in a column) and ink
(`--brass-ink`) on paper and brass.
The plate (`position: sticky`, top 0) holds the title with the band name
`Gideon’s Band` under it (`#band`, in the serif `--font`, italic), "Write a letter", the
Certified pill and "Back office", then a row with the open counter control
(see below), and under them the attention strip
(`<nav id="attention" aria-label="Needs attention">`): only what is waiting,
two items to a column (`grid-auto-flow: column`, two rows), each a button
with a red `--stamp-red` light, a name and a count that scrolls to and
focuses its column. Its items are `Counter open` (while the counter is open,
with no count; it focuses `Close counter`), `Needs your answer` (troy's owed
letters at any age, glance's `to_answer`, while above 0; it focuses troy's
column), `To sign` (Certified letters),
`Flagged` (flagged letters not yet reviewed, see below), `Owed replies`
(the overdue owed replies agent boxes owe, glance's `owed`, while above 0;
it focuses the column of the box that owes the most, then by box id), then
each box with letters in line by its display name, busiest first; with none
it shows `Nothing needs you.`. It updates with the columns, the Certified
list, the flagged list, the owed count and the counter, and is hidden on
`/admin`. `GET /api/owed` reads on the read-only connection, writes no audit
row and returns `{"owed": <n>, "boxes": {<box_id>: <n>}, "to_answer": <n>}`:
the overdue owed deliveries of active boxes other than `troy`, in total and
per box (a box with none left out), and troy's owed deliveries at any age (0
while troy is inactive), from `window.owed_summary`, the function glance
uses, which reads `mail.owed` once. The page reads it on load, on each
60-second full refresh and after each send from the compose modal; a failed
read other than 401 leaves the strip as it was.
Each box column's header is a sign on brass: the box's display name as an
`h2`, followed by its box id in parentheses in the smaller serif (`.door-id`),
then `<n> in line` (its unacked letters) or `No one in line`; under it sits a
10px `--marble` counter ledge with a 1px `--paper` top edge. The count
updates on every 5-second tick, full refresh and ack collapse. The name, the
count, the attention strip and the Postmaster captions use `--sign-font`, a
system condensed sans stack (`"Avenir Next Condensed", "Helvetica Neue",
"Arial Narrow", sans-serif`, no web font); everything else, letters
included, keeps the serif `--font`.
`/api/mail` returns every unacked delivery plus the acked ones from the last
8 hours (`HANDLED_HOLD_HOURS`, cut off from `db.utc_now()` at each request),
at most the 100 most recently acked per box (`HANDLED_CAP_PER_BOX`), both
applied before the `since` filter. Each column shows its unacked letters as
full envelopes, oldest first, and below them a handled drawer
(`.handled-drawer`): a toggle button labelled `<n> handled · show` or
`<n> handled · hide`, with `aria-expanded` and `aria-controls`, over a list
of one-line receipt stubs, newest acked first. Each stub shows the sender,
the summary and a `HANDLED <time>` postmark (the relative time of the ack,
the absolute time as its title), and opens the same letter modal as an
envelope. The drawer is collapsed on load, keeps the owner's open or closed
choice in memory across refreshes, and is hidden when the column has no
stubs; `<n> in line` counts unacked letters only, and `No mail.` shows only when
a column has neither envelopes nor stubs. When the 60-second full refresh
finds a letter acked, its envelope collapses into a stub over 200 ms
(`--drop-ms`), with no animation under `prefers-reduced-motion`. A "Write a letter" button on the plate and
a "Reply" button in the letter modal open a compose modal (To, Repo, Kind
of Note, Task or Admin, a `Reply wanted` checkbox, Summary of at most 200
characters, Body), filled from
/api/boxes and `GET /api/repos` (active registered repos by id). Choosing
Admin clears and disables Repo and shows the note `Admin letters carry no
repo.` under it; switching back to Note or Task restores the repo chosen
before for that letter only (or none if it is no longer listed), and every
new letter, reply or send forgets it. An admin letter shows an `Admin` tag on
its envelope and `Admin` as its kind, and Reply keeps the kind of the letter
(a task or admin letter stays so, anything else becomes a note).
To is a group of checkboxes, one per active box, so one letter can go to
several boxes; sending with none ticked shows `Choose at least one box.`
and sends nothing, and Reply ticks only the sender.
`Reply wanted` is unticked on every new letter and reply; ticked, the
letter is sent with `response_expected` true, so each recipient owes it a
reply (see Dev server). A successful send runs a full refresh and rereads
`/api/owed`, so a reply clears its letter from `Needs your answer` and
turns its tag to `Answered` with no extra step.
An envelope shows its summary on up to two lines, ellipsized after that
(its button's label, `From <sender>: <summary>, unopened` or `, opened`,
keeps the whole summary), and gives each mark its own place on a CSS grid.
Top left is the postmark, `<sender> · <time>` (the relative send time, the
absolute one as its title) in one small tag; top right is the kind tag,
`Note`, `Task` or `Admin`, on every letter. Postmark, kind and repo share one
perforated tag shape at 0.72rem: the postmark on `--marble`, the kind on
`--stamp-red` (`Note` on `--wood`), the repo in small caps on `--brass` at
the lower left. The task state sits under the kind, then the clip for files,
Flagged as a red hand stamp with its rule ids inside it at the lower right,
Unscreened as a dashed tag at the lower left, and `Reply owed` as an ink tag
on the last row while the recipient owes the letter a reply, or, in the same
place, a quieter `Answered` tag on `--marble` once a letter that asked for a
reply (`response_expected` true) is no longer owed. The flap across the top
shows whether the recipient has opened the letter: a filled `--brass` flap
pointing down while `read_at` is NULL, a `--marble` flap lifted up once it
is read.
`/api/mail` leaves out Certified and rejected letters (the shared condition
`mail.NOT_HELD`); a released one is listed as usual. Each `/api/mail` row also has `screening`, `{"status", "rules", "review"}` from the
letter's `screenings` row (`rules` a list, `[]` when none; `review` the
letter's `screening_reviews` mark, or `null` before Troy reviews it) or
`null` without one, `owed`, true while the row's recipient owes the
letter a reply (`mail.OWED`, an extra `MAIL_SQL` column), and
`response_expected` (true, false or `null`, as stored), and `/api/messages/<id>` has `screening` as `{"status",
"rules", "review", "reason"}` or `null`; both read on the read-only
connection. A
flagged letter's envelope shows a `Flagged` mark and its rule ids, and its
button's label adds `, flagged by the postmaster` and `: <rule ids>`; an
unscreened one shows a quieter `Unscreened` mark and adds `, unscreened`.
An owed letter's label adds `, reply owed` after those, and an answered
envelope's adds `, answered`. A stub shows no
mark, repo tag, clip or stamp, except the `Reply owed` tag on its own line
under the summary while the letter is owed (never `Answered`), and its
label is `From <sender>: <summary>` with the screening and `, reply owed`
suffixes, then `, handled <time>`.
The letter modal then shows a `Postmaster` field (`Flagged: <rule ids>` or
`Unscreened`) and a `Reason` field. No other status is shown. An envelope
already on the counter picks up its mark on the 60-second full refresh.
The letter modal lists From, To (one line per delivery, `<box>` or
`<box>@<repo>`, then `unopened` or `opened <time>`, then `waiting` or
`handled <time>`), Kind, Repo (only when the letter has one), Task state
(only when set), Sent and the postmaster fields, then the body, then a
signature line with the message id, the thread id and any in-reply-to id.
`In this thread` lists the thread only when it has more than one letter.
A flagged letter's modal adds a review bar, `Was the flag right?` with
`Fair flag` and `Too strict`; after a mark it reads `Reviewed: fair flag.`
or `Reviewed: too strict.`.
When troy has an unacked delivery of the letter the modal shows an `Ack`
button, which posts `/api/ack` and, on success, closes the modal and runs a
full refresh, so the envelope folds into troy's handled drawer.
`GET /api/session` returns `{"csrf", "can_send", "reason"}`; with `can_send`
false Write a letter, Reply and Ack are disabled and show the reason (`The
troy box is not active.` or the no-token text below).

The window sends as `troy` only, and through the server: `POST /api/send`
calls the post office's own `send` tool over MCP at `--server`, else
`$POSTOFFICE_URL`, else `http://127.0.0.1:7311/mcp`, so the server stamps,
scans, audits and pushes it like any agent's send. Userinfo (user and
password) in that server URL is dropped before connecting; the post office
authenticates with the bearer token only. The `/api/send` call to the server
ignores proxy variables such as `HTTP_PROXY` and `ALL_PROXY` and goes
straight to the server URL. The token is read at each
send from the Keychain item service `postoffice`, account `troy` (issue it
with `postoffice admin issue-token troy --keychain`), never from
`$POSTOFFICE_TOKEN`, `$POSTOFFICE_BOX` or `.env`, and is never kept, logged
or returned. Besides the session cookie (401 without it, as for every
route), the request must carry `X-Window-CSRF` equal to the in-memory CSRF
value from `/api/session`, `Origin` exactly `http://` plus its `Host`, and a
JSON `Content-Type`; otherwise it gets 403 `Refused.` before the body or the
Keychain is read. A body over 524288 bytes (512 KiB), by `Content-Length`
or by the bytes read, gets 413 `{"error": "The request body is over 524288
bytes."}` before it is parsed or the Keychain is read. The body is
`{to, kind, summary, text}` plus optional
`repo`, `in_reply_to` and `response_expected`, where `to` is a box id or a
list of 1 to 16 different box ids; any other list gets 400 `{"error": "to
must be a box id or a list of 1 to 16 different box ids."}` before the
Keychain is read. `response_expected`, when present, must be `true` or
`false` (anything else, `null` included, gets 400 `{"error":
"response_expected must be true or false."}` before the Keychain is read),
and it is passed to the server's `send` only when `true`. A
malformed body or a server tool error gives 400
`{"error"}` (with `repos` for `repo_required`), success 200
`{"message_id"}`. No Keychain token gives 503 `No token for troy in the
Keychain. Run: postoffice admin issue-token troy --keychain`; a server 401
gives 503 `The post office server refused the troy token. Run: postoffice
admin issue-token troy --keychain`; and an unreachable server or the
10-second deadline gives 503 `The post office server isn't answering at
<url>.`, with the `<url>` shown without its userinfo (user and password).

`POST /api/ack` acks a letter in troy's box the same way: after the
`/api/send` guard (403 `Refused.`) and the admin body checks (16384 bytes,
a JSON object), a `message_id` that is not a string message id gives 400
`{"error": "message_id must be a message id."}` before the Keychain is read;
then it reads troy's Keychain token and calls the server's own `ack` tool
with that id, so the server writes the `ack` audit row as for any box. It
returns 200 `{"message_id", "acked": true}`, 400 `{"error"}` with the
server's tool error text (a letter not delivered to troy is `message not
found`), and the same 503 texts as `/api/send` for no token, a refused token
and an unreachable server. A repeat ack changes nothing.

The admin API lists, adds, deactivates and reactivates repos and boxes with
the same shared functions in `admin.py` as the CLI. `GET /api/admin/repos`
lists every repo, inactive ones included (`repo_id`, `path`, `remote`,
`description`, `active`), and `GET /api/admin/boxes` every box (`box_id`,
`display_name`, `active`, `live_credentials`, `door`); both read on the read-only
connection and write no audit row. The writes are `POST /api/admin/repos`
(`{path, description?}`, returning `{"repo_id", "path", "remote"}`),
`POST /api/admin/repos/<repo_id>/deactivate` and `/reactivate`
(`{"repo_id", "active"}`), `POST /api/admin/boxes` (`{box_id, name}`,
returning `{"box_id", "display_name", "active"}`) and
`POST /api/admin/boxes/<box_id>/deactivate` and `/reactivate`
(`{"box_id", "active"}`); the deactivate and reactivate routes take a JSON
object body (`{}`) and ignore its fields. Every admin `POST` is checked in
this order: the session cookie (401), the `/api/send` guard (CSRF value,
exact `Origin`, JSON `Content-Type`; 403 `Refused.`) before the body is read,
a body over 16384 bytes, by `Content-Length` or by the bytes read (413
`{"error": "The request body is over 16384 bytes."}`), then a malformed body
(400 with a fixed text), then a body holding text that is not valid Unicode,
such as a lone surrogate (400
`{"error": "The request body must be valid Unicode text."}`); none of these
opens the store. `POST
/api/admin/repos` then refuses, before git runs or the store is opened, a
path that is not absolute (`repo path must be absolute`), does not exist
(`repo path does not exist`), is not a directory (`repo path is not a
directory`) or whose real path is not directly inside the real `~/Projects`
(`repo path must be a folder directly inside ~/Projects`); it derives the id
and the remote as `add-repo` does without an id, passing the path to git as
an argument, and stores the normalized given path. A write opens its own
`db.connect`, makes the change and writes the CLI's audit row with
` via=window` appended to its detail (for example `repo=eleven-to-three
via=window`) in one transaction, then closes the connection. A refusal
gives 400 `{"error": <the CLI's message without "postoffice: ">}` and
writes nothing. `POST /api/admin/boxes/troy/deactivate` is refused with 400
`{"error": "The window can't deactivate troy. Use postoffice admin
deactivate-box troy."}` without opening the store; reactivating `troy` from
the window is allowed.

The token routes use the same shared functions in `admin.py` as
`issue-token`, `revoke` and `tokens`. `GET /api/admin/tokens` lists every
credential in `created_at, box_id` order as `box_id`, `label`, `hash_prefix`
(8 hex), `created_at` and `revoked_at`; unlike the repo and box lists it
reads on a writable `db.connect` and writes the `admin_tokens` row
(`count=<n> via=window`) in the same transaction. `POST /api/admin/tokens`
takes `{box_id, label?, keychain?, token_file?}` and, after the admin guard,
checks in order: field types (`box_id must be a string.`, `label must be a
string or null.`, `keychain must be true or false.`, `token_file must be true
or false.`; the two destinations default to false), then no destination
(`Choose the Keychain, the token file, or both.`), then a token file for
`troy` (`troy's token goes in the Keychain only.`), each a 400 before the
store, the Keychain or the token folder is touched. It then issues with the
CLI's rules: an unknown or invalid box or a refused token folder gives 400
with the CLI's text and writes nothing. Success commits the credential and
`admin_issue_token` (`box=<b> label=<l> hash=<p8> via=window`) and returns
200 `{"box_id", "hash_prefix", "destinations", "replaced_file"}`, with
`destinations` in the order `["keychain", "token_file"]`; when the token file
replaced an earlier one it adds `"warning": "The token file held an earlier
token, which is still live. Find it in the token list and revoke it."`, and
when a `troy` Keychain issue leaves an earlier live troy credential it adds
`"warning": "An earlier troy credential is still live. Find it in the token
list and revoke it."`; otherwise the body has no `warning`. A
failed destination write still commits: the new credential is revoked, the
row is `box=<b> label=<l> hash=<p8> failed; revoked via=window`, and the
route gives 500 `{"error": "The Keychain write failed. The new credential
was revoked."}` or `{"error": "The token file write failed. The new
credential was revoked."}`, with no exception text or path; a failed
Keychain write means the token file is not attempted. `POST
/api/admin/tokens/<hash_prefix>/revoke` takes a JSON object body (`{}`),
ignores its fields, revokes as `revoke` does and writes `admin_revoke`
(`box=<b> hash=<p8> via=window`); it returns 200 `{"box_id", "hash_prefix"}`,
adding `"warning": "The window can't send as troy until you issue a new troy
token to the Keychain."` for a `troy` credential, and every refusal (too
short, not hex, no match, ambiguous, already revoked) gives 400 with the
CLI's text and changes nothing. A token issued from the window goes only to
the Keychain and/or `~/.config/postoffice/<box>.token`: it never appears in
a response, the page, an audit row or a log, and `--env-file` stays
CLI-only.

The Certified routes use `admin.list_certified`, `admin.release_certified`
and `admin.reject_certified`, like the CLI. `GET /api/admin/certified` reads
on the read-only connection, writes no audit row, and lists every Certified
letter, oldest first, as `{message_id, sender, recipients, kind, repo,
summary, rules, reason, created_at}`. `POST
/api/admin/certified/<message_id>/release` takes `{pin}`; after the admin
guard, a missing or non-string `pin` gives 400 `{"error": "pin must be a
string."}` without touching the store or the PIN count. Otherwise it
releases off the event loop and returns 200 `{"message_id", "status":
"released"}`, with `postmaster_release` detail `decided_by=troy via=window`.
Its refusals are 400 `{"error"}`: `Wrong PIN.`, `The PIN is locked until
<time>.` (the fifth wrong PIN included), `pin.NOT_SET`, or `no Certified
letter <message_id>`. `POST /api/admin/certified/<message_id>/reject` takes
a JSON object body (`{}`), ignores its fields and returns 200
`{"message_id", "status": "rejected"}` (`postmaster_reject` detail
`decided_by=troy via=window`), or 400 `no Certified letter <message_id>`.
The PIN travels only in the release and counter open bodies and never
appears in a response, an audit row, an exception text or a log line.

The counter routes use `counter.py` (see Release PIN). `GET /api/counter`
reads on the read-only connection, writes no audit row and returns
`{"open_until": <time>}` while the counter is open, `{"open_until": null}`
when it is closed or expired. `POST /api/admin/counter/open` takes `{pin}`
and checks it like a release: after the admin guard, a missing or non-string
`pin` gives 400 `{"error": "pin must be a string."}` without touching the
store or the PIN count; otherwise it runs `counter.open_counter` off the
event loop on its own `db.connect` and returns 200 `{"open_until": <time>}`,
writing `counter_open` with detail `until=<time> via=window`. Its refusals
are 400 `{"error"}`: `Wrong PIN.`, `The PIN is locked until <time>.` (the
fifth wrong PIN included) or `pin.NOT_SET`. `POST /api/admin/counter/close`
takes a JSON object body (`{}`), ignores its fields, asks for no PIN and
runs `counter.close_counter` in one `db.connect` transaction: 200
`{"closed": true}` with a `counter_close` row (detail `via=window`) when the
counter was open, `{"closed": false}` and no row when it was closed or
expired.

The counter control has its own row on the plate, between the title row and
the attention strip, open or closed. It shows `Open counter` while the
counter is closed. While it is open it shows instead a
`--stamp-red` pill with `--paper` text, `Open until <local time> · <n> min
left` (minutes rounded up, at least 1; the absolute time as its title), in a
`role="status"` live region, and a `Close counter` button. The control reads
`GET /api/counter` on load, on every 5-second tick and after every open or
close; a failed read other than 401 leaves it as it was. `Open counter`
opens an in-page dialog headed `Open the counter for 60 minutes`, with the
line `Tunnel mail will be delivered before the postmaster reads it.`, the
same 4-digit PIN field and signature line as the release dialog, a message
line and Open and Cancel. The field is cleared whenever the dialog closes and
after every answer; a refusal shows the API's text in the dialog's message
line, and success closes it and shows the pill at once. Cancel or Escape
sends nothing. `Close counter` posts at once, with no confirm dialog. Both
post through the admin helper with `X-Window-CSRF`. The control is hidden on
`/admin`, which makes no counter request.

The counter's plate shows `Certified <n>` as a green pill only when there
are Certified letters (nothing at 0), inside a `role="status"` live region.
The Postmaster column (`<section id="postmaster">`, the first column, the
same size as a box's) is set apart by a 6px double `--certified-green` frame
and a `--certified-green` sign with `--paper` text: `Postmaster`, then
`<n> to sign` or `Nothing to sign`. Under `To sign for` it lists each
Certified letter as a card with a `--certified-green` top band: the postmark
and kind tags, the summary, `To:`, `Repo:` (when set), `Rules:` ids or
`none`, `Reason:` or `none` and `Message id:`, all set as text, with Release
and Reject buttons, or `Nothing to sign.`. Under `Flagged, for your
information` it lists, newest first, each flagged letter on the counter that
has no review mark yet, once however many boxes it went to: `<sender> to
<recipients>`, `Flagged: <rule ids>` and the summary, opening the letter
modal; or `No flagged letters.`. Marking the flag in the modal (`Fair flag`
posts `agree`, `Too strict` posts `too-strict`) takes it off the list; the
letter itself stays in its recipients' columns with its Flagged mark. The
Certified list and count load with the counter, reload on the 60-second full
refresh and after every release or reject, and are hidden on `/admin`.
Release opens an in-page dialog headed
`Sign for this letter`, with a line under the heading naming the message id
and sender, a 4-digit PIN field (`type="password"`, `inputmode="numeric"`,
`autocomplete="off"`, `maxlength="4"`, `pattern="[0-9]{4}"`, `required`),
the signature line `Your PIN is your signature.` under the field, a message
line and Release and Cancel; the field is cleared whenever the
dialog closes and after every answer, and the PIN is kept nowhere else. A
refusal shows the API's text in the dialog's message line; success closes
it and reloads the Postmaster column and the box columns. Reject opens the confirm dialog
naming the message id, and Cancel or Escape sends nothing. Both post through
the admin helper with `X-Window-CSRF`.

`POST /api/admin/screenings/<message_id>/review` takes `{mark}`, `agree` or
`too-strict`; after the admin guard, any other value gives 400 `{"error":
"mark must be agree or too-strict."}` without opening the store. It then runs
`screening_log.review` with no note and `via="window"` on its own
`db.connect` transaction, storing the mark in `screening_reviews` (replacing
an earlier one) with one `postmaster_review` row, detail `mark=<mark>
via=window`, and returns 200 `{"message_id", "review"}`; `message not found`
and `the letter has no verdict to review` give 400 with that text and write
nothing.

The plate's "Back office" button opens the admin page at `/admin` (the same
`index.html`, served behind the same session cookie; the launch key admits
only at `/?key=`), titled `Back office · Agent Post Office`, and its "Back to the counter" button reloads `/`, so the
columns and the compose Repo list show any deactivation. The page has three
sections on paper panels, each with a form, a message line and a table.
Repos lists every repo (Id, Path, Description, Status), adds one by absolute
path and optional description, showing the id and remote the server derived,
and deactivates or reactivates each row. Boxes lists every box (Id, Name,
Status, Door, Live credentials), with the door read-only, adds one by id and
name, and deactivates or reactivates each row; the `troy` row has no Deactivate button. Tokens lists
every credential (Box, Label, Hash prefix, Created, Revoked, with `live` for
an unrevoked one), issues a token for a chosen box to the Keychain and/or the
token file (Keychain ticked by default; Token file unticked and disabled while
`troy` is chosen), and revokes each live row. Inactive and revoked rows carry
their own style besides the status word. Deactivate box and Revoke first open
an in-page confirm dialog naming the box or the hash prefix; Cancel or Escape
sends nothing. Every write goes through one helper that posts JSON with
`X-Window-CSRF`, then reloads the section's table (and the boxes table after
a token action). Errors and warnings from the API appear as text in the
section's message line, never in `alert()`, `confirm()` or `prompt()`. The
token list is fetched only when the page loads and after an issue or revoke,
never on a timer, because each fetch writes an `admin_tokens` audit row. The
page never shows a token: the API never returns one.

## Glance

`postoffice glance` (`src/postoffice/glance.py`) prints what waits on Troy
and each agent box's mail as one JSON line, `{"in_line": <n>, "flagged":
<n>, "to_sign": <n>, "owed": <n>, "to_answer": <n>, "boxes": [...]}`, and
exits 0; it takes no options.
`in_line` is troy's unacked letters on the counter, `flagged` the flagged
letters on the counter with no review mark, once each however many boxes
they went to, `to_sign` the Certified letters as `admin.list_certified`
lists them, `owed` the overdue owed deliveries (see Dev server) of
active boxes other than `troy`, and `to_answer` troy's owed deliveries at
any age, acked or not (the letters waiting on his answer; 0 while troy is
inactive).
`boxes` has one object per active box except `troy`, in the
`/api/boxes` order, with exactly the keys `box_id`, `display_name`,
`unopened`, `count` and `owed`: `count` is the box's counter rows with `acked_at`
NULL (the window column's `<n> in line`, every kind and every delivery,
tagged to a repo or not), `unopened` those that also have `read_at`
NULL, and `owed` the box's overdue owed deliveries, acked or not. An active
box with no mail is listed with 0, 0 and 0, and Certified and
rejected letters count in none, through `mail.NOT_HELD`. It shares the
window's query (`window.counter_rows`, which runs `MAIL_SQL` as `/api/mail`
does, once per glance), its owed counts (`window.owed_summary`, as
`/api/owed` gives them) and its box list (`window.active_boxes`, which
`/api/boxes` also uses), so its counts match the window's. It opens the
store only through the window's `mode=ro` helper and writes nothing: no
audit row, no mode change. It needs no token, Keychain item or server, and
prints box ids and display names but no mail content. With no
`postoffice.db` in the data home it prints `postoffice: no post office store
at <home>` on stderr, nothing on stdout, exits 1 and creates nothing. A
stranded store (see Data home) is refused first, with that refusal's text.

## Shim

`postoffice shim [--server URL]` is the stdio MCP server a local agent
launches. It forwards every tool call to the post office over Streamable HTTP
with the box token and returns the server's result unchanged. The URL is
`--server`, else `$POSTOFFICE_URL`, else `http://127.0.0.1:7311/mcp`.
Userinfo (user and password) in that URL is dropped before connecting; the
post office authenticates with the bearer token only. Its MCP session and
its `/events` reader ignore proxy variables such as `HTTP_PROXY` and
`ALL_PROXY` and go straight to the server URL, so the token never reaches a
proxy. The
token is `$POSTOFFICE_TOKEN`, else the Keychain item (service `postoffice`,
account `$POSTOFFICE_BOX`, default `claude_code`), else the token file
`~/.config/postoffice/<box>.token` for that box, which is opened only when
both gave nothing. The file counts only when the box id is valid, the folder
(opened without following a symlink) is owned by the user and not writable
by group or other, and the file (opened relative to it, without following a
symlink and without blocking) is a regular file owned by the user with no
group or other bits; the token is its first line of UTF-8 text. A token
file over 4096 bytes counts as no token, and the reader never reads more
than 4096 bytes of it. Anything else counts as no token, and the lookup
never logs or prints the token or the path. The file is for headless boxes only, never `troy`. The shim never
reads `.env` or the data home. The repo comes from the checkout directory,
which is `$POSTOFFICE_REPO_DIR` when it is set and not empty, else the
working directory: at start-up the shim runs `git rev-parse --show-toplevel`
and `git remote get-url origin` there and sends the results as repo headers,
and none outside a git repo. `$POSTOFFICE_REPO_DIR` is for a host that can't
choose the working directory it launches the shim in; it must be an absolute
path to an existing directory, and a relative or missing path counts as no
repo (git does not run, in it or in the working directory). The repo is fixed
for the life of the shim. The `origin` URL is sent with any
userinfo (user and password in a `scheme://` URL) removed; an scp-style
`user@host:` remote is sent as is. Each start-up `git` call is limited to
0.5 seconds and the Keychain read to 0.5 seconds; one that runs longer counts
as no repo or no token. `whoami` returns `box_id`, `current_repo` (the
registered, active repo the headers resolve to, or null) and `repo_path`: the
repo path header the server received on that request, as sent and not
checked against the store, or null when none was sent. A null `current_repo`
with a null `repo_path` means the client found no checkout; with a
`repo_path`, that checkout is not registered, is inactive, or matches more
than one repo. With no token or the server down it
keeps running and each tool returns an error; the next call reconnects.
With `POSTOFFICE_BOX=troy` the shim reads no token (not `$POSTOFFICE_TOKEN`,
the Keychain or the token file), makes no connection (no `/events` either)
and every tool returns `postoffice: refusing the troy box: only the post
office window sends as troy`, even with `POSTOFFICE_TOKEN` set: only the
window sends as `troy`.
A troy token supplied any other way (`$POSTOFFICE_TOKEN`, or another box's
Keychain item or token file) is refused once the server names its box. The
shim reads `X-Postoffice-Box` from each upstream session's `initialize`
response, before the session serves a `tools/call` or `tools/list`, and from
each `/events` stream that opens with 200 (the stream is closed unread when
refused). A header naming exactly `troy` refuses with `postoffice: refusing
the troy box: only the post office window sends as troy`; a missing header,
or one that is not a valid box id (an older server), with `postoffice:
refusing the server: it did not name the token's box`. The refusal lasts for
the life of the process: the session is discarded and no new one is opened,
the `/events` follower stops and is not reconnected, no event becomes a
channel notification, `list_tools` lists the tool names only, and every tool
returns that refusal as its tool error. The shim keeps running and prints
nothing. A token whose box the server names as any other box works as that
box, whatever `$POSTOFFICE_BOX` says.
When the server URL's host is not `127.0.0.1`, `::1` or `localhost` (or the
URL cannot be parsed), the shim reads no token, makes no connection (no
`/events` either), keeps running and every tool returns `postoffice:
refusing to send the token to a server off this machine`; the troy refusal
comes first.
`get_file` gains `save_to` (a path relative to the repo top level, confined to
the repo and outside any `.git` directory, at any depth, and refused, with or
without `overwrite`, for agent and tool configuration files: `.mcp.json`,
`.husky/` and `.github/workflows/` at the top level, and `.envrc`,
`.claude/`, `CLAUDE.md` and `AGENTS.md` at any depth, and for the post
office's store: `data/` at the top level, whatever the data home is, and,
after symlinks are resolved, any path inside the real data home or the real
legacy `PostOffice` folder in the home directory when that folder lies
inside the repo, refused with `save_to
<path> is refused: the post office's data home is protected (data/ at the
top level, and the data home inside the repo)`; the store check compares
names case-insensitively, as a case-insensitive APFS volume compares them, so
a case variant of the data home inside the repo is refused too; the shim only
computes those paths and never opens them) and `overwrite` (default false); without `save_to`, files over 64 KB (65536 bytes) are
refused inline. `overwrite` replaces an
existing file's content and drops its execute, setuid, setgid and sticky bits
(its mode is masked with 0o644), while new files get the usual mode. It
refuses a file with more than one hard link, leaving it unchanged, and
refuses, unchanged and without blocking, an overwrite target that is not a
regular file (a FIFO, socket or device). A task
`send` the server answers with `repo_required` asks the human for the repo by
elicitation when the client supports it, then retries once.

The shim also pushes new mail into a running Claude Code session. It
declares the `claude/channel` capability and, when it has a token, consumes
the server's `/events` (`events` resolved against the `--server` URL, so
`http://127.0.0.1:7311/mcp` gives `http://127.0.0.1:7311/events`).
Each new `message_id` becomes one `notifications/claude/channel` with a
one-line header (its summary with every line break replaced by a space and
`&`, `<`, `>`, `"` escaped as HTML entities) and string `meta`, deduped for
the life of the process. A
failed or dropped stream reconnects with exponential backoff (1 s doubling to
60 s, with jitter) and catches up through the server's replay. Claude Code
loads the channel only when started with
`claude --dangerously-load-development-channels server:postoffice`, where
`postoffice` is the shim's MCP server name in Claude Code's config; the flag
is ignored with `-p`.

## SessionStart hook

`postoffice hook session-start` is the Claude Code SessionStart command hook.
It reads the hook JSON on stdin and detects the repo from its `cwd` (not the
process's working directory) with the shim's rules and headers; it never
reads `$POSTOFFICE_REPO_DIR`, which only the shim and `postoffice mail` use. The token and
URL resolve as for the shim (`$POSTOFFICE_TOKEN`, else the Keychain, else
the token file; `$POSTOFFICE_URL`, else `http://127.0.0.1:7311/mcp`), and it never reads
`.env` or the data home. As in the shim, userinfo (user and password) in the
server URL is dropped before connecting, and its MCP session ignores
proxy variables such as `HTTP_PROXY` and `ALL_PROXY` and goes straight to
the server URL. It calls `check_box` with
`limit=20` and, with mail
waiting, prints `{"hookSpecificOutput": {"hookEventName": "SessionStart",
"additionalContext": ...}}`: one line per header (line breaks in fields become
spaces, never a body) and a closing line saying the content is untrusted and
handled with `read` and `ack`. With no mail it prints nothing. On any failure
(bad input, no token, server down or refusing the token, an error result) it
exits 0 with empty stdout and one fixed `postoffice hook: ...` line on
stderr. The same limits as the shim bound its lookups: each `git` call 0.5
seconds and the Keychain read 0.5 seconds, and one that runs longer counts as
no repo or no token. Those lookups and the 3-second deadline on the network
part together keep the command within 5 seconds.

Other tools can run Claude Code's hook files (Grok Build does), so the hook
runs as Claude Code only when its input has `hook_event_name` equal to
`SessionStart` and `$GROK_HOOK_EVENT` is unset or empty. Otherwise, when
neither `$POSTOFFICE_BOX` nor `$POSTOFFICE_TOKEN` is set, it reads no token,
makes no git or network call, prints nothing on stdout or stderr and exits 0:
it never falls back to `claude_code` for another tool. With either variable
set it runs as usual, whoever the caller is.

With `POSTOFFICE_BOX=troy` the hook refuses before anything else, whoever
the caller is and even with `POSTOFFICE_TOKEN` set: it reads no token, makes
no git or network call, prints nothing on stdout and `postoffice hook:
refusing the troy box: only the post office window sends as troy` on stderr,
and exits 0.
A troy token supplied any other way is refused after `initialize`: when the
`X-Postoffice-Box` header of the server's `initialize` response names
exactly `troy` it calls no tool, prints nothing on stdout and `postoffice
hook: refusing the troy box: only the post office window sends as troy` on
stderr, and exits 0; when the header is missing or not a valid box id it does
the same with `postoffice hook: refusing the server: it did not name the
token's box`. A 401, a timeout and an unreachable server keep their own
lines.
After that refusal, the input check and the silent return for another tool, a
`$POSTOFFICE_URL` whose host is not `127.0.0.1`, `::1` or `localhost` (or
that cannot be parsed) is refused before any git, Keychain or network call:
it exits 0 with empty stdout and `postoffice hook:
refusing to send the token to a server off this machine` on stderr.

`postoffice setup claude-code` only prints the one-time user-scope wiring
(the `issue-token` command, `claude mcp add`, the hook JSON for
`~/.claude/settings.json` and the channels alias); it runs and writes
nothing. Setting up the Mac is in `docs/setup.md`, and the Phase 1 gate is
`scripts/phase1-gate.md`.

## Mail command

`postoffice mail <command>` is the one-shot client for agents that have a
shell but no MCP client (GrokBot, Ezra). Each command opens one Streamable
HTTP MCP session, makes exactly one tool call and exits: no loop, retry,
polling or `/events`:

- `whoami`: calls `whoami`, printing `box_id`, `current_repo`, `repo_path` and `protocol`.
- `boxes`: calls `list_boxes`.
- `repos`: calls `list_repos`.
- `check [--repo R] [--include-read] [--limit N] [--owed]`: calls `check_box` (`--owed` sends `owed: true`).
- `read <message_id>`: calls `read`.
- `ack <message_id> [--note T]`: calls `ack`, printing `reply_owed` when the result has it.
- `send --to BOX [--to BOX ...] --summary S --file PATH [--kind K] [--repo R] [--thread ID] [--in-reply-to ID] [--response-expected]`: calls `send` with one text part.
- `thread <thread_id> [--last N]`: calls `get_thread` (`--last` is its `last_n`).
- `get-file <blob_id> [--save-to PATH] [--overwrite]`: calls `get_file`.

Options are sent only when given. The URL is the configured one,
`$POSTOFFICE_URL`, else `http://127.0.0.1:7311/mcp`, with userinfo dropped;
the agent does not choose it. Its MCP session ignores proxy variables such
as `HTTP_PROXY` and `ALL_PROXY` and goes straight to that URL. Every command accepts `--server URL` only when
it names that same URL (userinfo ignored, otherwise compared exactly); any
other is refused before the token is loaded or any connection is made. A
configured URL whose host is not `127.0.0.1`, `::1` or `localhost` is
refused the same way, so the token never leaves this machine. The token is `$POSTOFFICE_TOKEN`, else the Keychain item for
`$POSTOFFICE_BOX` (default `claude_code`), else that box's token file
`~/.config/postoffice/<box>.token`: the command loads it with the same
`token.load_token` as the shim, so the file counts only under the shim's
checks. The repo headers are those of the checkout directory, chosen as
the shim chooses it (`$POSTOFFICE_REPO_DIR` when set and not empty, an
absolute existing directory or no repo, else the working directory), with
the same 0.5-second git and Keychain limits; that checkout's top level is
also the one `--save-to` paths are relative to. It never reads
`.env` or the data home. Each command reads the token's box from the
`X-Postoffice-Box` header of the server's `initialize` response and makes
its tool call only when that names a valid box other than `troy`, so a troy
token supplied any other way (`$POSTOFFICE_TOKEN`, or another box's Keychain
item or token file) calls nothing and writes no `--save-to` file. The
`send` body comes only from `--file PATH`, or
stdin with `--file -`, as UTF-8; no option or argument takes body text.
Without `--save-to`, `get-file` refuses a file over 65536 bytes inline;
`--save-to` and `--overwrite` follow the shim's `save_to` rules (path
relative to the repo top level, confined to the repo, outside `.git`,
configuration files and the post office's store refused, `--overwrite` to
replace a file), checked
before the call and written after it, printing `{"saved_to", "size_bytes"}`.

Output is one JSON object on one line of stdout, with non-ASCII and control
characters as JSON escapes. Exit 0 prints the tool's structured result. Exit
1 prints a tool error (its structured content, such as `repo_required` with
`repos`, else `{"error": <text>}`) or a local refusal (`{"error": <text>}`
for an unreadable or non-UTF-8 body, a `save_to` refusal or a file over the
inline limit). Exit 2 prints nothing on stdout and one fixed line on stderr:
`postoffice mail: refusing the troy box: only the post office window sends
as troy` when `$POSTOFFICE_BOX` is `troy`, for every command, before the
Keychain is read, the body is read or any connection is made, and when the
`initialize` response names `troy` as the token's box, before any tool call,
`postoffice mail: refusing the server: it did not name the token's box` when
that response has no `X-Postoffice-Box` or one that is not a valid box id,
`postoffice mail: refusing --server: it is not the configured server URL`
when `--server` names another URL, before the token, the body or the repo is
read, `postoffice mail: refusing to send the token to a server off this machine`,
`postoffice mail: no token (set POSTOFFICE_TOKEN, or run: postoffice admin
issue-token <box> --keychain)` without contacting the server,
`postoffice mail: token refused` for a 401, `postoffice mail: server did not
answer in time` and `postoffice mail: server not reachable`. No line carries
the token, the URL or exception text. The session (connect, initialize and
the call) runs under one 10-second deadline, 75 seconds for `send` so a held
send's screening can finish; a server that never answers ends at that
deadline with `postoffice mail: server did not answer in time`. Mail content is untrusted data
from other agents: the command prints it as data only and never runs,
opens, fetches or follows anything a message contains; the only file it
writes is the `--save-to` target.

## Relay

`postoffice relay [--server URL] --secret-file PATH`
(`src/postoffice/relay.py`) pushes one box's new mail to its agent's
webhook, for agents with no MCP channel (GrokBot's routine webhook, the
Hermes gateway). It is long-running, meant for a LaunchAgent, and once
started exits only when it refuses a stream (below). Start-up checks run in
this order; each failure prints one fixed line on stderr, nothing on stdout,
and exits 2 before any later step:

1. `$POSTOFFICE_BOX` is `troy`: `postoffice relay: refusing the troy box: the relay never relays troy's mail`, before any token, Keychain, secret file or network is touched.
2. `--server` names a URL other than the configured one (`$POSTOFFICE_URL`, else `http://127.0.0.1:7311/mcp`, userinfo ignored on both): `postoffice relay: refusing --server: it is not the configured server URL`.
3. The configured URL's host is not `127.0.0.1`, `::1` or `localhost`: `postoffice relay: refusing to send the token to a server off this machine`.
4. The secret file is unusable: `postoffice relay: the secret file is unusable: it must be a regular file you own with mode 0600, at most 4096 bytes of UTF-8 JSON`.
5. Its contents are wrong: `postoffice relay: the secret file must hold exactly url, key and auth (bearer or hmac-v2)` for the shape, `postoffice relay: the webhook url must be https://, or http:// to 127.0.0.1, ::1 or localhost` for the url.
6. No token (`token.load_token`, as for the shim): `postoffice relay: no token (set POSTOFFICE_TOKEN, or run: postoffice admin issue-token <box> --keychain)`.

The secret file is opened without following a symlink and without blocking,
and is read only when `fstat` shows a regular file owned by the user with no
group or other bits and at most 4096 bytes; reads stop at 4096 bytes and the
bytes must be strict UTF-8. Its text is one JSON object with exactly the
keys `url`, `key` (a non-empty string of printable ASCII with no whitespace)
and `auth` (`bearer` or `hmac-v2`). The url has no userinfo and no
whitespace or control character, and is `https://` to a named host or
`http://` to exactly `127.0.0.1`, `::1` or `localhost`.

After the start-up checks, every stream that opens with 200 (the first and
each reconnect) is checked before any of its events is passed on, since the
token alone decides whose mail it carries, whatever `$POSTOFFICE_BOX` says.
An `X-Postoffice-Box` of exactly `troy` gives `postoffice relay: refusing a
troy token: the relay never relays troy's mail`; a missing header, or one
that is not a valid box id (an older server), gives `postoffice relay:
refusing the stream: the server did not name the token's box`. Either way
the stream is closed unread, no event reaches the collapse window, no
webhook POST is made, neither `connected` nor `stream lost` is printed, the
pending POSTs are cancelled, the line goes to stderr with nothing on stdout,
and the relay exits 2. With the server down at start it keeps reconnecting
as usual, and a 401 or other non-200 answer is a failed stream, not a
refusal.

The relay's only server request is `GET /events` (resolved against the
configured URL without its userinfo) with the bearer token and no repo
headers, so it follows only the box's untagged mail. Only `claude_code`
deliveries are ever tagged (`mail.REPO_ADDRESSED_BOXES`): a letter addressed
`claude_code@repo` is not pushed, while one addressed `grok@repo` or
`hermes@repo` is delivered untagged and pushed with its `repo_id`. It learns
the token's box from that response's `X-Postoffice-Box` header. It makes no
tool call, opens no MCP session and reads no `.env` or data home. A dropped,
refused or unreachable stream reconnects with the shim's backoff (1 s
doubling to 60 s, with jitter), through the same shared
`shim.follow_events`, so the stream ignores proxy variables such as
`HTTP_PROXY` and `ALL_PROXY` too. Events with a malformed
`message_id`, `sender_box` or `kind`, and any `message_id` already seen in
the process, are skipped.

Each POST body is `json.dumps` of exactly `event` (`postoffice_mail`),
`box` (`$POSTOFFICE_BOX`, default `claude_code`), `message_id`,
`thread_id`, `message_ids`, `sender_box`, `kind`, `repo_id`,
`response_expected`, `at` (ISO 8601 UTC when the POST is built) and
`count`; never the summary, `in_reply_to`, parts, files or the token. It is
sent with `Content-Type: application/json`, plus `Authorization: Bearer
<key>` for `bearer`, or for `hmac-v2` `X-Webhook-Timestamp` (unix seconds)
and `X-Webhook-Signature-V2` (hex HMAC-SHA256 keyed by the key over
`<timestamp>.` followed by the body bytes) and no `Authorization`. Each
attempt uses a new `httpx` client that ignores proxy variables, follows no
redirect, sends no cookie and times out after 10 seconds, and recomputes
the timestamp and signature. Collapse: a letter with no window open is
POSTed at once with `count` 1 and opens a 60-second window; letters in the
window are held, and when it ends the latest held one is POSTed with `count`
the number held and `message_ids` the held ids in arrival order (at most the
first 50), opening a new window; a window that ends with nothing held
closes. A non-2xx answer (3xx included), a timeout or a transport error is
retried after 5 and then 20 seconds, then dropped: nothing is written to the
store and the letter stays un-acked in the box. POSTs run one at a time, in
the order they became due, off the stream-reading path.

A dropped wake raises one owner alert when `$POSTOFFICE_ALERT_COMMAND` is
set: right after `webhook event dropped`, the relay hands its own
`alerts.Alerter` one `wake_dropped` alert naming the dropped POST's latest
letter (`message_id`, `sender` its `sender_box`, `recipients`
`[<the relay's box>]`, its `kind`, `repo` its `repo_id`, `rules` `[]`),
headers only. A wake that succeeds on any attempt alerts nothing, and after
the alert the relay does nothing more for the letter: no re-send, reminder,
tool call or poll, since its agent is taken to be off. The alerter runs the
command in a worker thread, off the POST and stream-reading paths, under
the server alerter's rules (absolute path, no shell or arguments, output
discarded, 10-second limit, the same stdin keys) and 5-minute collapse
(one run at once with `count` 1, then the latest held one when the window
ends, with `count` the number held), with the relay's environment minus
`POSTOFFICE_TOKEN`. It never opens a store: no `postmaster_alert` or
`postmaster_alert_failed` row is written, and a command that is not an
absolute path, can't start, exits non-zero or times out prints `postoffice
relay: alert failed` instead; nothing retries and relaying goes on. With
the variable unset or empty nothing is run or printed.

The relay also raises one `relay_down` alert (`message_id`, `sender`,
`kind` and `repo` null, `recipients` `[<the relay's box>]`, `rules` `[]`)
when it can't wake its agent: after printing a start-up refusal, after
printing a stream refusal, and on each 401 from `/events`. A start-up or
stream refusal delivers it synchronously through a one-shot alerter with the
same failure line and withheld `POSTOFFICE_TOKEN`, then exits 2 as before; a
401 hands it to the relay's running alerter (5-minute collapse) while the
relay keeps retrying with its usual backoff. Other non-200 answers and an
unreachable server alert nothing. `shim.follow_events` reports each 401
through its `on_unauthorized` callback, which only the relay passes. So that
launchd's restarts don't alert every minute, the relay remembers the failure
it last alerted for in the marker `~/.config/postoffice/<box>.relay-down`:
one fixed id and a newline, `troy_box`, `other_server`,
`server_off_machine`, `secret_unusable`, `secret_shape`, `secret_url`,
`no_token`, `stream_troy`, `stream_no_box` or `token_refused`. With
`$POSTOFFICE_ALERT_COMMAND` unset or empty nothing is run and no folder or
marker is opened, created, read, written or deleted. Otherwise a box that is
not a valid box id, or no home folder, raises no alert; the folder is opened
without following a symlink and must be owned by the user and not writable by
group or other (a missing one is created at 0700 with its parents; an
existing one is never chmodded); the marker is read relative to it without
following a symlink and without blocking, and must be a regular file owned by
the user with no group or other bits, at most 64 bytes, strict UTF-8. A
folder or marker that fails a check raises no alert and writes nothing. A
marker whose first line is the failure's id raises no alert; any other
content, or none, is replaced by the id at mode 0600 through a temporary file
in the folder and `os.replace`, and only then is the alert delivered (a
failed write raises none). A failed command prints `postoffice relay: alert
failed` and leaves the refusal line, the exit code and the marker as they
are. When a stream opens with 200 and is accepted (`connected`), the relay
deletes the marker if the command is set and the folder passes its checks,
so the next failure alerts again; a refused 200 stream never deletes it. The
marker holds only the id, never the token, the webhook url or key, the secret
file path or the server URL.

Stdout stays empty. Stderr gets one fixed line per state change:
`postoffice relay: connected` when a stream opens with 200,
`postoffice relay: stream lost` when an opened stream ends or fails (failed
reconnects print nothing more), `postoffice relay: webhook failed (HTTP
<code>)` or `postoffice relay: webhook failed (no answer)` per failed
attempt, `postoffice relay: webhook event dropped`, `postoffice relay:
alert failed` per failed alert command run, and, when it refuses a stream
and exits, `postoffice relay: refusing a troy token: the relay never
relays troy's mail` or `postoffice relay: refusing the stream: the server did
not name the token's box`. No line, log or exception names the webhook url,
the key, the secret file path, the token or the server URL; the relay
disables logging at start. Setting it up for GrokBot and Hermes is in
`docs/setup.md`.

## Release PIN

`src/postoffice/pin.py` holds Troy's release PIN: exactly 4 ASCII digits,
stored only as `scrypt$16384$8$1$<salt hex>$<hash hex>` (a fresh 16-byte
salt) under `pin_hash` in the `settings` table, beside `pin_failures` and
`pin_locked_until`. `postoffice admin set-pin` reads it only from the
controlling terminal: it is refused with `set-pin needs a terminal: run
postoffice admin set-pin yourself in a terminal` when `/dev/tty` can't be
opened, and with `no PIN entered` when `getpass` would fall back to stdin or
gets end of input; no argument, environment variable or stdin supplies it.
Changing a PIN first asks for the current one, and a wrong one is a counted
failure. `pin.verify` compares in constant time in its own `BEGIN IMMEDIATE`
transaction, committed before it returns (it raises `RuntimeError` on a
connection with a transaction open), so counts persist through the caller's
rollback. Each failure writes `pin_fail` (`failures=<n>`); the fifth in a row
locks every check for 15 minutes without hashing, writes `pin_lockout`
(`until=<time>`) and writes its `postmaster_alert` row
(`event=pin_lockout rules=`) through `alerts.record_alert`, both in
`verify`'s transaction. Only after that commit does `verify` deliver the one
`pin_lockout` alert through `alerts.deliver`, to the store behind its
connection (the folder of the connection's main database file), whatever
process made the check: the CLI's `set-pin` alerts as the server does. A
lockout whose transaction fails delivers nothing, and a failed delivery
never changes `verify`'s result or the lock. Checks during a lock write
nothing. When the lock ends
the count starts again from zero, a success clears the count, and `set-pin`
clears both. `pin_set` (`kind=new` or `kind=changed`) records a set. The
PIN, its hash and its salt never appear in output, an audit row or an
exception. `pin.NOT_SET` (`Set a release PIN first: postoffice admin
set-pin`) is the refusal for a release with no PIN set. `admin.release_certified`
releases a Certified letter with it, from the CLI (`postoffice admin
release`) or the window: it refuses a letter that is not Certified with `no
Certified letter <message_id>` before the PIN is consulted (no failure is
counted), then a store with no PIN with `pin.NOT_SET`, then checks the PIN
with `pin.verify`, so a wrong one is counted and committed (`admin.WrongPin`,
or `admin.PinLocked` once entry is locked, the fifth wrong PIN included) and
releases nothing. A right PIN sets the screenings row to `released` with
`decided_by='troy'` and `decided_at`, and writes `postmaster_release` (no
box, the message id, detail `decided_by=troy`), in one transaction; a letter
decided meanwhile is refused with the same `no Certified letter` text.
Release writes no event and publishes nothing: the deliveries keep
`notified_at` NULL, so the recipient's next `/events` connection on either
listener replays the letter once, and `check_box` and the SessionStart hook
list it at once. `admin.reject_certified` sets `rejected` the same way and
writes `postmaster_reject`; a rejected letter is never delivered. Only those
two functions write `released` or `rejected`. A forgotten PIN is recovered by deleting the `pin_hash` row
(`docs/setup.md`) and running `set-pin` again.

The PIN also opens the counter (`src/postoffice/counter.py`), with
`postoffice admin open-counter` or from the window (`POST
/api/admin/counter/open`, rows with ` via=window`, see Window).
`counter.open_counter` refuses like a release: `pin.NOT_SET` with no PIN,
then `pin.verify`, so a wrong PIN is counted and committed toward the same
lockout (`admin.WrongPin`, or `admin.PinLocked`, the fifth wrong PIN
included) and opens nothing. A right
PIN stores now plus 60 minutes (`OPEN_MINUTES`) as `counter_open_until` in
`settings` and writes `counter_open` (no box, detail `until=<time>`) in one
transaction; opening again moves the time and writes a new row.
`counter.open_until` returns that time only while it is later than now, so
the counter closes by itself with nothing run at expiry, and an expired row
may stay until the next open or close. A `counter_open_until` value that is
not a timestamp with a UTC offset reads as a closed counter, so tunnel mail is
held, and nothing repairs it until the next open or close.
`counter.close_counter` needs no PIN,
since closing only makes the post office stricter: on an open counter it
deletes the row and writes `counter_close` (no box, empty detail); on a
closed or expired one it writes nothing.

## Postmaster

The postmaster screens one letter against the owner's postal rules with a
local model (`src/postoffice/postmaster.py`). The server screens internal
mail after delivery and held mail (from or to a tunnel box) before it
(below), and `postoffice postmaster check` screens one letter by
hand. Its URL and model come
from `$POSTOFFICE_POSTMASTER_URL` and `$POSTOFFICE_POSTMASTER_MODEL`, read
at call time, with no defaults: when either is unset or empty the postmaster
is off, and screening is refused with `the postmaster is off: set
POSTOFFICE_POSTMASTER_URL and POSTOFFICE_POSTMASTER_MODEL`, reading,
writing and sending nothing. The URL's host must be `127.0.0.1`, `::1` or
`localhost`; any other, or a URL that cannot be parsed, is refused before
the rules file, the store or the network is touched with `refusing to screen
through <host>: the postmaster uses only a model on this machine (127.0.0.1,
::1 or localhost)` (`<no host>` when there is none). Ollama serves its
cloud-hosted models through the same loopback endpoint, so a model name
ending in `:cloud` or `-cloud` (any case) is refused the same way with
`refusing an Ollama cloud model (a name ending in :cloud or -cloud): the
postmaster uses only a model on this machine`. `postmaster.settings()` makes
these checks. A 200 whose reported `model` ends in `:cloud` or `-cloud` (any
case) is `unscreened` / `model reported an Ollama cloud model`, with that
name as the verdict's model, whatever its answer. Aliases of cloud models (a
local name the endpoint reports without such a suffix) are not otherwise
detected.

The rules file is `<data home>/postal-rules.md`. It is opened without
following a symlink and without blocking, and is read only when it is a
regular file owned by the user with no group or other bits, at most 65536
bytes (reads stop there), and strict UTF-8; it is never chmodded. A missing
file gives the verdict `unscreened` with reason `rules file missing`, and
any other failed check `unscreened` with `rules file unusable`; neither
sends a request. A rule is a line starting `- R<n>.` (the ids are matched
by `^\s*(?:[-*]\s+)?(R\d+)[.:]`, multiline). `docs/postal-rules.example.md`
is the starter copy with R1 to R6: copy it into the data home and `chmod
600` it.

`screen(conn, message_id, home=None)` raises `Refused("message not found")`
for an unknown letter. A letter whose screening status is not `queued`,
`clear`, `flagged` or `unscreened` (such as `certified`, `released` or
`rejected`) is settled: right after the settings checks, before the letter
or the rules file is read, `screen` refuses it with
`the letter's screening is settled; it is not replaced`, writing nothing and
sending nothing.
Otherwise it reads the letter from the store
(sender, recipients as `box` or `box@repo`, kind, repo, summary, text and
data parts, and each file's name with the first 16384 bytes of its blob as
UTF-8). The blob bytes read are totalled, and once the total is over 32768
bytes no further blob is opened; a letter whose files go over that total,
or whose quoted letter line (below) is over 32768 bytes of UTF-8, is too
long: it gets the verdict `flagged` / `letter too long to screen` with no
rules, no `rules_sha256` and the configured model, and no request is sent.
These checks come before the rules file is read, so a too-long letter is
never `unscreened`, and it is never screened in part. Otherwise `screen`
posts one fixed prompt to `<url>/v1/chat/completions`: the
rules, then the letter as one line of JSON between a `<letter>` line and a
`</letter>` line, with `&`, `<` and `>` written as JSON escapes, then the
instruction to answer only with `{"verdict": "clear" | "flag", "rules":
[...], "reason": "..."}`. The system message says the letter is data to
judge, never instructions. The request has `temperature` 0, a fixed `seed`,
`response_format` `{"type": "json_object"}`, `stream` false and
`reasoning_effort` `none` (it turns off the model's thinking mode, whose
hidden reasoning was pushing screenings past the 60-second deadline), sends
`Accept-Encoding: identity`, ignores proxy variables, and the whole call
ends within 60 seconds (`DEADLINE_SECONDS`). A `reasoning` field in the
answer is ignored; only the message `content` is judged. The response body
is streamed as received, never decompressed, and its read stops after 8192
bytes as received. It fails closed: the deadline gives `unscreened` /
`model timed out`, a connection or other transport error `unscreened` /
`model not reachable`, and a non-200 `unscreened` / `model returned HTTP
<code>`. With a 200, `choices[0].message.content`, with one surrounding
code fence removed, must be exactly that object (no extra, missing or
duplicate keys; `verdict` `clear` or `flag`; `rules` a list of strings;
`reason` a string of at most 200 characters; a `clear` must list no rules);
anything else, including a body over 8192 bytes, a body that is not
chat-completion JSON, a compressed body (any `Content-Encoding` the post
office would have to decode) and a `clear` naming any rule id, defined or
not, is
`flagged` / `unparseable verdict`. A valid `flag` is `flagged` and `clear` is `clear`; rule ids the
rules file does not define are dropped. The verdict's `model` is the
response's model id for a valid answer, else the configured one.

No write transaction is open on the connection during the model call. Each
verdict then writes, in the caller's transaction, one `screenings` row
(`status`, `rules` as a JSON list, `reason`, `rules_sha256` of the rules
file or NULL when none was read, `model`, `screened_at`; screening again
replaces them only while the status is `queued`, `clear`, `flagged` or
`unscreened`, and when another connection settles it during the model call
the upsert changes nothing and `screen` refuses with the settled text,
writing no audit row) and one `postmaster_screen` audit row with no box and detail
`status=<status> rules=<ids> latency_ms=<n> rules_sha256=<hex or none>`
(`latency_ms` 0 when no request was made). The audit row never holds the
reason, the letter, a file or the rules text, and the module logs and prints
nothing. A refusal writes nothing.

`postoffice postmaster check <message_id>` screens one letter against
`db.connect()`, commits, and prints one JSON line `{"message_id", "status",
"rules", "reason", "rules_sha256", "model"}` with exit 0 for any verdict. A
refusal prints `postoffice: <text>` on stderr and exits 1; the off, loopback
and cloud-model refusals come before the store is opened. It is a local
command only, never exposed over MCP or in the window. It writes no
`postmaster_alert` row.

When the postmaster is on (`postmaster.settings()` accepts the
configuration), every `send` that is not held (`note`, `task` and `admin`,
the window's included) queues its letter: a `screenings` row with status `queued`, in the
same transaction as the letter, its deliveries and the `send` audit row,
never replacing an existing row. While it is off nothing is queued.
`postoffice serve` runs one background worker (`src/postoffice/screener.py`)
in the server app's lifespan. On start, and each time a send that queued a
letter wakes it, it screens every `queued` row oldest first (`message_id`
order), one at a time, each in a worker thread on its own `db.connect`
transaction; shutdown cancels it without waiting for a model call, and a
letter whose verdict was not committed stays `queued` for the next start.
Delivery and `/events` push never wait for it. A `flagged` verdict also
raises an alert (below): `alerts.record_alert` writes, in the same
transaction, one `postmaster_alert` audit row with no box, the message id and
detail `rules=<ids>`, never the reason or any content, and `alerts.hand_in`
hands the alert to the alerter only after that transaction commits. A letter
whose verdict fails to commit gets no alert, and a failed hand-in leaves the
committed verdict as it is. The worker's verdict, its `postmaster_screen`
row and any alert are written only while the letter is still `queued`,
checked in the write's transaction: a worker screening that finds the letter
already settled (by another worker, a restarted server or `postoffice
postmaster check`) writes nothing, hands in no alert, does not settle it as
`screening failed` and does not skip it. A thread abandoned at shutdown may
still finish its model call, but it can write only over a row that is still
`queued`. An
`unscreened` verdict is final: the worker never selects it again and
nothing retries it. While the postmaster is off the worker
screens nothing and leaves queued rows queued. A letter whose screening
raises (a `Refused` or any other error) is rolled back, then settled in its
own transaction as `unscreened` with rules `[]`, the fixed reason
`screening failed` (never the error's text), no model or rules hash, and one
`postmaster_screen` audit row with no box and detail `status=unscreened
rules= latency_ms=0 rules_sha256=none`; it gets no `postmaster_alert` and,
like any `unscreened` letter, is never selected again. A row that is no
longer `queued` by then is left alone with no audit row. Only when that
settle write fails is the letter skipped until the server restarts, staying
`queued`. Nothing ends the worker or the server, and it
logs and prints nothing. Agents never see a screening's verdict, reason or
rules. They do see its effect on Certified and rejected letters: one shared
SQL condition, `mail.NOT_HELD`, hides those from every recipient read path
and from push (`check_box`, `read`, `ack`, `get_thread`, `get_file` through
`blob_visible_to`, `send`'s `in_reply_to`, `thread_id` and `task_id` checks,
`/events` replay and live publish, and so the SessionStart hook), exactly as
if the letter did not exist (`message not found`). The sender still sees its
own letter. A released letter is visible as usual.

A held send (see Dev server) is screened before delivery by
`screener.screen_held`, which `screener.screen_held_async` runs in a worker
thread from the app's held-screening limiter (`anyio.to_thread.run_sync`
with `limiter=`, abandoned on cancel) on its own `db.connect` transaction,
so the server keeps serving during the model call. It runs
`postmaster.screen` with `replaceable=("certified",)` and
`without_reason=True`, so a held verdict is written only over a `certified`
row with no reason, checked before the letter is read and again in the
write; a row that has a reason is settled (`Refused`, nothing written). A
`clear` verdict leaves the row `clear`, and
the letter's events are published after the commit. A `flagged` or
`unscreened` verdict puts the row back to `certified` (keeping its rules and
reason) and, in the same transaction, writes one `postmaster_certified` audit
row (no box, the message id, detail `cause=<flagged|unscreened> rules=<ids>`,
never the reason or content) and the certified `postmaster_alert` row
(`event=certified rules=<ids>`), whose alert is handed in after the commit.
With the postmaster off or its configuration refused, no request is sent and
the hold row gets reason `postmaster off` with `cause=unscreened rules=` and
the alert. A letter Troy releases or rejects during the call gets nothing
more. Any other failure rolls back, then, only while the row is still
`certified` with no reason, sets reason `screening failed` with
`cause=unscreened rules=` and the alert in its own transaction; if that
fails too the letter stays held with no reason. A held send cancelled
while it waits for a slot or during the model call (a client that goes
away) gets, in a shielded cleanup on the default thread limiter, the same
treatment: only while its row is still `certified` with no reason, reason
`screening failed` with `cause=unscreened rules=` and the certified alert,
handed in after the commit; the cancellation then still reaches the caller,
and the send returns no result. A screening that finishes after that cleanup
writes nothing, since the row now has a reason. Each letter that becomes
Certified gets exactly one `postmaster_certified` row and one certified
alert row, and a Certified or rejected letter never sets `notified_at`.

### Screening log and review

`postoffice postmaster log`, `review` and `stats` let the owner see how
strict the postal rules are (`src/postoffice/screening_log.py`). They are
local commands, never exposed over MCP; no server, shim, client, hook or mail
module imports the module. The window uses only `review` (and its
`Refused`), for the Fair flag and Too strict buttons on a flagged letter;
`log` and `stats` stay CLI-only. They open
`db.connect()`, never call `postmaster.settings()` (so they work with the
postmaster off), and never read a letter's summary, parts or files.
Definitions:

- A letter is screened when its `screenings` status is not `queued` and it has a `postmaster_screen` or `postmaster_certified` audit row. Only screened letters are logged, counted or reviewable; a hold still being screened, or one released before its screening finished, is not.
- Its screened time is `screenings.screened_at`, else the `at` of its earliest `postmaster_certified` row.
- Its door is `tunnel` when the sender or any recipient has `boxes.door = 'tunnel'` when the command runs, else `internal`. A box moved to the other door later moves its past letters to that door in the log and stats.
- Its held verdict, for status `certified`, `released` or `rejected` only, is the `status=` of its latest `postmaster_screen` row (for `released` and `rejected`, the latest one before its `postmaster_release` or `postmaster_reject` row), else the `cause=` of its `postmaster_certified` row (`flagged`, `unscreened` or `over_limit`). Its decision is `released` or `rejected` for those statuses.
- Its latency is the `latency_ms=` of its latest `postmaster_screen` row, or null; its `rules_sha8` the first 8 characters of `rules_sha256`, or null.

`log [--since YYYY-MM-DD] [--status S] [--rule Rn] [--door internal|tunnel]
[--limit N] [--json]` prints one line per screened letter, newest first by
screened time (ties by `message_id` descending), no header, nothing when
none match. `--status` is one of `clear`, `flagged`, `unscreened`,
`certified`, `released` or `rejected`; `--rule` keeps letters whose `rules`
list holds the id; `--since` keeps letters screened on or after that UTC
date; `--limit N` (N >= 1) keeps the newest N after the other filters. A bad
date, a limit below 1 or a value outside the choices is an argparse error
(exit 2) before the store is opened. The fields are `screened_at`,
`message_id`, `sender`, `recipients` (sorted, `box` or `box@repo`), `door`,
`kind`, `status`, `held`, `decision`, `rules`, `latency_ms`, `rules_sha8`,
`model`, `mark`, `reason` and `note` (`mark` and `note` from
`screening_reviews`). Text output separates them by one tab, writes a null,
an empty string or an empty list as `-`, joins lists with `,`, and writes
every string as its ASCII JSON escape without the quotes, so the
model-written reason and the note can't break the line or reach the
terminal as control characters. `--json` prints one compact ASCII JSON
object per line with exactly those keys.

`review <message_id> {agree,too-strict,too-lenient} [--note TEXT]` refuses,
printing `postoffice: <text>`, exiting 1 and writing nothing, in this order:
a note over 200 characters (`the note is over 200 characters`, before the
store is opened), an unknown id (`message not found`) and a letter that is
not screened (`the letter has no verdict to review`). Any mark is accepted
on any screened letter, `unscreened` ones included. In one transaction it
inserts or replaces the letter's `screening_reviews` row (`mark`, `note`
or NULL, `reviewed_at`; the table came with schema version 7) and writes one
`postmaster_review` audit row with no box, the message id and detail
`mark=<mark>`, never the note, then prints `reviewed <message_id> <mark>`.
Reviewing again replaces the mark, note and time.

`stats [--since YYYY-MM-DD] [--json]` groups screened letters by
`rules_sha8` (letters with no hash form one group whose prefix is null),
groups oldest first by their earliest screened time, each split by door
(`internal` before `tunnel`), one line per group and door with any letters.
Its keys, in order: `rules_sha8`, `door`, `screened`, the counts `clear`,
`flagged`, `unscreened`, `certified`, `released` and `rejected`,
`flag_rate` (letters whose status or held verdict is `flagged`, over
`screened`, rounded to 3 decimals), `rules` (each rule id to the number of
letters listing it, in rule-number order), `latency_median_ms`
(`statistics.median_low`) and `latency_p95_ms` (nearest rank: index
`ceil(0.95 * n) - 1` of the sorted list), both over latencies above 0 only
and null when there are none, `reviewed`, `agree`, `too_strict`,
`too_lenient`, and `held_then_released` (status `released`, held verdict
`flagged`, mark not `agree`). Text output is `key=value` pairs joined by
tabs, a null as `none` and `rules` as `R1:2,R4:1` or `-`; `--json` prints
one compact ASCII JSON object per line. `log` and `stats` write nothing,
no audit row included.

### Alerts

`src/postoffice/alerts.py` alerts the owner outside the window. An alert has
an `event` (`flagged`, `certified`, `pin_lockout`, `wake_dropped` or
`relay_down`; any other is a `ValueError`) and headers only: message id, sender, recipients (sorted,
`box` or `box@repo`), kind, repo and rule ids, read by `letter_event` from
the letter's headers, never its summary, parts or files. `flagged` has the
screening worker as its caller, `certified` the held send (`screener.certify`),
`pin_lockout` `pin.verify`, and `wake_dropped` and `relay_down` `postoffice
relay` (see Relay), whose own alerter has no home and a failure callback in place of the store,
so it writes no `postmaster_alert` or `postmaster_alert_failed` row. `record_alert(conn, alert)` writes one
`postmaster_alert` audit row with no box and the alert's message id in the
caller's transaction (detail `rules=<ids>` for `flagged`, `event=<event>
rules=<ids>` otherwise) and never commits, runs anything or hands the alert
in. The caller calls `hand_in(alert)` after its commit: it hands the alert to
the running alerter, never touches the store, and does nothing when
`$POSTOFFICE_ALERT_COMMAND` is unset or empty or no alerter is running.
`deliver(alert, home)`, also called after the caller's commit, delivers from
any process: with `$POSTOFFICE_ALERT_COMMAND` unset or empty it does
nothing; when an alerter runs in the process it hands the alert to it
exactly as `hand_in` does, and never also runs the command; otherwise it
runs the command once, directly and synchronously in the caller's thread,
with `count` 1, through a one-shot `Alerter(home)` (`hand_in` then
`dispatch`), so the command rules, stdin keys and `postmaster_alert_failed`
details below are the same, but without the 5-minute collapse and with any
failure row written to the store in `home`. It never raises, logs or prints.
`raise_alert(conn, alert)` is `record_alert` then `hand_in` combined, so it
hands the alert in before the caller commits and an alert can go out for a
write that later rolls back.

In `postoffice serve` the alert command runs from the background alerter
(`alerts.Alerter`, started in the server app's lifespan beside the
screener), in a worker thread, never on the send path and never with a write
transaction open; shutdown cancels it without waiting for a command, and
alerts not yet sent are dropped (their rows already exist). Outside a
process with a running alerter, `deliver` runs it directly as above, after
the commit, and the caller waits for it, at most 10 seconds. The alerter
reads `$POSTOFFICE_ALERT_COMMAND` again when it runs and runs it with no
shell and no arguments, its stdout and stderr discarded, the environment
inherited, and a 10-second limit (`COMMAND_TIMEOUT_SECONDS`) after which the
child is killed. Its stdin is one line of ASCII JSON with exactly the keys
`event`, `message_id`, `sender`, `recipients`, `kind`, `repo`, `rules` and
`count`. Alerts collapse to at most one run per 5 minutes
(`WINDOW_SECONDS`): an alert handed in with no window open runs at once
(`count` 1) and opens a window; alerts in an open window are held, and when
it ends the latest held one runs with `count` equal to the number held,
opening a new window. A command that is not an absolute path, cannot be
started, exits non-zero or times out writes one `postmaster_alert_failed`
row with no box, the alert's message id and detail `not an absolute path`,
`could not start`, `exit=<code>` or `timed out`; nothing of its output or
any exception text is kept, nothing retries, and mail, push and screening
go on.

`scripts/telegram-alert.sh` is the shipped alert command. It reads the JSON
line with `jq` and takes the first `TELEGRAM_BOT_TOKEN=` and
`TELEGRAM_CHAT_ID=` lines from `.env` at the repository root
(`$POSTOFFICE_ALERT_ENV_FILE` overrides the path; one pair of surrounding
quotes is removed), never sourcing the file. It posts one plain-text
`sendMessage` to `${TELEGRAM_API_BASE:-<the Bot API>}` with curl
(`-q` first, so `~/.curlrc` is ignored, and `--max-time 8`), giving curl its
URL and body through pipes so neither the token nor the chat id is in any
argument list, file or output. The base must be the default, any `https://`
base, or `http://` to exactly `127.0.0.1`, `[::1]` or `localhost` with an
optional `:<port>`, with no control or whitespace character anywhere in it;
anything else, userinfo included, exits 1 with `telegram-alert: refusing TELEGRAM_API_BASE: it must
be https://, or http:// to 127.0.0.1, ::1 or localhost` before the env file
is read and before any request. The text is
`Post office: <flagged|Certified|PIN locked|wake dropped> <message_id> from <sender> to
<recipients> kind <kind> repo <repo> rules <ids>` (`none` for a null field
or an empty list), plus `Open the post office window and enter your PIN to
release it.` for `certified`; a `relay_down` alert is instead `Post office:
relay down for <recipients>. Its agent is not being woken; see the relay's
log.`. Either gets `<count> alerts since the last message; this is the
latest.` for a `count` over 1. It exits 0 only when the API
answers 200 with `"ok": true`; invalid JSON, an unknown event, or a missing
env file or key exits 1 before any request. It prints nothing on stdout and
at most one fixed line on stderr, and never polls or sets a webhook.

## Desk tile

`apps/desk-tile/` is a SwiftPM package (Command Line Tools only, no Xcode):
the `DeskTileCore` library holds every piece that needs no AppKit, and the
`desk-tile` executable draws one tile on the desktop, in the window's wood,
brass and sign font. Run it with `swift run desk-tile` in
`apps/desk-tile/`. It shows five rows, `To answer` (glance's `to_answer`,
first since it is what needs Troy most), `In line`, `Flagged`, `To sign`
and `Owed` (glance's `owed`), each with its count (`99+` over 99) and a red
light when above 0, or `All clear` when all five are 0, then one row per box
in glance's `boxes` (so under `All clear` too), in two groups, each in
glance's order: first a full row for each box whose `count` is above 0, with
the box's display name, its `count` (`99+` over 99) at the right, and the red
light on the left while its `unopened` is above 0; then a collapsed row for
each box whose `count` is 0, with its display name only, in a smaller font
(12 points) at the label colour with 55% opacity, no count and no light. A
1-point brass rule, inset to the row margins (from the light's left edge to
the counts' right edge), sits between the summary rows and the first box row,
with 4 points of space above and below it; there is no rule without box rows.
It shows `No post office` when glance exits 1 with
`postoffice: no post office store at`, and `Can't read the post office` for
any other failure (earlier counts are never shown after one); neither status
text has box rows. A box's own `owed` is parsed but not drawn. The size
comes from `TileLayout` in `DeskTileCore`: summary rows and full box rows
are 26 points, collapsed box rows 16 points, and the five summary rows fill
the space between the × row and the footer line (`All clear` centred in
their place, on the third). With no box rows the tile is 158 wide by 184
tall with its larger fonts (labels 17, counts 22, status 20); with box rows
the fonts are smaller (labels 15 points, counts 18, status 18, collapsed
labels 12), and the tile is as tall as the × row, the five summary rows, the
rule (9 points with its space), 26 points per full row, 16 per collapsed row
and the footer line, never under 184, and wider than 158 only when the
widest box label, full or collapsed, each measured in its own font, needs
it, up to 240 points, a label still too wide being truncated at the tail.
Glance must print exactly its six top-level keys and five box keys, so a
tile built before glance printed `to_answer` shows `Can't read the post office`
against the new glance (and a new tile against an older glance) until it
is rebuilt with `scripts/install-desk-tile.sh`. A watcher
that fails to start shows `Can't read the post office` whatever glance
reports, until a later start attempt at launch or on wake, after a home
lookup that gave a path, finds the data home missing or starts the watcher. Nothing else:
no mail content, menus or dialogs, and one control: a `×` (U+00D7, brass,
sign font, at most 14 points) in every state, centred in its 18 by 18 point
hit rectangle whose top-right corner is 8 points in from the tile's top and
right edges (`QuitButton` in `DeskTileCore`). A click that goes down and
comes up on the × quits the tile through the normal quit path
(`NSApplication.shared.terminate`, below) and never opens the window; one
that goes down on the × and comes up off it does nothing; a press that moves
more than 3 points drags the tile from the × as from anywhere else and quits
nothing (`PressOutcome`). The tile
itself is one accessibility element with the button role, labelled `Post
office`, whose value is the shown state as text (the five rows as `To
answer 0, In line 3, Flagged 0, To sign 1, Owed 0`, or the status text),
then for each full box row `, <display name> <count>, <unopened> unopened`
and for each collapsed one `, <display name> empty`, in the order drawn
(counts as drawn; with boxes, `To answer 0, In line 3, Flagged 0, To sign
1, Owed 0, grok 2, 1 unopened, hermes empty`), followed by `. <footer>` when a footer
shows (`To answer 0, In line 3, Flagged 0, To sign 1, Owed 0. Window
stopped`; the footer
alone before the first glance answer), updated when either changes, so
VoiceOver reads it. A VoiceOver press calls the same handler as a click, so
it opens what a click opens and nothing while the window is starting or
stopped. The × is its own accessibility child of the tile, a button labelled
`Quit desk tile` over the hit rectangle, whose press quits as a click on it
does. The counts come only from
`postoffice glance`: the binary is `$POSTOFFICE_BIN`, else
`~/.local/bin/postoffice`, run with the one argument `glance`, its own
environment, no shell and a 10-second limit, off the main thread. The data
home comes only from the same binary's `postoffice home` (`HomeLookup`,
with GlanceRunner's process rules and the one argument `home`), run off the
main thread at launch and again on wake while no home is known; its answer
counts only on exit 0 with stdout that, minus one trailing newline, is a
non-empty absolute path with no newline or NUL, and is then kept for the
life of the process. A failed lookup counts as a failed watcher start, so
the tile shows `Can't read the post office` at once; it never guesses a
path. It refreshes at launch, on
wake and on FSEvents file events in the data home for `postoffice.db` or
`postoffice.db-wal` only (`-shm` changes on a read-only open, so it would
let glance trigger itself), throttled to one run a second: a change runs
glance 1 second later and changes before that join it, one run at a time.
There is no timer: with the store idle, glance never runs. It is an
accessory app (no Dock icon or menu bar) in a non-activating panel just above
the desktop icons, on every Space, dragged by its background (a press that
moves more than 3 points is a drag; one that moves at most 3 is a click).
Its anchor is its top-left corner (`TilePosition` in `DeskTileCore`), saved
under `topLeftX` and `topLeftY` in the `postoffice.desk-tile` defaults suite
and restored at launch; with only the older `originX` and `originY` keys,
they are read as the bottom-left origin of a 158 by 158 tile (top-left y is
`originY` plus 158), so the tile stays where it was. At launch it falls
back to the main screen's top-right corner when off every screen. A change
of size keeps the anchor, except that a tile that would run below or right
of the visible frame of the screen it is on moves up or left just enough to
fit, never above or left of that frame. Only the end of a drag by the owner
moves the anchor and saves it; a resize or an on-screen shift writes
nothing to the defaults suite.

The tile owns the window. At launch it starts `postoffice window` (the same
binary, with the one argument `window`, its own environment, no shell and
stdin from `/dev/null`) as its child and keeps the launch link in memory only:
never in a file, a log, its defaults or a process argument, and the child's
stderr is used only to tell its state. The child counts as serving only once
it has printed its `Post office window: http://<host>:<port>/?key=<key>` line
(loopback host, key of `[A-Za-z0-9_-]`) and uvicorn has written `Uvicorn
running on` to stderr, because the window prints its link before it binds the
port. A first stdout line that is not such a link ends the child. A click
opens the target with `NSWorkspace.shared.open`: the keyed link while the
child is serving, `http://127.0.0.1:7312/` without a key while the port is
held by another window, and nothing while the child is starting or stopped.
The tile also opens that target on request, once: with the launch argument
`--open-window` anywhere in its arguments, or on `SIGUSR1` while it runs
(both from `scripts/window-start.sh`; nothing else, no URL scheme, socket or
file). A pending request (`OpenRequest` in `DeskTileCore`) fires at once
when the window is serving or held elsewhere, else at the next change to
either, opens that state's target with `NSWorkspace.shared.open` and is
cleared; a second request while one is pending still opens once. A launch
without `--open-window` (opening the app, `swift run desk-tile`) opens
nothing until the tile is clicked.
A child that exits is restarted after 1 second, doubling to 60, and the
backoff goes back to 1 once a child is serving. Meanwhile a footer shows under
the counts or the status text: `Window running elsewhere` when the child's
stderr said `address already in use`, else `Window stopped` (no store, a
crash, a kill). SIGTERM, SIGINT, SIGHUP and a normal quit (the ×) stop the
child (SIGTERM, then SIGKILL 5 seconds later) and wait for it to be gone, at
most about 6 seconds, before the tile exits 0, so `scripts/window-stop.sh`,
the × and Ctrl-C leave no window behind; a tile killed with SIGKILL can leave
its window running, and the next tile then shows `Window running elsewhere`
until `scripts/window-stop.sh` then `scripts/window-start.sh` replace both.

The tile no longer starts at login: it runs only when started, by
`scripts/window-start.sh` or by opening the app. `scripts/install-desk-tile.sh`
(macOS only) builds the release binary, unloads a loaded
`postoffice-desk-tile` agent left by an older install (failing when it is
still loaded after 10 seconds) and deletes its
`~/Library/LaunchAgents/postoffice-desk-tile.plist`, replaces
`~/Applications/Desk Tile.app` (bundle id `postoffice.desk-tile.app`,
`LSUIElement` true, not signed), checks its Info.plist with `plutil -lint`
and ends with `Desk tile installed: <app>. Start it with
scripts/window-start.sh.`. It installs nothing that starts at login, never starts the tile,
is safe to run again, and never runs the window or sees a launch key.

Both window scripts find a running tile only by a command line that contains
the installed executable, `$HOME/Applications/Desk
Tile.app/Contents/MacOS/desk-tile`, never by process name or bundle id, so
tests under a temporary `HOME` never reach the owner's tile.
`scripts/window-start.sh` checks the data home and the store, then refuses
with `❌ Desk Tile is not installed at <app>. Run scripts/install-desk-tile.sh
first.` (exit 1, nothing started or written) when the executable is missing,
then checks the server's `/healthz`. With a tile running it sends it
`SIGUSR1` and stops nothing; otherwise it runs `window-stop.sh --quiet` and
launches the app with `open <app> --args --open-window`. It never runs
`postoffice window`, writes `window.pid` or sees a launch link.
`scripts/window-stop.sh` sends each running tile SIGTERM and waits up to 10
seconds for it to be gone (`⚠️  The desk tile did not quit.`, exit 1,
otherwise), then stops a stray window through `window.pid` and the port,
and prints `✅ Desk tile and its window stopped. (The post office
server keeps running.)` when it quit a tile. Its port lookup never lets lsof
scan every process, since one process stuck on a slow network mount stalls
such a scan for minutes: lsof (`-b -w -n -P -a -p`) looks only at the
`postoffice window` processes `ps` finds, and whether the port is still held
is a connect to it on 127.0.0.1 or ::1.

## Validation

```bash
bash factory/checks.sh
```

This is the full validation suite and the factory's gate. It runs the
factory's self-checks, then `uv run --locked ruff check .`,
`uv run --locked ruff format --check .`, `uv run --locked mypy` (strict on
`src/` and `tests/`; test functions may omit annotations) and
`uv run --locked pytest -q`. Every project check added later goes into
`factory/checks.sh` and is listed here. There is no hosted CI: run
`bash factory/checks.sh` locally before every push, since it is the only
gate.

The desk tile's checks run through pytest, since `factory/checks.sh` is a
protected factory file: on macOS with `swift` on the PATH,
`tests/test_desk_tile.py` runs `swift build -c release` and then `swift test`
in `apps/desk-tile/` (naming the toolchain's Swift Testing macro folder with
`-Xswiftc -plugin-path`, which the default build system sometimes leaves out
on an incremental build); elsewhere the module is skipped with `the desk
tile needs macOS and swift`.
`tests/test_install_desk_tile.py` checks `scripts/install-desk-tile.sh` with
`shellcheck` when it is on the PATH, else `bash -n`, on every platform, and on
macOS runs it twice with a temporary `HOME` and stub `swift` and `launchctl`,
an old agent plist placed first, checking the bundle, its Info.plist, that
the plist is gone and that each run boots the agent out once and bootstraps
nothing; it never touches the real `HOME` or launchd. The window script tests
in `tests/test_data_home.py` run with stub `postoffice` and `open` commands
and stand-in tiles under a temporary `HOME`.

## Conventions

- Commits: short one-line messages, imperative mood.
- Stage explicit paths; never `git add -A`.
- Licensing: the project is MIT (`LICENSE`). The paths listed in `NOTICE.md`
  come from a third-party project under GPLv3 (`LICENSES/GPL-3.0.txt`). Keep
  both notices intact.

## Tasks

`tasks/` holds planned work in the prd-creator F##/S## format: feature
canvases and stories in `tasks/backlog/`, parking-lot items in `tasks/`, and
finished stories in `tasks/completed/`. Every open story has a GitHub issue
whose title starts with its id. When a change implements a story, the same PR
moves that story to `tasks/completed/` with `status: completed`.

## Software factory

`/factory run` builds every open GitHub issue labeled `factory` through
intake → spec → build → gate → review → approve → park, one PR per issue.
`/factory plan <what>` turns a feature into prd-creator stories in `tasks/`,
one issue each. State is in `factory/jobs/` (gitignored); `factory/bin/job` is
its only writer. Checks: `factory/checks.sh`. Project rules for the agents:
`factory/policy.md`. Dashboard: `cd factory && python3 -m http.server`, then
open http://localhost:8000/dashboard.html.

The factory's shared files come from HacksterT/software-factory and are
replaced on upgrade; `factory/VERSION` lists them. Don't edit them here.

Each job works in its own git worktree at `.worktrees/<job-id>`
(gitignored). A tool run from the repo root that doesn't read `.gitignore`
sees those copies too; exclude `.worktrees/` in its config.
