import hashlib
import hmac
import re
import sqlite3

import pytest

from postoffice import audit, auth, db

TOKEN_PATTERN = re.compile(r"po_[A-Za-z0-9_-]{43}")


@pytest.fixture
def conn(tmp_path):
    conn = db.connect(tmp_path)
    yield conn
    conn.close()


def issue(
    conn: sqlite3.Connection, box_id: str = "claude_code", label: str | None = None
) -> str:
    with conn:
        return auth.issue_token(conn, box_id, label)


def test_issue_token_format_and_uniqueness(conn):
    first = issue(conn)
    second = issue(conn)
    assert TOKEN_PATTERN.fullmatch(first)
    assert TOKEN_PATTERN.fullmatch(second)
    assert first != second


def test_issue_stores_only_the_sha256_hex(conn):
    token = issue(conn, label="stdio")
    rows = conn.execute(
        "SELECT token_hash, box_id, label, created_at, revoked_at FROM credentials"
    ).fetchall()
    assert len(rows) == 1
    token_hash, box_id, label, created_at, revoked_at = rows[0]
    assert token_hash == hashlib.sha256(token.encode()).hexdigest()
    assert (box_id, label, revoked_at) == ("claude_code", "stdio", None)
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z", created_at)


def test_issue_without_label_stores_null(conn):
    issue(conn)
    assert conn.execute("SELECT label FROM credentials").fetchone()[0] is None


def test_raw_token_is_in_no_file_of_the_data_home(tmp_path, conn):
    token = issue(conn)
    with conn:
        audit.record(conn, None, "admin_issue_token", detail="box=claude_code")
    # The connection is still open, so the WAL holds the new pages.
    assert (tmp_path / "postoffice.db-wal").is_file()
    files = [path for path in tmp_path.rglob("*") if path.is_file()]
    assert files
    for path in files:
        assert token.encode() not in path.read_bytes(), path
    for row in conn.execute("SELECT * FROM audit_log"):
        for column in row:
            assert token not in str(column)


def test_issue_for_unknown_box_is_refused(conn):
    with pytest.raises(auth.AuthError, match="unknown box: no_such_box"):
        issue(conn, "no_such_box")
    assert conn.execute("SELECT COUNT(*) FROM credentials").fetchone()[0] == 0


def test_issue_for_invalid_box_id_is_refused(conn):
    with pytest.raises(auth.AuthError, match="invalid box id: Bad!"):
        issue(conn, "Bad!")
    assert conn.execute("SELECT COUNT(*) FROM credentials").fetchone()[0] == 0


def test_second_issue_keeps_the_first_live(conn):
    first = issue(conn)
    second = issue(conn)
    assert auth.resolve_caller(conn, first) == "claude_code"
    assert auth.resolve_caller(conn, second) == "claude_code"


def test_resolve_live_token(conn):
    token = issue(conn)
    assert auth.resolve_caller(conn, token) == "claude_code"


def test_resolve_unknown_empty_and_non_string(conn):
    issue(conn)
    assert auth.resolve_caller(conn, "po_" + "A" * 43) is None
    assert auth.resolve_caller(conn, "") is None
    assert auth.resolve_caller(conn, None) is None
    assert auth.resolve_caller(conn, 12345) is None
    assert auth.resolve_caller(conn, "\ud800") is None


def test_resolve_after_revoke(conn):
    token = issue(conn)
    with conn:
        box_id, prefix = auth.revoke(conn, auth.hash_token(token)[:8])
    assert (box_id, prefix) == ("claude_code", auth.hash_token(token)[:8])
    assert auth.resolve_caller(conn, token) is None


def test_resolve_after_box_set_inactive(conn):
    token = issue(conn)
    with conn:
        conn.execute("UPDATE boxes SET active = 0 WHERE box_id = 'claude_code'")
    assert auth.resolve_caller(conn, token) is None


def test_resolve_uses_compare_digest(conn, monkeypatch):
    token = issue(conn)
    calls = []

    def refuse(a, b):
        calls.append((a, b))
        return False

    monkeypatch.setattr(hmac, "compare_digest", refuse)
    assert auth.resolve_caller(conn, token) is None
    assert calls == [(auth.hash_token(token), auth.hash_token(token))]


def test_resolve_writes_no_audit_row(conn):
    token = issue(conn)
    auth.resolve_caller(conn, token)
    auth.resolve_caller(conn, "po_unknown")
    assert conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == 0


def test_auth_fail_row_holds_no_token_material(conn):
    presented = "po_" + "B" * 43
    assert auth.resolve_caller(conn, presented) is None
    with conn:
        audit.record(conn, None, "auth_fail", detail="unknown token")
    rows = conn.execute("SELECT * FROM audit_log").fetchall()
    assert len(rows) == 1
    _, _, box_id, action, message_id, detail = rows[0]
    assert (box_id, action, message_id, detail) == (
        None,
        "auth_fail",
        None,
        "unknown token",
    )
    for column in rows[0]:
        assert presented not in str(column)
        assert auth.hash_token(presented) not in str(column)


def test_audit_record_joins_the_callers_transaction(conn):
    try:
        with conn:
            audit.record(conn, None, "admin_tokens")
            raise RuntimeError("roll back")
    except RuntimeError:
        pass
    assert conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == 0


def insert_credential(
    conn: sqlite3.Connection, token_hash: str, revoked_at: str | None = None
) -> None:
    with conn:
        conn.execute(
            "INSERT INTO credentials (token_hash, box_id, created_at, revoked_at)"
            " VALUES (?, 'troy', ?, ?)",
            (token_hash, db.utc_now(), revoked_at),
        )


def revoked_column(conn: sqlite3.Connection) -> list[tuple[str, str | None]]:
    return conn.execute(
        "SELECT token_hash, revoked_at FROM credentials ORDER BY token_hash"
    ).fetchall()


@pytest.mark.parametrize(
    ("prefix", "message"),
    [
        ("abcdef1", "at least 8 characters"),
        ("abcdefgh", "must be hex"),
        ("abcdef12 ", "must be hex"),
        ("99999999", "no credential matches"),
        ("abcdef12", "ambiguous prefix"),
        ("ABCDEF12", "ambiguous prefix"),
        ("11112222", "already revoked"),
    ],
)
def test_revoke_refusals_change_nothing(conn, prefix, message):
    insert_credential(conn, "abcdef12" + "0" * 56)
    insert_credential(conn, "abcdef12" + "1" * 56)
    insert_credential(
        conn, "11112222" + "0" * 56, revoked_at="2026-01-01T00:00:00.000Z"
    )
    before = revoked_column(conn)
    with pytest.raises(auth.AuthError, match=message), conn:
        auth.revoke(conn, prefix)
    assert revoked_column(conn) == before


@pytest.mark.parametrize(
    "argument",
    ["abc", "po_Q7kZ2mXv9TfR4bLw8NcY1hJd6GpS3aUe5VoK0iEq_Hn"],
    ids=["too-short", "not-hex"],
)
def test_revoke_refusal_message_omits_the_argument(conn, argument):
    with pytest.raises(auth.AuthError) as excinfo:
        auth.revoke(conn, argument)
    assert argument not in str(excinfo.value)
    assert argument.lower() not in str(excinfo.value)


def test_revoke_unique_prefix_revokes_exactly_one(conn):
    insert_credential(conn, "abcdef12" + "0" * 56)
    insert_credential(conn, "abcdef13" + "0" * 56)
    with conn:
        assert auth.revoke(conn, "ABCDEF12") == ("troy", "abcdef12")
    revoked = dict(revoked_column(conn))
    assert revoked["abcdef12" + "0" * 56] is not None
    assert revoked["abcdef13" + "0" * 56] is None
