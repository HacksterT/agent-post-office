"""The postoffice command line: `admin ...`, `serve`, `window`, `glance`, `home`, `shim`, `hook`, `setup`, `mail`, `postmaster`, `relay`.

Admin commands exist only here, never as MCP tools. Each successful command
writes one audit row in the same transaction as its change; a refused command
changes nothing and writes no row, except that `set-pin`'s wrong current PIN
and `release`'s and `open-counter`'s wrong PIN still commit their `pin_fail`
count.
"""

import argparse
import getpass
import json
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import warnings
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn

from postoffice import (
    admin,
    audit,
    auth,
    client,
    config,
    counter,
    db,
    glance,
    hook,
    pin,
    postmaster,
    relay,
    screening_log,
    server,
    shim,
    window,
)

PREFIX_LEN = auth.MIN_PREFIX_LEN
LOOPBACK_HOSTS = client.LOOPBACK_HOSTS
SHIM_EPILOG = """\
channel push:
  The shim pushes new mail headers into a running Claude Code session as
  channel events. Claude Code loads the channel only when started with

    claude --dangerously-load-development-channels server:postoffice

  where postoffice is the shim's MCP server name in Claude Code's config.
  The flag is ignored with -p.
"""
CLAUDE_CODE_SETUP = """\
One-time wiring of Claude Code for every repo. Nothing here has been run or
written; run each step yourself.

1. Issue the claude_code token. The Keychain copy is what the shim and the
   hook read; the git-ignored .env in your checkout is your record of it.

postoffice admin issue-token claude_code --keychain --env-file <checkout>/.env

2. Add the shim as a user-scope MCP server named postoffice.

claude mcp add --scope user postoffice -- postoffice shim

3. Merge this into ~/.claude/settings.json to list waiting mail at session start.

{
  "hooks": {
    "SessionStart": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "postoffice hook session-start"
          }
        ]
      }
    ]
  }
}

4. Add this alias to your shell profile to start Claude Code with channel push.

alias claude-po='claude --dangerously-load-development-channels server:postoffice'
"""


Refused = admin.Refused
env_key = admin.env_key
write_keychain = admin.write_keychain
write_env_file = admin.write_env_file
prepare_token_dir = admin.prepare_token_dir
write_token_file = admin.write_token_file


def check_env_file(path: Path) -> None:
    """Refuse an env file inside a git work tree that git doesn't ignore.

    A tracked file is never ignored, so a token can't land in one. Only the
    plain "not a git repository (or any of the parent directories)" rev-parse
    failure is allowed. Any other failure is refused, since git can't then say
    whether the file is ignored: for example a `safe.directory` ownership
    refusal, or the "(or any parent up to mount point ...)" form, where git
    stopped at a filesystem boundary and a repository may exist above it. Git
    runs with `LC_ALL=C` so its message is untranslated.
    """
    parent = path.parent
    if not parent.is_dir():
        raise Refused(f"no such directory: {parent}")
    try:
        inside = subprocess.run(
            ["git", "-C", str(parent), "rev-parse", "--is-inside-work-tree"],
            capture_output=True,
            text=True,
            check=False,
            env={**os.environ, "LC_ALL": "C"},
        )
        if inside.returncode != 0:
            if inside.stderr.startswith(
                "fatal: not a git repository (or any of the parent directories)"
            ):
                return
            raise Refused(
                f"cannot tell whether git ignores {path}: git rev-parse failed"
            )
        if inside.stdout.strip() != "true":
            return
        ignored = subprocess.run(
            ["git", "-C", str(parent), "check-ignore", "-q", str(path)],
            capture_output=True,
            check=False,
        )
    except OSError as exc:
        raise Refused(f"cannot run git to check {path}: {exc.strerror}") from exc
    if ignored.returncode != 0:
        raise Refused(f"{path} is in a git work tree and not ignored by git")


def issue_token(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    box_id: str = args.box
    auth.check_box(conn, box_id)
    env_path = Path(args.env_file).resolve() if args.env_file else None
    if env_path is not None:
        check_env_file(env_path)
    if not args.keychain and env_path is None and not args.token_file:
        token = auth.issue_token(conn, box_id, args.label)
        prefix = auth.hash_token(token)[:PREFIX_LEN]
        audit.record(
            conn,
            None,
            "admin_issue_token",
            detail=f"box={box_id} label={args.label or ''} hash={prefix}",
        )
        print(token)
        print(
            "postoffice: this token is not shown again; store it now", file=sys.stderr
        )
        return 0

    issued = admin.issue_token(
        conn,
        box_id,
        args.label,
        keychain=args.keychain,
        env_path=env_path,
        token_file=args.token_file,
    )
    prefix = issued.hash_prefix
    detail = f"box={box_id} label={args.label or ''} hash={prefix}"
    if issued.failure is not None:
        audit.record(
            conn, None, "admin_issue_token", detail=f"{detail} failed; revoked"
        )
        print(
            f"postoffice: {issued.failure}; credential {prefix} revoked",
            file=sys.stderr,
        )
        return 1

    audit.record(conn, None, "admin_issue_token", detail=detail)
    if args.keychain:
        print(f"token for {box_id} stored in the Keychain (service postoffice)")
    if env_path is not None:
        print(f"token for {box_id} written to {env_path}")
    if issued.token_path is not None:
        print(f"token for {box_id} written to {issued.token_path}")
        if issued.replaced_file:
            print(
                f"postoffice: {issued.token_path} held an earlier token, which is"
                " still live; find it with postoffice admin tokens and revoke it"
                " with postoffice admin revoke <hash-prefix>",
                file=sys.stderr,
            )
    if box_id == window.SENDER and args.keychain and issued.earlier_live:
        print(
            "postoffice: an earlier troy credential is still live; find it with"
            " postoffice admin tokens and revoke it with postoffice admin revoke"
            " <hash-prefix>",
            file=sys.stderr,
        )
    return 0


def revoke(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    box_id, prefix = auth.revoke(conn, args.hash_prefix)
    audit.record(conn, None, "admin_revoke", detail=f"box={box_id} hash={prefix}")
    print(f"revoked credential {prefix} of box {box_id}")
    return 0


def tokens(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    rows = admin.list_tokens(conn)
    audit.record(conn, None, "admin_tokens", detail=f"count={len(rows)}")
    for row in rows:
        status = f"revoked {row.revoked_at}" if row.revoked_at else "live"
        print(
            f"{row.box_id}\t{row.label or ''}\t{row.hash_prefix}"
            f"\t{row.created_at}\t{status}"
        )
    return 0


def add_box(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    box_id: str = args.box_id
    admin.add_box(conn, box_id, args.name)
    audit.record(conn, None, "admin_add_box", detail=f"box={box_id}")
    print(f"added box {box_id}")
    return 0


def add_repo(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    """Register a repo; without an id, derive it and the remote from the path."""
    repo_id: str | None = args.repo_id
    remote: str | None = args.remote
    if repo_id is None:
        if not os.path.isabs(args.path):
            raise Refused(f"repo path must be absolute: {args.path}")
        repo_id = admin.derive_repo_id(os.path.basename(os.path.normpath(args.path)))
        if remote is None:
            remote = admin.origin_remote(args.path)
    path = admin.add_repo(conn, repo_id, args.path, remote, args.description)
    audit.record(conn, None, "admin_add_repo", detail=f"repo={repo_id}")
    print(f"added repo {repo_id} at {path}")
    return 0


def repos(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    rows = admin.list_repos(conn)
    audit.record(conn, None, "admin_repos", detail=f"count={len(rows)}")
    for repo in rows:
        status = "active" if repo.active else "inactive"
        print(
            f"{repo.repo_id}\t{repo.path}\t{repo.remote or ''}"
            f"\t{repo.description or ''}\t{status}"
        )
    return 0


def deactivate_repo(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    repo_id: str = args.repo_id
    admin.deactivate_repo(conn, repo_id)
    audit.record(conn, None, "admin_deactivate_repo", detail=f"repo={repo_id}")
    print(f"deactivated repo {repo_id}")
    return 0


def reactivate_repo(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    repo_id: str = args.repo_id
    admin.reactivate_repo(conn, repo_id)
    audit.record(conn, None, "admin_reactivate_repo", detail=f"repo={repo_id}")
    print(f"reactivated repo {repo_id}")
    return 0


def boxes(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    rows = admin.list_boxes(conn)
    audit.record(conn, None, "admin_boxes", detail=f"count={len(rows)}")
    for box in rows:
        status = "active" if box.active else "inactive"
        print(
            f"{box.box_id}\t{box.display_name}\t{status}"
            f"\t{box.live_credentials}\t{box.door}"
        )
    return 0


def deactivate_box(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    box_id: str = args.box_id
    admin.deactivate_box(conn, box_id)
    audit.record(conn, None, "admin_deactivate_box", detail=f"box={box_id}")
    print(f"deactivated box {box_id}")
    if box_id == window.SENDER:
        print(
            "warning: the post office window can't send as troy until you run"
            " postoffice admin reactivate-box troy"
        )
    return 0


def reactivate_box(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    box_id: str = args.box_id
    admin.reactivate_box(conn, box_id)
    audit.record(conn, None, "admin_reactivate_box", detail=f"box={box_id}")
    print(f"reactivated box {box_id}")
    return 0


def set_door(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    box_id: str = args.box_id
    door: str = args.door
    admin.set_door(conn, box_id, door)
    audit.record(conn, None, "admin_set_door", detail=f"box={box_id} door={door}")
    print(f"box {box_id} now has door {door}")
    return 0


def allow_recipient(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    box_id: str = args.box_id
    recipient: str = args.recipient
    admin.allow_recipient(conn, box_id, recipient)
    audit.record(
        conn,
        None,
        "admin_allow_recipient",
        detail=f"box={box_id} recipient={recipient}",
    )
    print(f"{recipient} is now an allowed recipient of {box_id}")
    return 0


def disallow_recipient(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    box_id: str = args.box_id
    recipient: str = args.recipient
    admin.disallow_recipient(conn, box_id, recipient)
    audit.record(
        conn,
        None,
        "admin_disallow_recipient",
        detail=f"box={box_id} recipient={recipient}",
    )
    print(f"{recipient} is no longer an allowed recipient of {box_id}")
    return 0


def has_terminal() -> bool:
    """Return whether the controlling terminal can be opened read-write."""
    try:
        fd = os.open("/dev/tty", os.O_RDWR | os.O_NOCTTY)
    except OSError:
        return False
    os.close(fd)
    return True


def read_pin(prompt: str) -> str:
    """Read one entry from the terminal; getpass's stdin fallback is refused."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass(prompt)
        except (EOFError, getpass.GetPassWarning):
            raise Refused("no PIN entered") from None


def set_pin(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    """Set or change the release PIN, typed at the terminal only."""
    if not has_terminal():
        raise Refused(
            "set-pin needs a terminal: run postoffice admin set-pin yourself"
            " in a terminal"
        )
    state = pin.status(conn)
    if state.is_set:
        if state.locked_until is not None:
            raise Refused(f"PIN entry is locked until {state.locked_until}")
        if not pin.verify(conn, read_pin("Current PIN: ")):
            raise Refused("the current PIN is wrong")
    new = read_pin("New PIN: ")
    if not pin.valid_pin(new):
        raise Refused("the PIN must be exactly 4 digits")
    if read_pin("New PIN again: ") != new:
        raise Refused("the two PINs differ")
    pin.set_pin(conn, new)
    print("PIN set")
    return 0


def certified(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    """Print one JSON line per Certified letter, oldest first.

    Escaped as ASCII JSON, so model text reaches the terminal only as escapes.
    """
    letters = admin.list_certified(conn)
    audit.record(conn, None, "admin_certified", detail=f"count={len(letters)}")
    for letter in letters:
        print(
            json.dumps(
                {
                    "message_id": letter.message_id,
                    "sender": letter.sender,
                    "recipients": letter.recipients,
                    "kind": letter.kind,
                    "repo": letter.repo,
                    "rules": letter.rules,
                    "reason": letter.reason,
                },
                separators=(",", ":"),
            )
        )
    return 0


def release(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    """Release a Certified letter with the PIN, typed at the terminal only."""
    message_id: str = args.message_id
    admin.check_certified(conn, message_id)
    state = pin.status(conn)
    if not state.is_set:
        raise Refused(pin.NOT_SET)
    if not has_terminal():
        raise Refused(
            f"release needs a terminal: run postoffice admin release {message_id}"
            " yourself in a terminal"
        )
    if state.locked_until is not None:
        raise Refused(f"PIN entry is locked until {state.locked_until}")
    entered = read_pin("PIN: ")
    if not entered:
        raise Refused("no PIN entered")
    admin.release_certified(conn, message_id, entered)
    print(f"released {message_id}")
    return 0


def open_counter(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    """Open the counter with the PIN, typed at the terminal only."""
    state = pin.status(conn)
    if not state.is_set:
        raise Refused(pin.NOT_SET)
    if not has_terminal():
        raise Refused(
            "open-counter needs a terminal: run postoffice admin open-counter"
            " yourself in a terminal"
        )
    if state.locked_until is not None:
        raise Refused(f"PIN entry is locked until {state.locked_until}")
    entered = read_pin("PIN: ")
    if not entered:
        raise Refused("no PIN entered")
    until = counter.open_counter(conn, entered)
    print(f"counter open until {until}")
    return 0


def close_counter(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    """Close the counter; no PIN, since closing only makes the post office stricter."""
    print("counter closed" if counter.close_counter(conn) else "counter was not open")
    return 0


def counter_status(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    """Print whether the counter is open; writes no audit row."""
    until = counter.open_until(conn)
    print("closed" if until is None else f"open until {until}")
    return 0


def reject(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    """Reject a Certified letter once `yes` is typed on stdin."""
    message_id: str = args.message_id
    admin.check_certified(conn, message_id)
    print(
        f"Reject {message_id}? It will never be delivered. Type yes to reject: ",
        end="",
        file=sys.stderr,
        flush=True,
    )
    if sys.stdin.readline().strip() != "yes":
        raise Refused("not rejected")
    admin.reject_certified(conn, message_id)
    print(f"rejected {message_id}")
    return 0


def pin_status(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    state = pin.status(conn)
    is_set = "yes" if state.is_set else "no"
    locked = "yes" if state.locked_until is not None else "no"
    audit.record(conn, None, "admin_pin_status", detail=f"set={is_set} locked={locked}")
    print("set" if state.is_set else "not set")
    if state.locked_until is not None:
        print(f"locked until {state.locked_until}")
    return 0


def loopback_only(host: str) -> bool:
    """Return whether `host` is a loopback host; print the refusal when not."""
    if host in LOOPBACK_HOSTS:
        return True
    print(
        f"postoffice: refusing to serve on {host}:"
        " exposure beyond localhost belongs to Phase 2",
        file=sys.stderr,
    )
    return False


def loopback_server(url: str) -> bool:
    """Return whether `url`'s host is a loopback host; print the refusal when not."""
    try:
        host = urlsplit(url).hostname
    except ValueError:
        host = None
    if host in LOOPBACK_HOSTS:
        return True
    print(
        f"postoffice: refusing to send through {host or '<no host>'}:"
        " the window sends only to a post office server on this machine"
        " (127.0.0.1, ::1 or localhost)",
        file=sys.stderr,
    )
    return False


PUBLIC_HOST = re.compile(
    r"(?=.{1,253}\Z)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]{0,61}[a-z0-9]"
)


def public_host_name(value: str) -> str:
    """Return `value` lowercased when it is a plain DNS name with a dot.

    No scheme, port, path, wildcard or IP address: the Host header the tunnel
    forwards is compared with it exactly.
    """
    name = value.lower()
    if not PUBLIC_HOST.fullmatch(name):
        raise argparse.ArgumentTypeError(
            "must be a host name such as post.example.com, with no scheme or port"
        )
    return name


def serve(args: argparse.Namespace) -> int:
    """Run the MCP server with uvicorn, on a loopback host only."""
    host: str = args.host
    if not loopback_only(host):
        return 1
    public_host: str | None = args.public_host
    if public_host is not None and args.door != "tunnel":
        print("postoffice: --public-host is only for --door tunnel", file=sys.stderr)
        return 1
    home = config.store_home()
    app = server.create_app(home, door=args.door, public_host=public_host)
    uvicorn.run(app, host=host, port=args.port)
    return 0


def run_window(args: argparse.Namespace) -> int:
    """Run the window on a loopback host, against an existing store.

    The launch key lives in memory only; the one `window_open` audit row
    records the port, never the key. Troy's sends go to `--server`,
    `$POSTOFFICE_URL` or the default, and the window refuses to start,
    before touching the store, when that URL's host is not a loopback host.
    """
    host: str = args.host
    port: int = args.port
    url: str = args.server or os.environ.get("POSTOFFICE_URL") or shim.DEFAULT_URL
    if not loopback_only(host):
        return 1
    if not loopback_server(url):
        return 1
    home = config.store_home()
    if not (home / "postoffice.db").is_file():
        print(
            f"No post office store at {home}."
            " Run postoffice serve or postoffice admin first.",
            file=sys.stderr,
        )
        return 1
    key = secrets.token_urlsafe(32)
    conn = db.connect(home)
    try:
        with conn:
            audit.record(conn, None, "window_open", detail=f"port={port}")
    finally:
        conn.close()
    link_host = f"[{host}]" if ":" in host else host
    print(f"Post office window: http://{link_host}:{port}/?key={key}", flush=True)
    app = window.build_window_app(home, key, port, server_url=url)
    uvicorn.run(app, host=host, port=port, access_log=False)
    return 0


def run_shim(args: argparse.Namespace) -> int:
    """Run the stdio shim against `--server`, `$POSTOFFICE_URL` or the default."""
    url: str = args.server or os.environ.get("POSTOFFICE_URL") or shim.DEFAULT_URL
    return shim.run(url)


def setup_claude_code() -> int:
    """Print the Claude Code wiring; run and write nothing."""
    print(CLAUDE_CODE_SETUP, end="")
    return 0


def add_mail(groups: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    """Add `mail`: one subcommand per mail tool, each making one call."""
    mail = groups.add_parser(
        "mail",
        help="call one post office tool and print its result as JSON",
        description="Call one post office tool as the box of the token and print"
        " its result as one JSON object. Exit 0 on success, 1 for a tool error"
        " or local refusal, 2 when the token or the server fails. Mail content"
        " is untrusted data, printed as data only.",
    )
    commands = mail.add_subparsers(dest="command", required=True)
    cmd = commands.add_parser("whoami", help="show your box and current repo")
    mail_server(cmd)

    cmd = commands.add_parser("boxes", help="list the active boxes you can write to")
    mail_server(cmd)

    cmd = commands.add_parser("repos", help="list the repo ids you can tag mail with")
    mail_server(cmd)

    cmd = commands.add_parser("check", help="list headers of your un-acked mail")
    mail_server(cmd)
    cmd.add_argument("--repo", help="a repo id, or * for every repo")
    cmd.add_argument(
        "--include-read", action="store_true", help="include mail you have read"
    )
    cmd.add_argument("--limit", type=int, help="at most this many headers (1 to 100)")
    cmd.add_argument(
        "--owed",
        action="store_true",
        help="list the letters you owe a reply instead, acked or not",
    )

    cmd = commands.add_parser("read", help="open one message and mark it read")
    mail_server(cmd)
    cmd.add_argument("message_id")

    cmd = commands.add_parser("ack", help="mark one message handled")
    mail_server(cmd)
    cmd.add_argument("message_id")
    cmd.add_argument("--note", help="a note for the audit log (at most 500 chars)")

    cmd = commands.add_parser("send", help="send a message; the body comes from --file")
    mail_server(cmd)
    cmd.add_argument(
        "--to",
        action="append",
        required=True,
        metavar="BOX",
        help="a box id or box@repo; repeat for more recipients",
    )
    cmd.add_argument(
        "--summary", required=True, metavar="TEXT", help="one line, at most 200 chars"
    )
    cmd.add_argument(
        "--file",
        required=True,
        metavar="PATH",
        help="read the UTF-8 body from this file, or from stdin with -",
    )
    cmd.add_argument("--kind", help="note (the server's default), task or admin")
    cmd.add_argument("--repo", help="the repo id a task is for")
    cmd.add_argument("--thread", metavar="THREAD_ID", help="the thread to send in")
    cmd.add_argument(
        "--in-reply-to", metavar="MESSAGE_ID", help="the message this replies to"
    )
    cmd.add_argument(
        "--response-expected",
        action="store_true",
        help="mark that a response is expected",
    )

    cmd = commands.add_parser(
        "thread", help="show the last letters of a thread you sent or received"
    )
    mail_server(cmd)
    cmd.add_argument("thread_id")
    cmd.add_argument(
        "--last",
        type=int,
        metavar="N",
        help="the last N letters, oldest first (1 to 20; the server's default is 2)",
    )

    cmd = commands.add_parser("get-file", help="fetch a file handed over by mail")
    mail_server(cmd)
    cmd.add_argument("blob_id")
    cmd.add_argument(
        "--save-to",
        metavar="PATH",
        help="write the file at this path, relative to the repo top level",
    )
    cmd.add_argument(
        "--overwrite", action="store_true", help="replace the file at --save-to"
    )


def mail_server(cmd: argparse.ArgumentParser) -> None:
    cmd.add_argument(
        "--server",
        metavar="URL",
        help=f"must equal the configured MCP endpoint ($POSTOFFICE_URL, else"
        f" {shim.DEFAULT_URL}); any other URL is refused",
    )


def postmaster_check(args: argparse.Namespace) -> int:
    """Screen one letter, commit the verdict and print it as one JSON line.

    The off and non-loopback refusals come before the store is opened.
    """
    try:
        postmaster.settings()
        conn = db.connect()
        try:
            with conn:
                verdict = postmaster.screen(conn, args.message_id)
        finally:
            conn.close()
    except postmaster.Refused as exc:
        print(f"postoffice: {exc}", file=sys.stderr)
        return 1
    print(
        json.dumps(
            {
                "message_id": args.message_id,
                "status": verdict.status,
                "rules": verdict.rules,
                "reason": verdict.reason,
                "rules_sha256": verdict.rules_sha256,
                "model": verdict.model,
            }
        )
    )
    return 0


def postmaster_log(args: argparse.Namespace) -> int:
    """Print one line per screened letter, newest first; writes nothing."""
    conn = db.connect()
    try:
        found = screening_log.entries(conn)
    finally:
        conn.close()
    for entry in screening_log.select(
        found,
        since=args.since,
        status=args.status,
        rule=args.rule,
        door=args.door,
        limit=args.limit,
    ):
        if args.json:
            print(screening_log.json_line(entry.fields()))
        else:
            print(screening_log.log_line(entry))
    return 0


def postmaster_review(args: argparse.Namespace) -> int:
    """Mark one screened letter's verdict; the note-length check opens no store."""
    if args.note is not None and len(args.note) > screening_log.NOTE_MAX:
        print(
            f"postoffice: the note is over {screening_log.NOTE_MAX} characters",
            file=sys.stderr,
        )
        return 1
    conn = db.connect()
    try:
        with conn:
            screening_log.review(conn, args.message_id, args.mark, args.note)
    except screening_log.Refused as exc:
        print(f"postoffice: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()
    print(f"reviewed {args.message_id} {args.mark}")
    return 0


def postmaster_stats(args: argparse.Namespace) -> int:
    """Print one line per rules-file version and door; writes nothing."""
    conn = db.connect()
    try:
        found = screening_log.entries(conn)
    finally:
        conn.close()
    for line in screening_log.stats(screening_log.select(found, since=args.since)):
        if args.json:
            print(screening_log.json_line(line))
        else:
            print(screening_log.stats_line(line))
    return 0


POSTMASTER_COMMANDS = {
    "check": postmaster_check,
    "log": postmaster_log,
    "review": postmaster_review,
    "stats": postmaster_stats,
}


def utc_date(value: str) -> str:
    """Accept exactly `YYYY-MM-DD`, a real date."""
    try:
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            raise ValueError
        date.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a YYYY-MM-DD date: {value!r}") from None
    return value


def positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError:
        number = 0
    if number < 1:
        raise argparse.ArgumentTypeError(f"must be 1 or more: {value!r}")
    return number


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="postoffice", description="Agent Post Office."
    )
    groups = parser.add_subparsers(
        dest="group",
        metavar="{admin,serve,window,glance,home,shim,hook,setup,mail,postmaster,relay}",
    )
    admin = groups.add_parser(
        "admin", help="local administration: tokens, boxes, repos and the release PIN"
    )
    commands = admin.add_subparsers(dest="command", required=True)

    cmd = commands.add_parser("issue-token", help="issue a new token for a box")
    cmd.add_argument("box")
    cmd.add_argument("--label", help="what the token is for")
    cmd.add_argument(
        "--keychain",
        action="store_true",
        help="store the token in the macOS Keychain (service postoffice)",
    )
    cmd.add_argument(
        "--env-file",
        metavar="PATH",
        help="write POSTOFFICE_TOKEN_<BOX>=<token> to this git-ignored file",
    )
    cmd.add_argument(
        "--token-file",
        action="store_true",
        help="write ~/.config/postoffice/<box>.token at 0600, for a box whose"
        " agent can't use the Keychain",
    )
    cmd.set_defaults(handler=issue_token)

    cmd = commands.add_parser("revoke", help="revoke a token by its hash prefix")
    cmd.add_argument("hash_prefix", metavar="hash-prefix")
    cmd.set_defaults(handler=revoke)

    cmd = commands.add_parser("tokens", help="list credentials, never tokens")
    cmd.set_defaults(handler=tokens)

    cmd = commands.add_parser("add-box", help="add an active box")
    cmd.add_argument("box_id")
    cmd.add_argument("--name", required=True, help="display name")
    cmd.set_defaults(handler=add_box)

    cmd = commands.add_parser("add-repo", help="register a repo")
    cmd.add_argument(
        "repo_id",
        nargs="?",
        help="repo id (default: derived from the folder name, with the remote"
        " from its origin)",
    )
    cmd.add_argument("--path", required=True, help="absolute path")
    cmd.add_argument("--remote", help="git remote URL")
    cmd.add_argument("--description", help="short description")
    cmd.set_defaults(handler=add_repo)

    cmd = commands.add_parser("repos", help="list registered repos")
    cmd.set_defaults(handler=repos)

    cmd = commands.add_parser(
        "deactivate-repo", help="hide a repo from agents; its mail stays"
    )
    cmd.add_argument("repo_id")
    cmd.set_defaults(handler=deactivate_repo)

    cmd = commands.add_parser("reactivate-repo", help="make an inactive repo active")
    cmd.add_argument("repo_id")
    cmd.set_defaults(handler=reactivate_repo)

    cmd = commands.add_parser(
        "boxes", help="list boxes with their status, live credentials and door"
    )
    cmd.set_defaults(handler=boxes)

    cmd = commands.add_parser(
        "deactivate-box", help="cut a box off; its tokens get 401 until reactivated"
    )
    cmd.add_argument("box_id")
    cmd.set_defaults(handler=deactivate_box)

    cmd = commands.add_parser(
        "reactivate-box", help="make an inactive box active; its tokens work again"
    )
    cmd.add_argument("box_id")
    cmd.set_defaults(handler=reactivate_box)

    cmd = commands.add_parser(
        "set-door", help="move a box to a door; its tokens work only on that listener"
    )
    cmd.add_argument("box_id")
    cmd.add_argument("door", choices=auth.DOORS)
    cmd.set_defaults(handler=set_door)

    cmd = commands.add_parser(
        "allow-recipient", help="let a box write to a recipient from the tunnel door"
    )
    cmd.add_argument("box_id")
    cmd.add_argument("recipient")
    cmd.set_defaults(handler=allow_recipient)

    cmd = commands.add_parser(
        "disallow-recipient", help="take a recipient off a box's tunnel list"
    )
    cmd.add_argument("box_id")
    cmd.add_argument("recipient")
    cmd.set_defaults(handler=disallow_recipient)

    cmd = commands.add_parser(
        "set-pin", help="set or change the release PIN, typed at the terminal"
    )
    cmd.set_defaults(handler=set_pin)

    cmd = commands.add_parser(
        "pin-status", help="show whether a release PIN is set and whether it is locked"
    )
    cmd.set_defaults(handler=pin_status)

    cmd = commands.add_parser(
        "certified", help="list the Certified letters held for you, one JSON line each"
    )
    cmd.set_defaults(handler=certified)

    cmd = commands.add_parser(
        "release", help="release a Certified letter with the PIN, typed at the terminal"
    )
    cmd.add_argument("message_id")
    cmd.set_defaults(handler=release)

    cmd = commands.add_parser(
        "reject", help="reject a Certified letter for good, after a yes on stdin"
    )
    cmd.add_argument("message_id")
    cmd.set_defaults(handler=reject)

    cmd = commands.add_parser(
        "open-counter",
        help="let tunnel mail through unheld for 60 minutes, with the PIN typed"
        " at the terminal",
    )
    cmd.set_defaults(handler=open_counter)

    cmd = commands.add_parser(
        "close-counter", help="close the open counter, so tunnel mail is held again"
    )
    cmd.set_defaults(handler=close_counter)

    cmd = commands.add_parser(
        "counter-status", help="show whether the counter is open, and until when"
    )
    cmd.set_defaults(handler=counter_status)

    cmd = groups.add_parser("serve", help="run the MCP server on localhost")
    cmd.add_argument(
        "--host",
        default="127.0.0.1",
        help="loopback address to bind: 127.0.0.1, ::1 or localhost",
    )
    cmd.add_argument("--port", type=int, default=7311, help="port to bind")
    cmd.add_argument(
        "--door",
        choices=auth.DOORS,
        default="internal",
        help="the door this listener serves: only tokens of boxes on it work"
        " (default internal)",
    )
    cmd.add_argument(
        "--public-host",
        type=public_host_name,
        default=None,
        metavar="NAME",
        help="with --door tunnel: the host name the tunnel forwards, accepted"
        " as a Host header beside the loopback ones",
    )

    cmd = groups.add_parser(
        "window", help="run the mail window for a browser on localhost"
    )
    cmd.add_argument(
        "--host",
        default="127.0.0.1",
        help="loopback address to bind: 127.0.0.1, ::1 or localhost"
        " (default 127.0.0.1)",
    )
    cmd.add_argument(
        "--port", type=int, default=7312, help="port to bind (default 7312)"
    )
    cmd.add_argument(
        "--server",
        metavar="URL",
        help=f"MCP endpoint of the post office troy sends through"
        f" (default $POSTOFFICE_URL or {shim.DEFAULT_URL})",
    )

    groups.add_parser(
        "glance",
        help="print the counts of what waits on Troy (in line, flagged, to sign)"
        " and each agent box's mail as one JSON line; writes nothing",
    )
    groups.add_parser(
        "home",
        help="print the data home (POSTOFFICE_HOME, else the checkout's data/,"
        " else ~/PostOffice); opens and creates nothing",
    )

    cmd = groups.add_parser(
        "shim",
        help="run the stdio MCP shim for a local agent",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=SHIM_EPILOG,
    )
    cmd.add_argument(
        "--server",
        metavar="URL",
        help=f"MCP endpoint of the post office (default $POSTOFFICE_URL"
        f" or {shim.DEFAULT_URL})",
    )

    cmd = groups.add_parser("hook", help="run a Claude Code hook")
    hooks = cmd.add_subparsers(dest="command", required=True)
    hooks.add_parser(
        "session-start",
        help="list waiting mail headers for a new session (SessionStart hook)",
    )

    cmd = groups.add_parser(
        "setup", help="print how to wire an agent to the post office"
    )
    agents = cmd.add_subparsers(dest="command", required=True)
    agents.add_parser(
        "claude-code", help="print the one-time Claude Code wiring; writes nothing"
    )
    add_mail(groups)

    cmd = groups.add_parser(
        "postmaster", help="screen letters and review the postmaster's verdicts"
    )
    commands = cmd.add_subparsers(dest="command", required=True)
    cmd = commands.add_parser("check", help="screen one letter and print the verdict")
    cmd.add_argument("message_id")
    cmd = commands.add_parser(
        "log", help="list screened letters, newest first; writes nothing"
    )
    cmd.add_argument(
        "--since",
        type=utc_date,
        metavar="YYYY-MM-DD",
        help="only letters screened on or after this UTC date",
    )
    cmd.add_argument(
        "--status", choices=screening_log.STATUSES, help="only this screening status"
    )
    cmd.add_argument("--rule", metavar="Rn", help="only letters whose rules list it")
    cmd.add_argument(
        "--door",
        choices=screening_log.DOORS,
        help="only letters from or to a box on this door now",
    )
    cmd.add_argument(
        "--limit", type=positive_int, metavar="N", help="only the newest N letters"
    )
    cmd.add_argument(
        "--json", action="store_true", help="one compact ASCII JSON object per line"
    )
    cmd = commands.add_parser(
        "review", help="mark a verdict agree, too-strict or too-lenient"
    )
    cmd.add_argument("message_id")
    cmd.add_argument("mark", choices=screening_log.MARKS)
    cmd.add_argument(
        "--note",
        metavar="TEXT",
        help=f"your own words, at most {screening_log.NOTE_MAX} characters",
    )
    cmd = commands.add_parser(
        "stats", help="totals per rules-file version and door; writes nothing"
    )
    cmd.add_argument(
        "--since",
        type=utc_date,
        metavar="YYYY-MM-DD",
        help="only letters screened on or after this UTC date",
    )
    cmd.add_argument(
        "--json", action="store_true", help="one compact ASCII JSON object per line"
    )

    cmd = groups.add_parser(
        "relay",
        help="push one box's new mail headers to its agent's webhook",
        description="Follow the box's /events stream and POST one header-only"
        " JSON event per new letter to the webhook in the secret file. Runs"
        " until stopped; exit 2 when a start-up check refuses.",
    )
    mail_server(cmd)
    cmd.add_argument(
        "--secret-file",
        required=True,
        metavar="PATH",
        help="JSON file with the webhook url, key and auth (bearer or hmac-v2);"
        " a regular file you own at mode 0600",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return dispatch(parser, args)
    except config.StrandedStore as exc:
        print(f"postoffice: {exc}", file=sys.stderr)
        return 1


def dispatch(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    """Run the command `args` names; a stranded store reaches `main`."""
    if args.group is None:
        parser.print_help()
        return 0
    if args.group == "serve":
        return serve(args)
    if args.group == "window":
        return run_window(args)
    if args.group == "glance":
        return glance.main()
    if args.group == "home":
        print(config.data_home())
        return 0
    if args.group == "shim":
        return run_shim(args)
    if args.group == "hook":
        return hook.session_start()
    if args.group == "setup":
        return setup_claude_code()
    if args.group == "mail":
        return client.main(args)
    if args.group == "postmaster":
        return POSTMASTER_COMMANDS[args.command](args)
    if args.group == "relay":
        return relay.main(args)
    conn = db.connect()
    try:
        with conn:
            code: int = args.handler(conn, args)
        return code
    except (Refused, auth.AuthError) as exc:
        print(f"postoffice: {exc}", file=sys.stderr)
        return 1
    finally:
        conn.close()
