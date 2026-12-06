"""The postoffice command line: `admin ...`, `serve`, `window`, `shim`, `hook`, `setup`, `mail`.

Admin commands exist only here, never as MCP tools. Each successful command
writes one audit row in the same transaction as its change; a refused command
changes nothing and writes no row.
"""

import argparse
import contextlib
import os
import secrets
import sqlite3
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn

from postoffice import (
    admin,
    audit,
    auth,
    client,
    config,
    db,
    hook,
    ids,
    server,
    shim,
    token,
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


def env_key(box_id: str) -> str:
    """Return the env file key for a box: POSTOFFICE_TOKEN_<BOX>."""
    return "POSTOFFICE_TOKEN_" + box_id.upper().replace("-", "_")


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


def write_keychain(box_id: str, token: str) -> bool:
    """Store the token as the Keychain item (service postoffice, account box).

    The command goes to `security -i` on stdin, so the token never appears in
    an argument list. Its output is captured and never echoed.
    """
    command = f"add-generic-password -U -s postoffice -a {box_id} -w {token}\n"
    try:
        result = subprocess.run(
            ["security", "-i"],
            input=command,
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return False
    return result.returncode == 0


def write_env_file(path: Path, key: str, token: str) -> None:
    """Set `key=token` in the env file, keeping every other line in order.

    The file is created at mode 0600, or tightened to 0600 before the token
    is written to it.
    """
    entry = f"{key}={token}\n"
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    with os.fdopen(fd, "r+", encoding="utf-8", newline="") as file:
        os.fchmod(fd, 0o600)
        lines = file.read().splitlines(keepends=True)
        out: list[str] = []
        replaced = False
        for line in lines:
            if not line.startswith(f"{key}="):
                out.append(line)
            elif not replaced:
                # Later lines for the same key are dropped, not duplicated.
                out.append(entry)
                replaced = True
        if not replaced:
            if out and not out[-1].endswith("\n"):
                out[-1] += "\n"
            out.append(entry)
        file.seek(0)
        file.write("".join(out))
        file.truncate()


def prepare_token_dir() -> Path:
    """Make `~/.config/postoffice` ready for a token file, or refuse.

    A missing folder is created at 0700, and a user-owned one with group or
    other bits is tightened to 0700. A symlink, a non-directory or a folder
    owned by another user is refused and left as it is.
    """
    try:
        folder = token.token_dir()
    except RuntimeError as exc:
        raise Refused("cannot find your home folder for ~/.config/postoffice") from exc
    try:
        fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        try:
            folder.mkdir(mode=0o700, parents=True)
        except OSError as exc:
            raise Refused(f"cannot create {folder}: {exc.strerror}") from exc
        return folder
    except OSError as exc:
        raise Refused(f"{folder} is not a directory owned by you") from exc
    try:
        info = os.fstat(fd)
        if info.st_uid != os.getuid():
            raise Refused(f"{folder} is not a directory owned by you")
        if info.st_mode & 0o077:
            os.fchmod(fd, 0o700)
    except OSError as exc:
        raise Refused(f"cannot prepare {folder}: {exc.strerror}") from exc
    finally:
        os.close(fd)
    return folder


def write_token_file(path: Path, token: str) -> bool:
    """Write `token` and a newline to `path` at 0600 by atomic replace.

    The token goes to a new temporary file in the same folder, which is then
    moved onto `path`; on failure the temporary file is removed. Return
    whether `path` existed before.
    """
    existed = os.path.lexists(path)
    fd, temp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(token + "\n")
        os.replace(temp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temp)
        raise
    return existed


def issue_token(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    box_id: str = args.box
    auth.check_box(conn, box_id)
    env_path = Path(args.env_file).resolve() if args.env_file else None
    if env_path is not None:
        check_env_file(env_path)
    token_path = None
    if args.token_file:
        token_path = prepare_token_dir() / f"{box_id}.token"

    token = auth.issue_token(conn, box_id, args.label)
    token_hash = auth.hash_token(token)
    prefix = token_hash[:PREFIX_LEN]
    detail = f"box={box_id} label={args.label or ''} hash={prefix}"

    failure = None
    if args.keychain and not write_keychain(box_id, token):
        failure = "Keychain write failed"
    if failure is None and env_path is not None:
        try:
            write_env_file(env_path, env_key(box_id), token)
        except OSError as exc:
            failure = f"cannot write {env_path}: {exc.strerror}"
        except UnicodeDecodeError:
            failure = f"cannot write {env_path}: not UTF-8 text"
    replaced = False
    if failure is None and token_path is not None:
        try:
            replaced = write_token_file(token_path, token)
        except OSError as exc:
            failure = f"cannot write {token_path}: {exc.strerror}"
    if failure is not None:
        auth.revoke(conn, token_hash)
        audit.record(
            conn, None, "admin_issue_token", detail=f"{detail} failed; revoked"
        )
        print(f"postoffice: {failure}; credential {prefix} revoked", file=sys.stderr)
        return 1

    audit.record(conn, None, "admin_issue_token", detail=detail)
    if args.keychain:
        print(f"token for {box_id} stored in the Keychain (service postoffice)")
    if env_path is not None:
        print(f"token for {box_id} written to {env_path}")
    if token_path is not None:
        print(f"token for {box_id} written to {token_path}")
        if replaced:
            print(
                f"postoffice: {token_path} held an earlier token, which is still"
                " live; find it with postoffice admin tokens and revoke it with"
                " postoffice admin revoke <hash-prefix>",
                file=sys.stderr,
            )
    if not args.keychain and env_path is None and token_path is None:
        print(token)
        print(
            "postoffice: this token is not shown again; store it now", file=sys.stderr
        )
    return 0


def revoke(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    box_id, prefix = auth.revoke(conn, args.hash_prefix)
    audit.record(conn, None, "admin_revoke", detail=f"box={box_id} hash={prefix}")
    print(f"revoked credential {prefix} of box {box_id}")
    return 0


def tokens(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    rows = conn.execute(
        "SELECT box_id, label, substr(token_hash, 1, ?), created_at, revoked_at"
        " FROM credentials ORDER BY created_at, box_id",
        (PREFIX_LEN,),
    ).fetchall()
    audit.record(conn, None, "admin_tokens", detail=f"count={len(rows)}")
    for box_id, label, prefix, created_at, revoked_at in rows:
        status = f"revoked {revoked_at}" if revoked_at else "live"
        print(f"{box_id}\t{label or ''}\t{prefix}\t{created_at}\t{status}")
    return 0


def add_box(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    box_id: str = args.box_id
    if not ids.valid_name(box_id):
        raise Refused(f"invalid box id: {box_id}")
    if conn.execute("SELECT 1 FROM boxes WHERE box_id = ?", (box_id,)).fetchone():
        raise Refused(f"box already exists: {box_id}")
    conn.execute(
        "INSERT INTO boxes (box_id, display_name, notify_kind, active)"
        " VALUES (?, ?, 'none', 1)",
        (box_id, args.name),
    )
    audit.record(conn, None, "admin_add_box", detail=f"box={box_id}")
    print(f"added box {box_id}")
    return 0


def add_repo(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    repo_id: str = args.repo_id
    if not ids.valid_name(repo_id):
        raise Refused(f"invalid repo id: {repo_id}")
    if not os.path.isabs(args.path):
        raise Refused(f"repo path must be absolute: {args.path}")
    path = os.path.normpath(args.path)
    row = conn.execute(
        "SELECT active FROM repos WHERE repo_id = ?", (repo_id,)
    ).fetchone()
    if row is not None and not row[0]:
        raise Refused(
            f"repo {repo_id} exists but is inactive; reactivate it with"
            f" postoffice admin reactivate-repo {repo_id}"
        )
    if row is not None:
        raise Refused(f"repo already exists: {repo_id}")
    row = conn.execute(
        "SELECT repo_id, active FROM repos WHERE path = ?", (path,)
    ).fetchone()
    if row is not None and not row[1]:
        raise Refused(
            f"path {path} is registered to inactive repo {row[0]}; reactivate it"
            f" with postoffice admin reactivate-repo {row[0]}"
        )
    if row is not None:
        raise Refused(f"path {path} is already registered as {row[0]}")
    remote = None if args.remote is None else shim.strip_userinfo(args.remote)
    conn.execute(
        "INSERT INTO repos (repo_id, path, remote, description) VALUES (?, ?, ?, ?)",
        (repo_id, path, remote, args.description),
    )
    audit.record(conn, None, "admin_add_repo", detail=f"repo={repo_id}")
    print(f"added repo {repo_id} at {path}")
    return 0


def repos(conn: sqlite3.Connection, args: argparse.Namespace) -> int:
    rows = conn.execute(
        "SELECT repo_id, path, remote, description, active FROM repos ORDER BY repo_id"
    ).fetchall()
    audit.record(conn, None, "admin_repos", detail=f"count={len(rows)}")
    for repo_id, path, remote, description, active in rows:
        status = "active" if active else "inactive"
        print(f"{repo_id}\t{path}\t{remote or ''}\t{description or ''}\t{status}")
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
        print(f"{box.box_id}\t{box.display_name}\t{status}\t{box.live_credentials}")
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


def serve(args: argparse.Namespace) -> int:
    """Run the MCP server with uvicorn, on a loopback host only."""
    host: str = args.host
    if not loopback_only(host):
        return 1
    uvicorn.run(server.create_app(config.data_home()), host=host, port=args.port)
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
    home = config.data_home()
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

    cmd = commands.add_parser("check", help="list headers of your un-acked mail")
    mail_server(cmd)
    cmd.add_argument("--repo", help="a repo id, or * for every repo")
    cmd.add_argument(
        "--include-read", action="store_true", help="include mail you have read"
    )
    cmd.add_argument("--limit", type=int, help="at most this many headers (1 to 100)")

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
    cmd.add_argument("--kind", help="note (the server's default) or task")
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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="postoffice", description="Agent Post Office."
    )
    groups = parser.add_subparsers(
        dest="group", metavar="{admin,serve,window,shim,hook,setup,mail}"
    )
    admin = groups.add_parser(
        "admin", help="local administration: tokens, boxes and repos"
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
    cmd.add_argument("repo_id")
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
        "boxes", help="list boxes with their status and live credentials"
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

    cmd = groups.add_parser("serve", help="run the MCP server on localhost")
    cmd.add_argument(
        "--host",
        default="127.0.0.1",
        help="loopback address to bind: 127.0.0.1, ::1 or localhost",
    )
    cmd.add_argument("--port", type=int, default=7311, help="port to bind")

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
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.group is None:
        parser.print_help()
        return 0
    if args.group == "serve":
        return serve(args)
    if args.group == "window":
        return run_window(args)
    if args.group == "shim":
        return run_shim(args)
    if args.group == "hook":
        return hook.session_start()
    if args.group == "setup":
        return setup_claude_code()
    if args.group == "mail":
        return client.main(args)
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
