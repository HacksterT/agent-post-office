"""The blob store: put, get, decode and blob_visible_to, without MCP."""

import base64
import hashlib
import os
import sqlite3
import stat
from pathlib import Path
from typing import Any

import pytest

from postoffice import blobs, db, ids, mail
from tests.helpers import send

TOKEN = "gh" + "p_" + "Ab3dE5gH7jK9mN1pQ2rS4tU6vW8xY0zAbcde"
PEM = "-----" + "BEGIN RSA PRIVATE KEY" + "-----"
NOTES = b"# Notes\n\nSome *markdown*.\n"
ALLOWED = (
    "text/*",
    "application/json",
    "application/yaml",
    "application/x-yaml",
    "application/toml",
    "application/xml",
)


def put(
    conn: sqlite3.Connection,
    home: Path,
    box: str = "troy",
    filename: str = "notes.md",
    media_type: str = "text/markdown",
    data: bytes = NOTES,
) -> str:
    with conn:
        return blobs.put(conn, home, box, filename, media_type, data)


def get(
    conn: sqlite3.Connection, home: Path, box: str, blob_id: Any
) -> tuple[blobs.FileMeta, bytes]:
    with conn:
        return blobs.get(conn, home, box, blob_id)


def rows(conn: sqlite3.Connection) -> list[Any]:
    return conn.execute(
        "SELECT blob_id, filename, media_type, size_bytes, uploaded_by FROM blobs"
    ).fetchall()


def uploads(conn: sqlite3.Connection) -> list[Any]:
    return conn.execute(
        "SELECT blob_id, box_id, filename, media_type FROM blob_uploads ORDER BY box_id"
    ).fetchall()


def stored_files(home: Path) -> list[str]:
    directory = home / "blobs"
    return sorted(os.listdir(directory)) if directory.exists() else []


def rejected(conn: sqlite3.Connection, home: Path, **kwargs: Any) -> str:
    """Return the MailError text of a put that must fail and write nothing."""
    with pytest.raises(mail.MailError) as error:
        put(conn, home, **kwargs)
    assert stored_files(home) == []
    assert rows(conn) == []
    return str(error.value)


def attach(blob_id: str) -> list[dict[str, Any]]:
    return [{"url": f"blob:sha256:{blob_id}"}]


def test_put_stores_one_file_named_by_its_sha256(conn, postoffice_home):
    blob_id = put(conn, postoffice_home)
    assert blob_id == hashlib.sha256(NOTES).hexdigest()
    assert (postoffice_home / "blobs" / blob_id).read_bytes() == NOTES
    assert rows(conn) == [(blob_id, "notes.md", "text/markdown", len(NOTES), "troy")]


def test_modes(conn, postoffice_home):
    directory = postoffice_home / "blobs"
    directory.mkdir(mode=0o755)
    os.chmod(directory, 0o755)
    blob_id = put(conn, postoffice_home)
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert stat.S_IMODE((directory / blob_id).stat().st_mode) == 0o600


def test_new_blobs_dir_is_0700(conn, postoffice_home):
    blob_id = put(conn, postoffice_home)
    directory = postoffice_home / "blobs"
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert stat.S_IMODE((directory / blob_id).stat().st_mode) == 0o600


def test_dedupe_keeps_one_file_one_row_and_every_uploader(conn, postoffice_home):
    first = put(conn, postoffice_home, box="troy")
    second = put(
        conn,
        postoffice_home,
        box="claude_desktop",
        filename="other.txt",
        media_type="text/plain",
    )
    assert first == second
    assert stored_files(postoffice_home) == [first]
    assert rows(conn) == [(first, "notes.md", "text/markdown", len(NOTES), "troy")]
    assert uploads(conn) == [
        (first, "claude_desktop", "other.txt", "text/plain"),
        (first, "troy", "notes.md", "text/markdown"),
    ]


def put_twice(conn: sqlite3.Connection, home: Path) -> str:
    """Upload NOTES as troy, then the same bytes as claude_desktop."""
    put(conn, home, box="troy")
    return put(
        conn, home, box="claude_desktop", filename="other.txt", media_type="text/plain"
    )


def test_every_uploader_can_send_and_get_its_own_metadata(conn, postoffice_home):
    blob_id = put_twice(conn, postoffice_home)
    own = {
        "troy": ("notes.md", "text/markdown"),
        "claude_desktop": ("other.txt", "text/plain"),
    }
    for box, (filename, media_type) in own.items():
        assert mail.blob_visible_to(conn, box, blob_id) == box
        meta, data = get(conn, postoffice_home, box, blob_id)
        assert data == NOTES
        assert meta == {
            "filename": filename,
            "media_type": media_type,
            "size_bytes": len(NOTES),
            "sender_box": box,
        }
        send(conn, box, to="claude_code", parts=attach(blob_id))
    assert mail.blob_visible_to(conn, "claude_code", blob_id) == "claude_desktop"


def test_outsider_errors_match_a_random_id(conn, postoffice_home):
    blob_id = put_twice(conn, postoffice_home)
    random_id = hashlib.sha256(ids.new_ulid().encode()).hexdigest()
    for value in (blob_id, random_id):
        assert mail.blob_visible_to(conn, "claude_code", value) is None
        with pytest.raises(mail.MailError) as got:
            get(conn, postoffice_home, "claude_code", value)
        assert str(got.value) == mail.NOT_FOUND
        with pytest.raises(mail.MailError) as sent:
            send(conn, "claude_code", to="troy", parts=attach(value))
        assert str(sent.value) == "part 1: unknown blob"


def test_recipient_sees_the_sending_uploaders_metadata(conn, postoffice_home):
    blob_id = put_twice(conn, postoffice_home)
    sent = send(conn, "claude_desktop", to="claude_code", parts=attach(blob_id))
    meta, _ = get(conn, postoffice_home, "claude_code", blob_id)
    assert meta == {
        "filename": "other.txt",
        "media_type": "text/plain",
        "size_bytes": len(NOTES),
        "sender_box": "claude_desktop",
    }
    with conn:
        envelope = mail.read(conn, "claude_code", sent["message_id"])
    assert envelope["parts"] == [
        {
            "url": f"blob:sha256:{blob_id}",
            "filename": "other.txt",
            "mediaType": "text/plain",
            "metadata": {"size_bytes": len(NOTES)},
        }
    ]


def test_a_forward_from_the_only_uploader_shows_its_metadata(conn, postoffice_home):
    blob_id = put(conn, postoffice_home, box="troy")
    send(conn, "troy", to="claude_code", parts=attach(blob_id))
    sent = send(conn, "claude_code", to="claude_desktop", parts=attach(blob_id))
    meta, _ = get(conn, postoffice_home, "claude_desktop", blob_id)
    assert (meta["filename"], meta["media_type"]) == ("notes.md", "text/markdown")
    assert meta["sender_box"] == "claude_code"
    with conn:
        part = mail.read(conn, "claude_desktop", sent["message_id"])["parts"][0]
    assert (part["filename"], part["mediaType"]) == ("notes.md", "text/markdown")


def test_a_forward_never_shows_another_uploaders_metadata(conn, postoffice_home):
    with conn:
        conn.execute("INSERT INTO boxes (box_id, display_name) VALUES ('ezra', 'E')")
    blob_id = put(conn, postoffice_home, box="troy", filename="layoffs-q3.md")
    put(
        conn,
        postoffice_home,
        box="claude_code",
        filename="guess.txt",
        media_type="text/plain",
    )
    send(conn, "claude_code", to="claude_desktop", parts=attach(blob_id))
    for box in ("claude_code", "ezra"):
        sent = send(conn, "claude_desktop", to=box, parts=attach(blob_id))
        with conn:
            envelope = mail.read(conn, box, sent["message_id"])
        assert envelope["parts"] == [
            {"url": f"blob:sha256:{blob_id}", "metadata": {"size_bytes": len(NOTES)}}
        ]
    meta, _ = get(conn, postoffice_home, "ezra", blob_id)
    assert meta == {
        "filename": blob_id,
        "media_type": blobs.UNNAMED_MEDIA_TYPE,
        "size_bytes": len(NOTES),
        "sender_box": "claude_desktop",
    }
    assert get(conn, postoffice_home, "claude_code", blob_id)[0]["filename"] == (
        "guess.txt"
    )
    # The forwarder received it from claude_code, an uploader, so sees its name.
    meta, _ = get(conn, postoffice_home, "claude_desktop", blob_id)
    assert (meta["filename"], meta["sender_box"]) == ("guess.txt", "claude_code")


def test_repeat_upload_replaces_only_that_boxs_metadata(conn, postoffice_home):
    blob_id = put_twice(conn, postoffice_home)
    put(
        conn, postoffice_home, box="troy", filename="renamed.txt", media_type="text/csv"
    )
    assert rows(conn) == [(blob_id, "notes.md", "text/markdown", len(NOTES), "troy")]
    assert uploads(conn) == [
        (blob_id, "claude_desktop", "other.txt", "text/plain"),
        (blob_id, "troy", "renamed.txt", "text/csv"),
    ]
    assert get(conn, postoffice_home, "troy", blob_id)[0]["filename"] == "renamed.txt"


def test_a_version_1_store_gets_an_upload_record_per_blob(postoffice_home):
    blob_id = hashlib.sha256(NOTES).hexdigest()
    conn = db.connect(postoffice_home)
    with conn:
        conn.execute("DROP TABLE blob_uploads")
        conn.execute(
            "INSERT INTO blobs (blob_id, filename, media_type, size_bytes,"
            " uploaded_by, created_at) VALUES (?, 'notes.md', 'text/markdown', ?,"
            " 'troy', '2026-01-01T00:00:00.000Z')",
            (blob_id, len(NOTES)),
        )
        conn.execute("PRAGMA user_version = 1")
    conn.close()
    (postoffice_home / "blobs").mkdir(mode=0o700)
    (postoffice_home / "blobs" / blob_id).write_bytes(NOTES)
    expected = [
        (blob_id, "troy", "notes.md", "text/markdown", "2026-01-01T00:00:00.000Z")
    ]

    def records(conn: sqlite3.Connection) -> list[Any]:
        return conn.execute(
            "SELECT blob_id, box_id, filename, media_type, created_at FROM blob_uploads"
        ).fetchall()

    conn = db.connect(postoffice_home)
    try:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        assert version == db.SCHEMA_VERSION
        assert records(conn) == expected
        assert get(conn, postoffice_home, "troy", blob_id)[1] == NOTES
        send(conn, "troy", to="claude_code", parts=attach(blob_id))
    finally:
        conn.close()
    conn = db.connect(postoffice_home)
    try:
        assert records(conn) == expected
    finally:
        conn.close()


def test_failed_rename_leaves_no_file(conn, postoffice_home, monkeypatch):
    blobs_path = str(postoffice_home / "blobs")

    def fail(*args: Any) -> None:
        raise PermissionError(13, "Permission denied", blobs_path)

    monkeypatch.setattr(os, "replace", fail)
    with pytest.raises(mail.MailError) as error:
        put(conn, postoffice_home)
    assert str(error.value) == blobs.STORE_UNAVAILABLE
    assert blobs_path not in str(error.value) and "Errno" not in str(error.value)
    blob_id = hashlib.sha256(NOTES).hexdigest()
    assert not (postoffice_home / "blobs" / blob_id).exists()
    assert stored_files(postoffice_home) == []
    assert rows(conn) == []


def test_put_into_a_broken_store_is_unavailable(conn, postoffice_home):
    (postoffice_home / "blobs").write_bytes(b"not a directory")
    with pytest.raises(mail.MailError) as error:
        put(conn, postoffice_home)
    assert str(error.value) == blobs.STORE_UNAVAILABLE
    assert error.value.__cause__ is None
    assert error.value.__suppress_context__ is True
    assert rows(conn) == []


def test_get_from_a_broken_store_is_unavailable(conn, postoffice_home):
    blob_id = put(conn, postoffice_home, box="troy")
    path = postoffice_home / "blobs" / blob_id
    os.unlink(path)
    path.mkdir()
    with pytest.raises(mail.MailError) as error:
        get(conn, postoffice_home, "troy", blob_id)
    assert str(error.value) == blobs.STORE_UNAVAILABLE
    assert error.value.__cause__ is None
    assert error.value.__suppress_context__ is True


def test_upload_over_the_cap_is_rejected(conn, postoffice_home):
    text = rejected(conn, postoffice_home, data=b"a" * (blobs.FILE_MAX_BYTES + 1))
    assert "5242880" in text and "5 MiB" in text
    assert not (postoffice_home / "blobs").exists()


def test_upload_at_the_cap_is_stored(conn, postoffice_home):
    assert blobs.FILE_MAX_BYTES == 5 * 1024 * 1024
    data = b"a" * blobs.FILE_MAX_BYTES
    blob_id = put(conn, postoffice_home, data=data)
    assert (postoffice_home / "blobs" / blob_id).stat().st_size == len(data)


@pytest.mark.parametrize(
    ("given", "stored"),
    [
        ("text/plain", "text/plain"),
        ("text/markdown", "text/markdown"),
        ("TEXT/Markdown", "text/markdown"),
        ("text/x-python", "text/x-python"),
        ("text/vnd.a+b", "text/vnd.a+b"),
        ("application/json", "application/json"),
        ("Application/JSON", "application/json"),
        ("application/yaml", "application/yaml"),
        ("application/x-yaml", "application/x-yaml"),
        ("application/toml", "application/toml"),
        ("application/xml", "application/xml"),
    ],
)
def test_media_types_accepted(conn, postoffice_home, given, stored):
    blob_id = put(conn, postoffice_home, media_type=given)
    assert rows(conn)[0][:3] == (blob_id, "notes.md", stored)


@pytest.mark.parametrize(
    "media_type",
    [
        "image/png",
        "text/plain; charset=utf-8",
        "text/plain;charset=utf-8",
        "text/",
        "text",
        "text/-x",
        " text/plain",
        "text/plain\n",
        "text/pl ain",
        "application/octet-stream",
        "application/json+x",
        "",
    ],
)
def test_media_types_rejected_with_the_allowed_list(conn, postoffice_home, media_type):
    text = rejected(conn, postoffice_home, media_type=media_type)
    for allowed in ALLOWED:
        assert allowed in text


@pytest.mark.parametrize(
    ("given", "stored"),
    [
        ("../../etc/passwd", "passwd"),
        ("dir/notes.md", "notes.md"),
        ("C:\\Users\\x\\notes.md", "notes.md"),
        ("a/b\\c.txt", "c.txt"),
        ("..notes", "..notes"),
        (".env.example", ".env.example"),
        ("x" * 255, "x" * 255),
        ("é" * 127, "é" * 127),
    ],
)
def test_filename_is_cut_to_its_base_name(conn, postoffice_home, given, stored):
    put(conn, postoffice_home, filename=given)
    assert rows(conn)[0][1] == stored


@pytest.mark.parametrize(
    "filename",
    [
        "..",
        ".",
        "",
        "a/..",
        "a/.",
        "dir/",
        "dir\\",
        "a\x00b",
        "a\nb",
        "a\x7fb",
        "x" * 256,
        "é" * 128,
        "\ud800.md",
    ],
)
def test_bad_filenames_are_rejected(conn, postoffice_home, filename):
    text = rejected(conn, postoffice_home, filename=filename)
    assert "filename" in text


def test_non_utf8_content_is_rejected(conn, postoffice_home):
    data = blobs.decode(base64.b64encode(b"\xff\xfe").decode(), "base64")
    assert data == b"\xff\xfe"
    assert "UTF-8" in rejected(conn, postoffice_home, data=data)


@pytest.mark.parametrize(
    ("data", "pattern"),
    [
        (f"token: {TOKEN}\n".encode(), "github_token"),
        (f"key:\n{PEM}\nabc\n".encode(), "private_key"),
    ],
)
def test_secrets_in_content_are_rejected(conn, postoffice_home, data, pattern):
    with pytest.raises(mail.SecretFound) as error:
        put(conn, postoffice_home, data=data)
    assert error.value.pattern == pattern
    assert TOKEN not in str(error.value) and PEM not in str(error.value)
    assert stored_files(postoffice_home) == []
    assert rows(conn) == []


def test_secret_in_filename_is_rejected(conn, postoffice_home):
    with pytest.raises(mail.SecretFound) as error:
        put(conn, postoffice_home, filename=f"dir/{TOKEN}.md")
    assert error.value.pattern == "github_token"
    assert stored_files(postoffice_home) == []


def test_empty_content_is_accepted(conn, postoffice_home):
    blob_id = put(conn, postoffice_home, data=b"")
    assert blob_id == hashlib.sha256(b"").hexdigest()
    assert rows(conn)[0][3] == 0


def test_decode():
    assert blobs.decode("héllo", "text") == "héllo".encode()
    assert blobs.decode(base64.b64encode(NOTES).decode(), "base64") == NOTES
    assert blobs.decode("", "base64") == b""


@pytest.mark.parametrize(
    ("content", "encoding", "message"),
    [
        ("not base64!", "base64", "base64"),
        ("YWJj\n", "base64", "base64"),
        ("YWJ", "base64", "base64"),
        ("é", "base64", "base64"),
        ("\ud800", "text", "UTF-8"),
        ("abc", "hex", "text or base64"),
        ("abc", "Text", "text or base64"),
    ],
)
def test_decode_rejects_bad_input(content, encoding, message):
    with pytest.raises(mail.MailError) as error:
        blobs.decode(content, encoding)
    assert message in str(error.value)


def test_visible_to_the_recipient_as_the_newest_sender(conn, postoffice_home):
    blob_id = put(conn, postoffice_home)
    assert mail.blob_visible_to(conn, "claude_desktop", blob_id) is None
    send(conn, "troy", to="claude_desktop", parts=attach(blob_id))
    assert mail.blob_visible_to(conn, "claude_desktop", blob_id) == "troy"
    send(conn, "troy", to="claude_code", parts=attach(blob_id))
    send(conn, "claude_code", to="claude_desktop", parts=attach(blob_id))
    assert mail.blob_visible_to(conn, "claude_desktop", blob_id) == "claude_code"


def test_visible_to_the_uploader(conn, postoffice_home):
    blob_id = put(conn, postoffice_home, box="troy")
    assert mail.blob_visible_to(conn, "troy", blob_id) == "troy"
    send(conn, "troy", to="claude_code", parts=attach(blob_id))
    send(conn, "claude_code", to="troy", parts=attach(blob_id))
    assert mail.blob_visible_to(conn, "troy", blob_id) == "claude_code"


def test_not_visible_to_others(conn, postoffice_home):
    blob_id = put(conn, postoffice_home, box="troy")
    other = put(conn, postoffice_home, data=b"other")
    send(conn, "troy", to="claude_desktop", parts=attach(blob_id))
    send(conn, "troy", to="claude_code", parts=attach(other))
    send(conn, "troy", to="claude_code", parts=[{"text": f"blob:sha256:{blob_id}"}])
    assert mail.blob_visible_to(conn, "claude_code", blob_id) is None
    # Sending a blob is not seeing it: claude_desktop neither uploaded nor
    # received this one. send refuses that now, so the sender is rewritten.
    sent_only = put(conn, postoffice_home, box="troy", data=b"sent only")
    sent = send(conn, "troy", to="claude_code", parts=attach(sent_only))
    with conn:
        conn.execute(
            "UPDATE messages SET sender_box = 'claude_desktop' WHERE message_id = ?",
            (sent["message_id"],),
        )
    assert mail.blob_visible_to(conn, "claude_desktop", sent_only) is None


def test_message_to_oneself_counts_as_a_delivery(conn, postoffice_home):
    blob_id = put(conn, postoffice_home, box="troy")
    send(conn, "troy", to="claude_code", parts=attach(blob_id))
    assert mail.blob_visible_to(conn, "claude_code", blob_id) == "troy"
    send(conn, "claude_code", to="claude_code", parts=attach(blob_id))
    assert mail.blob_visible_to(conn, "claude_code", blob_id) == "claude_code"


@pytest.mark.parametrize(
    "blob_id",
    [
        None,
        123,
        "xyz",
        "",
        hashlib.sha256(b"never stored").hexdigest(),
        hashlib.sha256(NOTES).hexdigest().upper(),
        hashlib.sha256(NOTES).hexdigest()[:63],
        hashlib.sha256(NOTES).hexdigest() + "\n",
        f"blob:sha256:{hashlib.sha256(NOTES).hexdigest()}",
    ],
)
def test_malformed_or_unknown_ids_are_never_visible(conn, postoffice_home, blob_id):
    put(conn, postoffice_home, box="troy")
    assert mail.blob_visible_to(conn, "troy", blob_id) is None


def test_get_returns_the_stored_metadata_and_bytes(conn, postoffice_home):
    blob_id = put(conn, postoffice_home, box="troy", filename="../a/notes.md")
    parts = [{"url": f"blob:sha256:{blob_id}", "filename": "x.txt"}]
    send(conn, "troy", to="claude_desktop", parts=parts)
    meta, data = get(conn, postoffice_home, "claude_desktop", blob_id)
    assert data == NOTES
    assert meta == {
        "filename": "notes.md",
        "media_type": "text/markdown",
        "size_bytes": len(NOTES),
        "sender_box": "troy",
    }
    assert get(conn, postoffice_home, "troy", blob_id)[0]["sender_box"] == "troy"


def test_get_refusals_share_the_not_found_error(conn, postoffice_home):
    blob_id = put(conn, postoffice_home, box="troy")
    missing = put(conn, postoffice_home, box="claude_code", data=b"gone")
    os.unlink(postoffice_home / "blobs" / missing)
    refusals: list[tuple[str, Any]] = [
        ("claude_code", blob_id),
        ("claude_code", hashlib.sha256(ids.new_ulid().encode()).hexdigest()),
        ("claude_code", "xyz"),
        ("claude_code", 123),
        ("claude_code", missing),
    ]
    for box, value in refusals:
        with pytest.raises(mail.MailError) as error:
            get(conn, postoffice_home, box, value)
        assert str(error.value) == mail.NOT_FOUND
