import os
import re
import sqlite3
import stat
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from postoffice import config, db

TABLES = {
    "boxes",
    "repos",
    "credentials",
    "messages",
    "deliveries",
    "blobs",
    "blob_uploads",
    "access_requests",
    "audit_log",
    "screenings",
    "allowed_recipients",
    "settings",
    "screening_reviews",
}
SCREENINGS_COLUMNS = [
    "message_id",
    "status",
    "rules",
    "reason",
    "rules_sha256",
    "model",
    "screened_at",
    "decided_by",
    "decided_at",
]


def test_connect_creates_store(tmp_path):
    home = tmp_path / "store"
    conn = db.connect(home)
    assert (home / "postoffice.db").is_file()
    names = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }
    assert TABLES <= names
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
    assert not (home / "blobs").exists()
    conn.close()


def test_reconnect_is_idempotent(tmp_path):
    db.connect(tmp_path).close()
    conn = db.connect(tmp_path)
    assert conn.execute("SELECT COUNT(*) FROM boxes").fetchone()[0] == 3
    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
    conn.close()


def test_seed_is_not_reapplied(tmp_path):
    conn = db.connect(tmp_path)
    with conn:
        conn.execute("DELETE FROM boxes WHERE box_id = 'troy'")
    conn.close()
    conn = db.connect(tmp_path)
    assert conn.execute("SELECT COUNT(*) FROM boxes").fetchone()[0] == 2
    conn.close()


def test_seed_boxes(tmp_path):
    conn = db.connect(tmp_path)
    rows = conn.execute(
        "SELECT box_id, display_name, active, notify_kind FROM boxes ORDER BY box_id"
    ).fetchall()
    assert rows == [
        ("claude_code", "Claude Code", 1, "none"),
        ("claude_desktop", "Claude Desktop", 1, "none"),
        ("troy", "Troy", 1, "none"),
    ]
    conn.close()


def test_repos_description_is_nullable_text(tmp_path):
    conn = db.connect(tmp_path)
    columns = {row[1]: row for row in conn.execute("PRAGMA table_info(repos)")}
    _, _, col_type, notnull, _, _ = columns["description"]
    assert col_type == "TEXT"
    assert notnull == 0
    with conn:
        conn.execute("INSERT INTO repos (repo_id, path) VALUES ('demo', '/srv/demo')")
    row = conn.execute("SELECT description FROM repos WHERE repo_id = 'demo'")
    assert row.fetchone()[0] is None
    conn.close()


def test_new_store_repos_have_active_flag(tmp_path):
    conn = db.connect(tmp_path)
    columns = {row[1]: row for row in conn.execute("PRAGMA table_info(repos)")}
    _, _, col_type, notnull, default, _ = columns["active"]
    assert (col_type, notnull, default) == ("INTEGER", 1, "1")
    conn.close()


# The repos table as version 2 stores have it, before the active flag.
VERSION_2_REPOS = """
CREATE TABLE repos (
  repo_id       TEXT PRIMARY KEY,
  path          TEXT NOT NULL,
  remote        TEXT,
  description   TEXT
);
"""


def version_2_store(home: Path, *, with_active: bool = False) -> None:
    """Build a version-2 store by hand, with one repo row."""
    home.mkdir(mode=0o700)
    conn = sqlite3.connect(home / "postoffice.db")
    repos = VERSION_2_REPOS
    if with_active:
        repos = repos.replace(
            "description   TEXT\n",
            "description   TEXT,\n  active        INTEGER NOT NULL DEFAULT 1\n",
        )
    conn.executescript(
        f"{repos}\nINSERT INTO repos (repo_id, path, remote, description)"
        " VALUES ('demo', '/srv/demo', 'https://example.com/demo.git', 'Demo');"
        "\nPRAGMA user_version = 2;"
    )
    conn.close()


@pytest.mark.parametrize("with_active", [False, True])
def test_version_2_store_migrates_to_active_repos(tmp_path, with_active):
    home = tmp_path / "store"
    version_2_store(home, with_active=with_active)
    conn = db.connect(home)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
        assert db.SCHEMA_VERSION == 7
        rows = conn.execute(
            "SELECT repo_id, path, remote, description, active FROM repos"
        ).fetchall()
        assert rows == [
            ("demo", "/srv/demo", "https://example.com/demo.git", "Demo", 1)
        ]
    finally:
        conn.close()
    conn = db.connect(home)
    try:
        assert conn.execute("SELECT active FROM repos").fetchall() == [(1,)]
    finally:
        conn.close()


def screenings_columns(conn: sqlite3.Connection) -> list[str]:
    return [row[1] for row in conn.execute("PRAGMA table_info(screenings)")]


def test_new_store_has_the_screenings_table(tmp_path):
    conn = db.connect(tmp_path)
    try:
        assert screenings_columns(conn) == SCREENINGS_COLUMNS
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
    finally:
        conn.close()


def test_version_3_store_gains_the_screenings_table(tmp_path):
    conn = db.connect(tmp_path)
    with conn:
        conn.execute("DROP TABLE screenings")
        conn.execute("INSERT INTO repos (repo_id, path) VALUES ('demo', '/srv/demo')")
        conn.execute("PRAGMA user_version = 3")
    before = {
        table: conn.execute(f"SELECT * FROM {table}").fetchall()
        for table in ("boxes", "repos", "audit_log")
    }
    conn.close()
    conn = db.connect(tmp_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
        assert screenings_columns(conn) == SCREENINGS_COLUMNS
        for table, rows in before.items():
            assert conn.execute(f"SELECT * FROM {table}").fetchall() == rows
    finally:
        conn.close()


def settings_columns(conn: sqlite3.Connection) -> list[str]:
    return [row[1] for row in conn.execute("PRAGMA table_info(settings)")]


def test_new_store_has_the_settings_table(tmp_path):
    conn = db.connect(tmp_path)
    try:
        assert settings_columns(conn) == ["key", "value"]
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
    finally:
        conn.close()


def test_version_4_store_gains_the_settings_table(tmp_path):
    conn = db.connect(tmp_path)
    with conn:
        conn.execute("DROP TABLE settings")
        conn.execute("INSERT INTO repos (repo_id, path) VALUES ('demo', '/srv/demo')")
        conn.execute("PRAGMA user_version = 4")
    before = {
        table: conn.execute(f"SELECT * FROM {table}").fetchall()
        for table in ("boxes", "repos", "screenings", "audit_log")
    }
    conn.close()
    conn = db.connect(tmp_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
        assert settings_columns(conn) == ["key", "value"]
        for table, rows in before.items():
            assert conn.execute(f"SELECT * FROM {table}").fetchall() == rows
    finally:
        conn.close()


def screening_reviews_columns(conn: sqlite3.Connection) -> list[str]:
    return [row[1] for row in conn.execute("PRAGMA table_info(screening_reviews)")]


def test_new_store_has_version_7_and_the_screening_reviews_table(tmp_path):
    conn = db.connect(tmp_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 7
        assert screening_reviews_columns(conn) == [
            "message_id",
            "mark",
            "note",
            "reviewed_at",
        ]
    finally:
        conn.close()


def test_version_6_store_gains_the_screening_reviews_table(tmp_path):
    conn = db.connect(tmp_path)
    with conn:
        conn.execute("DROP TABLE screening_reviews")
        conn.execute(
            "INSERT INTO boxes (box_id, display_name, door) VALUES ('duet', 'Duet',"
            " 'tunnel')"
        )
        conn.execute(
            "INSERT INTO messages (message_id, thread_id, sender_box, origin, kind,"
            " summary, parts_json, created_at) VALUES ('m1', 'm1', 'duet', 'agent',"
            " 'note', 'hi', '[]', '2026-01-01T00:00:00.000Z')"
        )
        conn.execute(
            "INSERT INTO screenings (message_id, status, rules, screened_at)"
            " VALUES ('m1', 'flagged', '[\"R1\"]', '2026-01-01T00:00:01.000Z')"
        )
        conn.execute(
            "INSERT INTO audit_log (at, action, message_id, detail) VALUES"
            " ('2026-01-01T00:00:01.000Z', 'postmaster_screen', 'm1', 'status=flagged')"
        )
        conn.execute("PRAGMA user_version = 6")
    before = {
        table: conn.execute(f"SELECT * FROM {table}").fetchall()
        for table in ("boxes", "messages", "screenings", "audit_log")
    }
    conn.close()
    conn = db.connect(tmp_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 7
        assert screening_reviews_columns(conn) == [
            "message_id",
            "mark",
            "note",
            "reviewed_at",
        ]
        assert conn.execute("SELECT * FROM screening_reviews").fetchall() == []
        for table, rows in before.items():
            assert conn.execute(f"SELECT * FROM {table}").fetchall() == rows
    finally:
        conn.close()


def test_active_column_check_runs_under_the_write_lock(tmp_path, monkeypatch):
    home = tmp_path / "store"
    version_2_store(home)
    held: list[bool] = []
    has_column = db._has_column

    def spy(conn: sqlite3.Connection, table: str, column: str) -> bool:
        held.append(conn.in_transaction)
        return has_column(conn, table, column)

    monkeypatch.setattr(db, "_has_column", spy)
    db.connect(home).close()
    assert held == [True, True]


def version_5_store(home: Path) -> None:
    """Build a version-5 store: no boxes.door column and no allowed_recipients."""
    conn = db.connect(home)
    with conn:
        conn.execute("INSERT INTO repos (repo_id, path) VALUES ('demo', '/srv/demo')")
        conn.execute(
            "INSERT INTO boxes (box_id, display_name, active) VALUES ('old', 'Old', 0)"
        )
        conn.execute(
            "INSERT INTO credentials (token_hash, box_id, created_at)"
            " VALUES ('ab', 'troy', '2026-01-01T00:00:00.000Z')"
        )
        conn.execute(
            "INSERT INTO audit_log (at, action) VALUES ('2026-01-01T00:00:00.000Z', 'x')"
        )
        conn.execute("DROP TABLE allowed_recipients")
        conn.execute("ALTER TABLE boxes DROP COLUMN door")
        conn.execute("PRAGMA user_version = 5")
    conn.close()


def snapshot(conn: sqlite3.Connection) -> dict[str, list[Any]]:
    """Return every row of each table version 5 has, boxes without the door."""
    tables = sorted(TABLES - {"boxes", "allowed_recipients"})
    rows = {
        table: conn.execute(f"SELECT * FROM {table}").fetchall() for table in tables
    }
    rows["boxes"] = conn.execute(
        "SELECT box_id, display_name, card_json, notify_kind, notify_target, active"
        " FROM boxes ORDER BY box_id"
    ).fetchall()
    return rows


def boxes_columns(conn: sqlite3.Connection) -> dict[str, Any]:
    return {row[1]: row for row in conn.execute("PRAGMA table_info(boxes)")}


def test_new_store_has_the_door_column(tmp_path):
    conn = db.connect(tmp_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
        _, _, col_type, notnull, default, _ = boxes_columns(conn)["door"]
        assert (col_type, notnull, default) == ("TEXT", 1, "'internal'")
        assert conn.execute("SELECT DISTINCT door FROM boxes").fetchall() == [
            ("internal",)
        ]
        assert conn.execute("SELECT * FROM allowed_recipients").fetchall() == []
    finally:
        conn.close()


def test_version_5_store_migrates_to_doors(tmp_path):
    version_5_store(tmp_path)
    conn = sqlite3.connect(tmp_path / "postoffice.db")
    assert "door" not in boxes_columns(conn)
    before = snapshot(conn)
    conn.close()
    conn = db.connect(tmp_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
        doors = conn.execute("SELECT box_id, door FROM boxes ORDER BY box_id")
        assert doors.fetchall() == [
            ("claude_code", "internal"),
            ("claude_desktop", "internal"),
            ("old", "internal"),
            ("troy", "internal"),
        ]
        assert conn.execute("SELECT * FROM allowed_recipients").fetchall() == []
        assert snapshot(conn) == before
    finally:
        conn.close()


def test_door_column_check_runs_under_the_write_lock(tmp_path, monkeypatch):
    version_5_store(tmp_path)
    held: list[tuple[str, bool]] = []
    has_column = db._has_column

    def spy(conn: sqlite3.Connection, table: str, column: str) -> bool:
        held.append((table, conn.in_transaction))
        return has_column(conn, table, column)

    monkeypatch.setattr(db, "_has_column", spy)
    db.connect(tmp_path).close()
    assert held == [("boxes", True)]


def test_two_connections_upgrade_a_version_5_store_at_once(tmp_path, monkeypatch):
    """The second reads version 5, then waits for the first's lock and its column."""
    version_5_store(tmp_path)
    first_in_lock = threading.Event()
    has_column = db._has_column

    def slow(conn: sqlite3.Connection, table: str, column: str) -> bool:
        if not first_in_lock.is_set():
            first_in_lock.set()
            time.sleep(0.5)
        return has_column(conn, table, column)

    monkeypatch.setattr(db, "_has_column", slow)
    errors: list[sqlite3.Error] = []

    def upgrade() -> None:
        try:
            db.connect(tmp_path).close()
        except sqlite3.Error as error:
            errors.append(error)

    first = threading.Thread(target=upgrade)
    first.start()
    assert first_in_lock.wait(5)
    second = threading.Thread(target=upgrade)
    second.start()
    first.join(10)
    second.join(10)
    assert errors == []
    conn = db.connect(tmp_path)
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
        assert "door" in boxes_columns(conn)
    finally:
        conn.close()


def test_messages_task_id_is_nullable_text_and_indexed(tmp_path):
    conn = db.connect(tmp_path)
    names = [row[1] for row in conn.execute("PRAGMA table_info(messages)")]
    assert names.index("task_id") == names.index("parts_json") + 1
    columns = {row[1]: row for row in conn.execute("PRAGMA table_info(messages)")}
    _, _, col_type, notnull, _, _ = columns["task_id"]
    assert col_type == "TEXT"
    assert notnull == 0
    indexed = {
        row[2]
        for index in conn.execute("PRAGMA index_list(messages)")
        for row in conn.execute(f"PRAGMA index_info({index[1]})")
    }
    assert "task_id" in indexed
    conn.close()


def test_audit_log_is_append_only(tmp_path):
    conn = db.connect(tmp_path)
    with conn:
        conn.execute(
            "INSERT INTO audit_log (at, box_id, action, detail) VALUES (?, ?, ?, ?)",
            (db.utc_now(), "troy", "send", "original"),
        )
    before = conn.execute("SELECT * FROM audit_log").fetchall()
    assert len(before) == 1

    with pytest.raises(sqlite3.DatabaseError), conn:
        conn.execute("UPDATE audit_log SET detail = 'changed'")
    with pytest.raises(sqlite3.DatabaseError), conn:
        conn.execute("DELETE FROM audit_log")
    with pytest.raises(sqlite3.DatabaseError), conn:
        conn.execute(
            "INSERT OR REPLACE INTO audit_log (id, at, action, detail)"
            " VALUES (?, ?, ?, ?)",
            (before[0][0], db.utc_now(), "send", "forged"),
        )

    assert conn.execute("SELECT * FROM audit_log").fetchall() == before
    conn.close()


def insert_audit(
    conn: sqlite3.Connection, verb: str = "INSERT", audit_id: int | None = None
) -> int:
    with conn:
        cursor = conn.execute(
            f"{verb} INTO audit_log (id, at, action) VALUES (?, ?, ?)",
            (audit_id, db.utc_now(), "send"),
        )
    assert cursor.lastrowid is not None
    return cursor.lastrowid


def test_audit_log_rejects_non_positive_ids(tmp_path):
    conn = db.connect(tmp_path)
    first = insert_audit(conn)
    assert first > 0
    before = conn.execute("SELECT * FROM audit_log").fetchall()

    for verb, audit_id in [("INSERT", -1), ("INSERT", 0), ("INSERT OR REPLACE", -1)]:
        with pytest.raises(sqlite3.DatabaseError, match="id must be positive"):
            insert_audit(conn, verb, audit_id)
        assert conn.execute("SELECT * FROM audit_log").fetchall() == before

    second = insert_audit(conn)
    assert second > first > 0
    conn.close()


def test_connect_restores_positive_id_trigger(tmp_path):
    conn = db.connect(tmp_path)
    triggers = {
        row[0]
        for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'")
    }
    assert triggers == {
        "audit_log_no_update",
        "audit_log_no_delete",
        "audit_log_no_replace",
        "audit_log_positive_id",
    }
    with conn:
        conn.execute("DROP TRIGGER audit_log_positive_id")
    conn.close()

    conn = db.connect(tmp_path)
    with pytest.raises(sqlite3.DatabaseError, match="id must be positive"):
        insert_audit(conn, audit_id=-1)
    assert conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == 0
    conn.close()


@pytest.fixture
def umask() -> Iterator[None]:
    """Restore the process umask after a test changes it."""
    old = os.umask(0o022)
    try:
        yield
    finally:
        os.umask(old)


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def journal(home: Path) -> list[Path]:
    return [home / "postoffice.db-wal", home / "postoffice.db-shm"]


def test_new_store_is_owner_only_with_loose_umask(tmp_path, umask):
    os.umask(0o000)
    home = tmp_path / "a" / "store"
    db.connect(home).close()
    assert mode(home) == 0o700
    assert mode(home / "postoffice.db") == 0o600
    assert mode(tmp_path / "a") == 0o777


def test_new_store_is_owner_only_with_strict_umask(tmp_path, umask):
    os.umask(0o277)
    home = tmp_path / "store"
    conn = db.connect(home)
    assert mode(home) == 0o700
    assert mode(home / "postoffice.db") == 0o600
    assert conn.execute("SELECT COUNT(*) FROM boxes").fetchone()[0] == 3
    conn.close()


def test_wal_and_shm_are_owner_only_after_write(tmp_path, umask):
    os.umask(0o000)
    conn = db.connect(tmp_path)
    with conn:
        conn.execute("INSERT INTO repos (repo_id, path) VALUES ('demo', '/srv/demo')")
    for path in journal(tmp_path):
        assert path.is_file()
        assert mode(path) == 0o600
    conn.close()


def test_connect_tightens_existing_loose_store(tmp_path):
    first = db.connect(tmp_path)
    files = [tmp_path / "postoffice.db", *journal(tmp_path)]
    tmp_path.chmod(0o755)
    for path in files:
        path.chmod(0o644)
    conn = db.connect(tmp_path)
    assert mode(tmp_path) == 0o700
    for path in files:
        assert mode(path) == 0o600
    assert conn.execute("SELECT COUNT(*) FROM boxes").fetchone()[0] == 3
    conn.close()
    first.close()


def test_database_is_owner_only_before_sqlite_opens_it(tmp_path, monkeypatch, umask):
    os.umask(0o000)
    real_connect = sqlite3.connect
    seen: list[int] = []

    def recording_connect(database: Path) -> sqlite3.Connection:
        assert database.is_file()
        seen.append(mode(database))
        return real_connect(database)

    monkeypatch.setattr(sqlite3, "connect", recording_connect)
    db.connect(tmp_path / "store").close()
    assert seen == [0o600]


def test_failed_home_chmod_raises(tmp_path, monkeypatch):
    def deny(path: str | os.PathLike[str], mode: int) -> None:
        raise PermissionError(f"chmod {path}")

    monkeypatch.setattr(os, "chmod", deny)
    with pytest.raises(PermissionError):
        db.connect(tmp_path / "store")
    assert not (tmp_path / "store" / "postoffice.db").exists()


def test_failed_journal_chmod_raises_and_closes(tmp_path, monkeypatch):
    real_chmod = os.chmod
    real_connect = sqlite3.connect
    opened: list[sqlite3.Connection] = []

    def deny_wal(path: str | os.PathLike[str], mode: int) -> None:
        if str(path).endswith("-wal") and os.path.exists(path):
            raise PermissionError(f"chmod {path}")
        real_chmod(path, mode)

    def recording_connect(database: Path) -> sqlite3.Connection:
        opened.append(real_connect(database))
        return opened[-1]

    monkeypatch.setattr(os, "chmod", deny_wal)
    monkeypatch.setattr(sqlite3, "connect", recording_connect)
    with pytest.raises(PermissionError):
        db.connect(tmp_path)
    assert len(opened) == 1
    with pytest.raises(sqlite3.ProgrammingError):
        opened[0].execute("SELECT 1")


def test_connect_without_argument_uses_postoffice_home(tmp_path):
    assert config.data_home() == tmp_path
    db.connect().close()
    assert (tmp_path / "postoffice.db").is_file()


def make_checkout(root: Path, git: str | None = "folder") -> Path:
    """Lay out `<root>/src/postoffice` with pyproject.toml and, unless None, .git."""
    package = root / "src" / "postoffice"
    package.mkdir(parents=True)
    (root / "pyproject.toml").write_text("[project]\n")
    if git == "folder":
        (root / ".git").mkdir()
    elif git == "file":
        (root / ".git").write_text("gitdir: /elsewhere/.git/worktrees/x\n")
    return package


def test_checkout_root_with_a_git_folder(tmp_path):
    assert config.checkout_root(make_checkout(tmp_path)) == tmp_path


def test_checkout_root_with_a_git_file_as_in_a_worktree(tmp_path):
    assert config.checkout_root(make_checkout(tmp_path, git="file")) == tmp_path


def test_checkout_root_without_git_is_none(tmp_path):
    assert config.checkout_root(make_checkout(tmp_path, git=None)) is None


def test_checkout_root_without_pyproject_is_none(tmp_path):
    package = make_checkout(tmp_path)
    (tmp_path / "pyproject.toml").unlink()
    assert config.checkout_root(package) is None


def test_checkout_root_of_an_installed_package_is_none(tmp_path):
    package = tmp_path / "lib" / "python3.12" / "site-packages" / "postoffice"
    package.mkdir(parents=True)
    # Even with both markers two levels up, site-packages is not a checkout.
    (tmp_path / "lib" / "python3.12" / "pyproject.toml").write_text("")
    (tmp_path / "lib" / "python3.12" / ".git").mkdir()
    assert config.checkout_root(package) is None


def test_checkout_root_creates_nothing(tmp_path):
    package = make_checkout(tmp_path)
    before = sorted(tmp_path.rglob("*"))
    config.checkout_root(package)
    assert sorted(tmp_path.rglob("*")) == before


def test_data_home_in_a_checkout_is_its_data_folder(tmp_path, monkeypatch):
    monkeypatch.delenv("POSTOFFICE_HOME")
    monkeypatch.setattr(config, "checkout_root", lambda package_dir: tmp_path)
    assert config.data_home() == tmp_path / "data"
    assert not (tmp_path / "data").exists()


def test_postoffice_home_wins_over_the_checkout(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "checkout_root", lambda package_dir: tmp_path)
    monkeypatch.setenv("POSTOFFICE_HOME", str(tmp_path / "elsewhere"))
    assert config.data_home() == tmp_path / "elsewhere"


def test_data_home_outside_a_checkout_is_home_postoffice(monkeypatch):
    monkeypatch.delenv("POSTOFFICE_HOME")
    monkeypatch.setattr(config, "checkout_root", lambda package_dir: None)
    assert config.data_home() == Path.home() / "PostOffice"


def test_data_home_ignores_empty_variable(tmp_path, monkeypatch):
    monkeypatch.setenv("POSTOFFICE_HOME", "")
    monkeypatch.setattr(config, "checkout_root", lambda package_dir: None)
    assert config.data_home() == Path.home() / "PostOffice"
    monkeypatch.setattr(config, "checkout_root", lambda package_dir: tmp_path)
    assert config.data_home() == tmp_path / "data"


def test_data_home_of_this_checkout_is_its_data_folder(monkeypatch):
    monkeypatch.delenv("POSTOFFICE_HOME")
    data = Path(__file__).resolve().parent.parent / "data"
    existed = data.exists()
    assert config.data_home() == data
    assert data.exists() == existed


def test_utc_now_format():
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z", db.utc_now())
