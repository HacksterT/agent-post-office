"""The blob store: files handed between boxes, one per sha256 in <home>/blobs/.

`put_file` and `get_file` in `server` call these. Neither function commits
or writes the audit log; the tool does both, as in `mail`. Errors are
mail.MailError, or mail.SecretFound for a secret match, so the tools
surface them the way they surface mail errors. A filesystem failure under
blobs/ is MailError(STORE_UNAVAILABLE), which holds no path.
"""

import base64
import contextlib
import hashlib
import os
import re
import sqlite3
import tempfile
from pathlib import Path
from typing import TypedDict

from postoffice import db, mail, scan

FILE_MAX_BYTES = 5 * 1024 * 1024
FILENAME_MAX_BYTES = 255
ENCODINGS = ("text", "base64")
APPLICATION_TYPES = (
    "application/json",
    "application/yaml",
    "application/x-yaml",
    "application/toml",
    "application/xml",
)
TEXT_TYPE_PATTERN = re.compile(r"text/[a-z0-9][a-z0-9.+-]*")
CONTROL_PATTERN = re.compile(r"[\x00-\x1f\x7f]")
SEPARATOR_PATTERN = re.compile(r"[/\\]")
# A temp file's name starts with a dot, so it is never a 64-hex blob id.
TEMP_PREFIX = ".tmp-"
STORE_UNAVAILABLE = "file store unavailable"
# What `get` shows when mail.blob_names has no name it may show: the blob id
# as filename, and the type every stored blob fits (UTF-8 text).
UNNAMED_MEDIA_TYPE = "text/plain"


class FileMeta(TypedDict):
    filename: str
    media_type: str
    size_bytes: int
    sender_box: str


def blob_dir(home: str | os.PathLike[str]) -> Path:
    return Path(home) / "blobs"


def decode(content: str, encoding: str) -> bytes:
    """Return the file bytes of `content`, sent as `text` (UTF-8) or `base64`."""
    if encoding == "text":
        try:
            return content.encode("utf-8")
        except UnicodeEncodeError:
            raise mail.MailError("content is not valid UTF-8 text") from None
    if encoding == "base64":
        try:
            return base64.b64decode(content, validate=True)
        except ValueError:
            raise mail.MailError("content is not valid base64") from None
    raise mail.MailError(f"encoding must be {' or '.join(ENCODINGS)}")


def _check_media_type(media_type: str) -> str:
    """Return `media_type` lowercased, or raise MailError listing the allowed types."""
    lowered = media_type.lower()
    if lowered in APPLICATION_TYPES or TEXT_TYPE_PATTERN.fullmatch(lowered):
        return lowered
    raise mail.MailError(
        "media type not allowed: use text/* or one of"
        f" {', '.join(APPLICATION_TYPES)}, without parameters"
    )


def base_name(filename: str) -> str:
    """Return the part of `filename` after its last / or \\, or raise MailError."""
    name = SEPARATOR_PATTERN.split(filename)[-1]
    try:
        size = len(name.encode("utf-8"))
    except UnicodeEncodeError:
        size = -1
    if (
        name in ("", ".", "..")
        or CONTROL_PATTERN.search(name)
        or not 0 < size <= FILENAME_MAX_BYTES
    ):
        raise mail.MailError(
            f"filename needs a base name of 1 to {FILENAME_MAX_BYTES} UTF-8 bytes,"
            " not . or .., without control characters"
        )
    return name


def _write(directory: Path, path: Path, data: bytes) -> None:
    """Write `data` to `path` at mode 0600 through a temp file and a rename."""
    fd, temp = tempfile.mkstemp(prefix=TEMP_PREFIX, dir=directory)
    try:
        with os.fdopen(fd, "wb") as file:
            os.fchmod(file.fileno(), 0o600)
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp, path)
    except BaseException:
        with contextlib.suppress(FileNotFoundError):
            os.unlink(temp)
        raise


def put(
    conn: sqlite3.Connection,
    home: str | os.PathLike[str],
    box: str,
    filename: str,
    media_type: str,
    data: bytes,
) -> str:
    """Store `data` uploaded by `box` and return its blob id, its sha256 hex.

    The input is checked before anything under blobs/ is touched: at most
    FILE_MAX_BYTES, an allowed media type, a usable base name, strict UTF-8,
    and no secret pattern in the text or the base name. Identical content is
    stored once, but every box that uploads it is recorded in blob_uploads
    with its own filename and media type; a repeat upload by the same box
    replaces that box's filename and media type with the latest.
    A filesystem failure raises MailError(STORE_UNAVAILABLE). Doesn't commit
    or audit.
    """
    if len(data) > FILE_MAX_BYTES:
        raise mail.MailError(
            f"file too large: at most {FILE_MAX_BYTES} bytes (5 MiB) after decoding"
        )
    media_type = _check_media_type(media_type)
    name = base_name(filename)
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise mail.MailError("content must be UTF-8 text") from None
    for value in (text, name):
        pattern = scan.find_secret(value)
        if pattern is not None:
            raise mail.SecretFound(pattern)

    blob_id = hashlib.sha256(data).hexdigest()
    directory = blob_dir(home)
    path = directory / blob_id
    try:
        directory.mkdir(mode=0o700, exist_ok=True)
        os.chmod(directory, 0o700)
        if path.exists():
            os.chmod(path, 0o600)
        else:
            _write(directory, path, data)
    except OSError:
        raise mail.MailError(STORE_UNAVAILABLE) from None
    conn.execute(
        "INSERT OR IGNORE INTO blobs (blob_id, filename, media_type, size_bytes,"
        " uploaded_by, created_at) VALUES (?, ?, ?, ?, ?, ?)",
        (blob_id, name, media_type, len(data), box, db.utc_now()),
    )
    conn.execute(
        "INSERT INTO blob_uploads (blob_id, box_id, filename, media_type,"
        " created_at) VALUES (?, ?, ?, ?, ?) ON CONFLICT (blob_id, box_id)"
        " DO UPDATE SET filename = excluded.filename,"
        " media_type = excluded.media_type",
        (blob_id, box, name, media_type, db.utc_now()),
    )
    return blob_id


def get(
    conn: sqlite3.Connection,
    home: str | os.PathLike[str],
    box: str,
    blob_id: str,
) -> tuple[FileMeta, bytes]:
    """Return a blob `box` may see, with its stored metadata and bytes.

    The filename and media type are `box`'s own when it uploaded the blob,
    else mail.blob_names for the sender shown, else the blob id and
    UNNAMED_MEDIA_TYPE. Raises MailError(NOT_FOUND) for a malformed, unknown
    or invisible id and for a blob whose file is missing, and
    MailError(STORE_UNAVAILABLE) for any other filesystem failure reading it.
    Doesn't commit or audit.
    """
    sender_box = mail.blob_visible_to(conn, box, blob_id)
    if sender_box is None:
        raise mail.MailError(mail.NOT_FOUND)
    (size_bytes,) = conn.execute(
        "SELECT size_bytes FROM blobs WHERE blob_id = ?", (blob_id,)
    ).fetchone()
    filename, media_type = (
        mail.blob_upload(conn, box, blob_id)
        or mail.blob_names(conn, sender_box, blob_id)
        or (blob_id, UNNAMED_MEDIA_TYPE)
    )
    try:
        data = (blob_dir(home) / blob_id).read_bytes()
    except FileNotFoundError:
        raise mail.MailError(mail.NOT_FOUND) from None
    except OSError:
        raise mail.MailError(STORE_UNAVAILABLE) from None
    meta = FileMeta(
        filename=filename,
        media_type=media_type,
        size_bytes=size_bytes,
        sender_box=sender_box,
    )
    return meta, data
