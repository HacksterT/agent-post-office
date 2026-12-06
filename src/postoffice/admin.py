"""Admin changes shared by the command line and the window.

Each function validates and updates only: it neither commits nor writes an
audit row, so the caller does both in its own transaction. The exceptions
are `release_certified` and `reject_certified`, which decide a Certified
letter in their own transaction with its audit row, since a release first
commits the PIN check's count through `pin.verify`.
"""

import contextlib
import json
import os
import re
import sqlite3
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from postoffice import audit, auth, db, ids, pin, shim, token

NOT_REPO_CHARACTER = re.compile(r"[^a-z0-9_-]")
# Long enough for the owner to answer a macOS Keychain unlock or access prompt.
KEYCHAIN_WRITE_TIMEOUT_SECONDS = 30


class Refused(Exception):
    """A refused command. The message is printed as `postoffice: <message>`."""


class WrongPin(Refused):
    """A release with a wrong PIN; `pin.verify` has counted it."""

    def __init__(self) -> None:
        super().__init__("wrong PIN")


class PinLocked(Refused):
    """A release while PIN entry is locked, until `until`."""

    def __init__(self, until: str) -> None:
        self.until = until
        super().__init__(f"PIN entry is locked until {until}")


def add_box(conn: sqlite3.Connection, box_id: str, display_name: str) -> None:
    """Add an active box."""
    if not ids.valid_name(box_id):
        raise Refused(f"invalid box id: {box_id}")
    if conn.execute("SELECT 1 FROM boxes WHERE box_id = ?", (box_id,)).fetchone():
        raise Refused(f"box already exists: {box_id}")
    conn.execute(
        "INSERT INTO boxes (box_id, display_name, notify_kind, active)"
        " VALUES (?, ?, 'none', 1)",
        (box_id, display_name),
    )


def add_repo(
    conn: sqlite3.Connection,
    repo_id: str,
    path: str,
    remote: str | None,
    description: str | None,
) -> str:
    """Register a repo by absolute path; return the stored, normalized path.

    Any userinfo in a `scheme://` remote is removed before it is stored.
    """
    if not ids.valid_name(repo_id):
        raise Refused(f"invalid repo id: {repo_id}")
    if not os.path.isabs(path):
        raise Refused(f"repo path must be absolute: {path}")
    path = os.path.normpath(path)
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
    stored_remote = None if remote is None else shim.strip_userinfo(remote)
    conn.execute(
        "INSERT INTO repos (repo_id, path, remote, description) VALUES (?, ?, ?, ?)",
        (repo_id, path, stored_remote, description),
    )
    return path


def derive_repo_id(folder_name: str) -> str:
    """Derive a repo id from a folder name; refuse a name that gives no valid id.

    The name is lowercased, each character outside `[a-z0-9_-]` becomes `-`,
    and leading `-` and `_` are dropped.
    """
    repo_id = NOT_REPO_CHARACTER.sub("-", folder_name.lower()).lstrip("-_")
    if not ids.valid_name(repo_id):
        raise Refused("the folder name does not give a valid repo id")
    return repo_id


def origin_remote(path: str) -> str | None:
    """Return the `origin` URL of the repo at `path` without userinfo, or None.

    A git that fails or times out, a missing `origin` and a path outside a
    git repo all give None. The path is a git argument, never shell text.
    """
    remote = shim.git("-C", path, "remote", "get-url", "origin")
    return None if remote is None else shim.strip_userinfo(remote)


def _repo_active(conn: sqlite3.Connection, repo_id: str) -> bool:
    """Return whether `repo_id` is active; refuse an id with no row."""
    row = conn.execute(
        "SELECT active FROM repos WHERE repo_id = ?", (repo_id,)
    ).fetchone()
    if row is None:
        raise Refused(f"no such repo: {repo_id}")
    return bool(row[0])


def deactivate_repo(conn: sqlite3.Connection, repo_id: str) -> None:
    """Mark an active repo inactive. Its row and its mail stay as they are."""
    if not _repo_active(conn, repo_id):
        raise Refused(f"repo {repo_id} is already inactive")
    conn.execute("UPDATE repos SET active = 0 WHERE repo_id = ?", (repo_id,))


def reactivate_repo(conn: sqlite3.Connection, repo_id: str) -> None:
    """Mark an inactive repo active again."""
    if _repo_active(conn, repo_id):
        raise Refused(f"repo {repo_id} is already active")
    conn.execute("UPDATE repos SET active = 1 WHERE repo_id = ?", (repo_id,))


def _box_active(conn: sqlite3.Connection, box_id: str) -> bool:
    """Return whether `box_id` is active; refuse an id with no row."""
    row = conn.execute(
        "SELECT active FROM boxes WHERE box_id = ?", (box_id,)
    ).fetchone()
    if row is None:
        raise Refused(f"no such box: {box_id}")
    return bool(row[0])


def deactivate_box(conn: sqlite3.Connection, box_id: str) -> None:
    """Mark an active box inactive. Its row, credentials and mail stay."""
    if not _box_active(conn, box_id):
        raise Refused(f"box {box_id} is already inactive")
    conn.execute("UPDATE boxes SET active = 0 WHERE box_id = ?", (box_id,))


def reactivate_box(conn: sqlite3.Connection, box_id: str) -> None:
    """Mark an inactive box active again; its existing tokens work again."""
    if _box_active(conn, box_id):
        raise Refused(f"box {box_id} is already active")
    conn.execute("UPDATE boxes SET active = 1 WHERE box_id = ?", (box_id,))


def _box_door(conn: sqlite3.Connection, box_id: str) -> str:
    """Return the door of `box_id`; refuse an id with no row."""
    door = auth.box_door(conn, box_id)
    if door is None:
        raise Refused(f"no such box: {box_id}")
    return door


def set_door(conn: sqlite3.Connection, box_id: str, door: str) -> None:
    """Move a box to the `internal` or `tunnel` door. Its credentials stay."""
    current = _box_door(conn, box_id)
    if door not in auth.DOORS:
        raise Refused("door must be internal or tunnel")
    # The window sends as troy through the internal listener.
    if box_id == "troy" and door == "tunnel":
        raise Refused(
            "troy stays on the internal door: the window sends as troy through"
            " the local server"
        )
    if current == door:
        raise Refused(f"box {box_id} already has door {door}")
    conn.execute("UPDATE boxes SET door = ? WHERE box_id = ?", (door, box_id))


def _recipient_listed(conn: sqlite3.Connection, box_id: str, recipient: str) -> bool:
    """Return whether the pair is listed; refuse an unknown box or recipient."""
    _box_door(conn, box_id)
    _box_door(conn, recipient)
    row = conn.execute(
        "SELECT 1 FROM allowed_recipients WHERE box_id = ? AND recipient_box = ?",
        (box_id, recipient),
    ).fetchone()
    return row is not None


def allow_recipient(conn: sqlite3.Connection, box_id: str, recipient: str) -> None:
    """Add `recipient` to the boxes `box_id` may write to on the tunnel door."""
    if _recipient_listed(conn, box_id, recipient):
        raise Refused(f"{recipient} is already an allowed recipient of {box_id}")
    conn.execute(
        "INSERT INTO allowed_recipients (box_id, recipient_box) VALUES (?, ?)",
        (box_id, recipient),
    )


def disallow_recipient(conn: sqlite3.Connection, box_id: str, recipient: str) -> None:
    """Remove `recipient` from the boxes `box_id` may write to on the tunnel door."""
    if not _recipient_listed(conn, box_id, recipient):
        raise Refused(f"{recipient} is not an allowed recipient of {box_id}")
    conn.execute(
        "DELETE FROM allowed_recipients WHERE box_id = ? AND recipient_box = ?",
        (box_id, recipient),
    )


@dataclass(frozen=True)
class RepoInfo:
    repo_id: str
    path: str
    remote: str | None
    description: str | None
    active: bool


def list_repos(conn: sqlite3.Connection) -> list[RepoInfo]:
    """Every repo, inactive ones included, by id."""
    rows = conn.execute(
        "SELECT repo_id, path, remote, description, active FROM repos ORDER BY repo_id"
    ).fetchall()
    return [RepoInfo(row[0], row[1], row[2], row[3], bool(row[4])) for row in rows]


@dataclass(frozen=True)
class BoxInfo:
    box_id: str
    display_name: str
    active: bool
    live_credentials: int
    door: str


def list_boxes(conn: sqlite3.Connection) -> list[BoxInfo]:
    """Every box, inactive ones included, by id, with its credentials and door."""
    rows = conn.execute(
        "SELECT b.box_id, b.display_name, b.active, COUNT(c.token_hash), b.door"
        " FROM boxes b LEFT JOIN credentials c"
        " ON c.box_id = b.box_id AND c.revoked_at IS NULL"
        " GROUP BY b.box_id ORDER BY b.box_id"
    ).fetchall()
    return [BoxInfo(row[0], row[1], bool(row[2]), row[3], row[4]) for row in rows]


@dataclass(frozen=True)
class TokenInfo:
    box_id: str
    label: str | None
    hash_prefix: str
    created_at: str
    revoked_at: str | None


def list_tokens(conn: sqlite3.Connection) -> list[TokenInfo]:
    """Every credential by creation time and box, with its 8-character prefix."""
    rows = conn.execute(
        "SELECT box_id, label, substr(token_hash, 1, ?), created_at, revoked_at"
        " FROM credentials ORDER BY created_at, box_id",
        (auth.MIN_PREFIX_LEN,),
    ).fetchall()
    return [TokenInfo(row[0], row[1], row[2], row[3], row[4]) for row in rows]


def env_key(box_id: str) -> str:
    """Return the env file key for a box: POSTOFFICE_TOKEN_<BOX>."""
    return "POSTOFFICE_TOKEN_" + box_id.upper().replace("-", "_")


def write_keychain(box_id: str, token: str) -> bool:
    """Store the token as the Keychain item (service postoffice, account box).

    The command goes to `security -i` on stdin, so the token never appears in
    an argument list. Its output is captured and never echoed. A command that
    runs longer than `KEYCHAIN_WRITE_TIMEOUT_SECONDS` counts as a failed write.
    """
    command = f"add-generic-password -U -s postoffice -a {box_id} -w {token}\n"
    try:
        result = subprocess.run(
            ["security", "-i"],
            input=command,
            capture_output=True,
            text=True,
            check=False,
            timeout=KEYCHAIN_WRITE_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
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


@dataclass(frozen=True)
class Issued:
    """An issued credential, never its token.

    `failed` names the destination that failed (`keychain`, `env_file` or
    `token_file`) and `failure` says why, as the CLI prints it; the
    credential is then revoked. `token_path` is the token file, when chosen.
    `earlier_live` counts the box's unrevoked credentials before this one.
    """

    box_id: str
    hash_prefix: str
    failed: str | None
    failure: str | None
    replaced_file: bool
    token_path: Path | None
    earlier_live: int


def issue_token(
    conn: sqlite3.Connection,
    box_id: str,
    label: str | None,
    *,
    keychain: bool,
    env_path: Path | None,
    token_file: bool,
) -> Issued:
    """Issue a token for `box_id` and write it to each chosen destination.

    The destinations are written in order (Keychain, env file, token file),
    and the first that fails stops the rest and revokes the new credential.
    The token stays in this function: the result holds only its hash prefix.
    The caller checks an env file path before calling.
    """
    auth.check_box(conn, box_id)
    token_path = prepare_token_dir() / f"{box_id}.token" if token_file else None
    (earlier_live,) = conn.execute(
        "SELECT COUNT(*) FROM credentials WHERE box_id = ? AND revoked_at IS NULL",
        (box_id,),
    ).fetchone()
    raw_token = auth.issue_token(conn, box_id, label)
    token_hash = auth.hash_token(raw_token)
    failed: str | None = None
    failure: str | None = None
    if keychain and not write_keychain(box_id, raw_token):
        failed, failure = "keychain", "Keychain write failed"
    if failed is None and env_path is not None:
        try:
            write_env_file(env_path, env_key(box_id), raw_token)
        except OSError as exc:
            failed, failure = "env_file", f"cannot write {env_path}: {exc.strerror}"
        except UnicodeDecodeError:
            failed, failure = "env_file", f"cannot write {env_path}: not UTF-8 text"
    replaced = False
    if failed is None and token_path is not None:
        try:
            replaced = write_token_file(token_path, raw_token)
        except OSError as exc:
            failed, failure = "token_file", f"cannot write {token_path}: {exc.strerror}"
    if failed is not None:
        auth.revoke(conn, token_hash)
    return Issued(
        box_id,
        token_hash[: auth.MIN_PREFIX_LEN],
        failed,
        failure,
        replaced,
        token_path,
        earlier_live,
    )


@dataclass(frozen=True)
class CertifiedLetter:
    """A Certified letter's headers, its summary and the postmaster's verdict."""

    message_id: str
    sender: str
    recipients: list[str]
    kind: str
    repo: str | None
    summary: str
    rules: list[str]
    reason: str | None
    created_at: str


def list_certified(conn: sqlite3.Connection) -> list[CertifiedLetter]:
    """Every Certified letter, oldest first, with recipients as `box` or `box@repo`."""
    rows = conn.execute(
        "SELECT m.message_id, m.sender_box, m.kind, m.repo_id, m.summary, s.rules,"
        " s.reason, m.created_at FROM screenings s"
        " JOIN messages m ON m.message_id = s.message_id"
        " WHERE s.status = 'certified' ORDER BY m.message_id"
    ).fetchall()
    letters = []
    for message_id, sender, kind, repo, summary, rules, reason, created_at in rows:
        recipients = sorted(
            box if box_repo is None else f"{box}@{box_repo}"
            for box, box_repo in conn.execute(
                "SELECT recipient_box, recipient_repo FROM deliveries"
                " WHERE message_id = ?",
                (message_id,),
            )
        )
        letters.append(
            CertifiedLetter(
                message_id,
                sender,
                recipients,
                kind,
                repo,
                summary,
                [] if rules is None else json.loads(rules),
                reason,
                created_at,
            )
        )
    return letters


def check_certified(conn: sqlite3.Connection, message_id: str) -> None:
    """Refuse unless `message_id` is a letter whose screening is `certified`."""
    row = conn.execute(
        "SELECT 1 FROM screenings WHERE message_id = ? AND status = 'certified'",
        (message_id,),
    ).fetchone()
    if row is None:
        raise Refused(f"no Certified letter {message_id}")


def _decision(via: str | None) -> str:
    return "decided_by=troy" if via is None else f"decided_by=troy via={via}"


def release_certified(
    conn: sqlite3.Connection, message_id: str, pin_text: str, *, via: str | None = None
) -> None:
    """Release a Certified letter with the PIN, in its own transaction.

    Checks, in order, that the letter is Certified (before the PIN is
    consulted, so a wrong id counts no failure), that a PIN is set, and the
    PIN with `pin.verify`, which commits its own count, so `conn` must have
    no transaction open. A wrong PIN raises WrongPin, or PinLocked when that
    check (the fifth wrong one) or an earlier one locked entry. The release
    clears the hold only: it writes no event, and the deliveries keep
    `notified_at` NULL so `/events` replays the letter once. `via` is added
    to the `postmaster_release` row's detail.
    """
    check_certified(conn, message_id)
    if not pin.status(conn).is_set:
        raise Refused(pin.NOT_SET)
    if not pin.verify(conn, pin_text):
        locked = pin.status(conn).locked_until
        if locked is not None:
            raise PinLocked(locked)
        raise WrongPin
    with conn:
        changed = conn.execute(
            "UPDATE screenings SET status = 'released', decided_by = 'troy',"
            " decided_at = ? WHERE message_id = ? AND status = 'certified'",
            (db.utc_now(), message_id),
        ).rowcount
        if not changed:
            raise Refused(f"no Certified letter {message_id}")
        audit.record(conn, None, "postmaster_release", message_id, _decision(via))


def reject_certified(
    conn: sqlite3.Connection, message_id: str, *, via: str | None = None
) -> None:
    """Reject a Certified letter for good, in its own transaction.

    A rejected letter stays stored but is never delivered. `via` is added to
    the `postmaster_reject` row's detail.
    """
    with conn:
        changed = conn.execute(
            "UPDATE screenings SET status = 'rejected', decided_by = 'troy',"
            " decided_at = ? WHERE message_id = ? AND status = 'certified'",
            (db.utc_now(), message_id),
        ).rowcount
        if not changed:
            raise Refused(f"no Certified letter {message_id}")
        audit.record(conn, None, "postmaster_reject", message_id, _decision(via))
