"""`postoffice glance`: troy's line, the unreviewed flagged letters and those to sign."""

import json
import os
import sqlite3
import stat
import subprocess
from contextlib import closing
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from postoffice import audit, cli, db, glance, window
from tests.helpers import POSTOFFICE, send

PORT = 7312
KEY = "test-launch-key"
BASE = f"http://127.0.0.1:{PORT}"
EMPTY = '{"in_line": 0, "flagged": 0, "to_sign": 0}\n'


def screen(
    conn: sqlite3.Connection, message_id: str, status: str, rules: str = "[]"
) -> None:
    with conn:
        conn.execute(
            "INSERT INTO screenings (message_id, status, rules) VALUES (?, ?, ?)",
            (message_id, status, rules),
        )


def review(conn: sqlite3.Connection, message_id: str, mark: str) -> None:
    with conn:
        conn.execute(
            "INSERT INTO screening_reviews (message_id, mark, reviewed_at)"
            " VALUES (?, ?, ?)",
            (message_id, mark, db.utc_now()),
        )


def ack_all(conn: sqlite3.Connection, message_id: str, acked_at: str) -> None:
    with conn:
        conn.execute(
            "UPDATE deliveries SET acked_at = ? WHERE message_id = ?",
            (acked_at, message_id),
        )


def counts(home: Path) -> dict[str, int]:
    with closing(window.read_only(home)) as connection:
        return glance.counts(connection)


def run_glance(capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    code = cli.main(["glance"])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def dump(home: Path) -> dict[str, list[Any]]:
    with closing(window.read_only(home)) as connection:
        names = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
                " AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        return {
            name: connection.execute(
                f'SELECT rowid, * FROM "{name}" ORDER BY rowid'
            ).fetchall()
            for name in names
        }


def store_files(home: Path) -> list[Path]:
    return [
        path
        for path in (
            home / "postoffice.db",
            home / "postoffice.db-wal",
            home / "postoffice.db-shm",
        )
        if path.exists()
    ]


def test_counts_match_the_window(conn, clock, postoffice_home):
    send(conn, "claude_code", to="troy", summary="first in line")
    send(conn, "claude_desktop", to="troy", summary="second in line")
    flagged = send(conn, "claude_code", to=["troy", "claude_desktop"], summary="odd")
    screen(conn, flagged["message_id"], "flagged", '["R1"]')
    reviewed = send(conn, "claude_code", to="claude_desktop", summary="seen")
    screen(conn, reviewed["message_id"], "flagged", '["R2"]')
    review(conn, reviewed["message_id"], "agree")
    held = send(conn, "claude_code", to="troy", summary="held")
    screen(conn, held["message_id"], "certified")
    acked = send(conn, "claude_code", to="troy", summary="done")
    ack_all(conn, acked["message_id"], db.utc_now())

    app = window.build_window_app(postoffice_home, KEY, PORT)
    with TestClient(app, base_url=BASE, follow_redirects=False) as client:
        admitted = client.get("/", params={"key": KEY})
        assert admitted.status_code == 303
        client.cookies.set("po_window", admitted.cookies["po_window"])
        rows = client.get("/api/mail").json()
        certified = client.get("/api/admin/certified").json()
    window_counts = {
        "in_line": sum(
            1
            for row in rows
            if row["recipient_box"] == "troy" and row["acked_at"] is None
        ),
        "flagged": len(
            {
                row["message_id"]
                for row in rows
                if row["screening"] is not None
                and row["screening"]["status"] == "flagged"
                and row["screening"]["review"] is None
            }
        ),
        "to_sign": len(certified),
    }
    assert window_counts == {"in_line": 3, "flagged": 1, "to_sign": 1}
    assert counts(postoffice_home) == window_counts


def test_prints_one_json_line(conn, clock, capsys):
    assert run_glance(capsys) == (0, EMPTY, "")
    send(conn, "claude_code", to="troy", summary="in line")
    code, out, err = run_glance(capsys)
    assert (code, err) == (0, "")
    assert out.endswith("\n")
    assert out.count("\n") == 1
    found = json.loads(out)
    assert list(found) == ["in_line", "flagged", "to_sign"]
    assert all(type(value) is int for value in found.values())
    assert found == {"in_line": 1, "flagged": 0, "to_sign": 0}


def test_a_flagged_letter_to_three_boxes_counts_once(conn, clock, postoffice_home):
    flagged = send(
        conn, "claude_code", to=["troy", "claude_desktop", "claude_code"], summary="x"
    )
    screen(conn, flagged["message_id"], "flagged", '["R1"]')
    assert counts(postoffice_home)["flagged"] == 1


@pytest.mark.parametrize("mark", ["agree", "too-strict", "too-lenient"])
def test_a_reviewed_flagged_letter_does_not_count(conn, clock, postoffice_home, mark):
    flagged = send(conn, "claude_code", to="troy", summary="flagged")
    screen(conn, flagged["message_id"], "flagged", '["R1"]')
    assert counts(postoffice_home)["flagged"] == 1
    review(conn, flagged["message_id"], mark)
    assert counts(postoffice_home)["flagged"] == 0


def test_a_flagged_letter_acked_over_8_hours_ago_does_not_count(
    conn, postoffice_home, monkeypatch
):
    monkeypatch.setattr(db, "utc_now", lambda: "2026-12-04T12:00:00.000Z")
    recent = send(conn, "claude_code", to=["troy", "claude_desktop"], summary="new")
    stale = send(conn, "claude_code", to=["troy", "claude_desktop"], summary="old")
    for letter in (recent, stale):
        screen(conn, letter["message_id"], "flagged", '["R1"]')
    ack_all(conn, recent["message_id"], "2026-12-04T04:01:00.000Z")
    ack_all(conn, stale["message_id"], "2026-12-04T03:59:00.000Z")
    assert counts(postoffice_home) == {"in_line": 0, "flagged": 1, "to_sign": 0}
    ack_all(conn, recent["message_id"], "2026-12-04T03:58:00.000Z")
    assert counts(postoffice_home)["flagged"] == 0


def test_held_letters_count_by_their_screening(conn, clock, postoffice_home):
    letters = {
        status: send(conn, "claude_code", to="troy", summary=status)["message_id"]
        for status in ("certified", "released", "rejected")
    }
    for status, message_id in letters.items():
        screen(conn, message_id, status)
    assert counts(postoffice_home) == {"in_line": 1, "flagged": 0, "to_sign": 1}
    ack_all(conn, letters["released"], db.utc_now())
    assert counts(postoffice_home) == {"in_line": 0, "flagged": 0, "to_sign": 1}


def test_in_line_is_troys_unacked_letters_only(conn, clock, postoffice_home):
    waiting = send(conn, "claude_code", to="troy", summary="waiting")
    send(conn, "troy", to="claude_code", summary="for another box")
    assert counts(postoffice_home)["in_line"] == 1
    ack_all(conn, waiting["message_id"], db.utc_now())
    assert counts(postoffice_home)["in_line"] == 0


def test_leaves_the_store_unchanged(conn, clock, postoffice_home, capsys, monkeypatch):
    flagged = send(conn, "claude_code", to="troy", summary="flagged")
    screen(conn, flagged["message_id"], "flagged", '["R1"]')
    held = send(conn, "claude_code", to="troy", summary="held")
    screen(conn, held["message_id"], "certified")
    postoffice_home.chmod(0o755)
    files = store_files(postoffice_home)
    assert postoffice_home / "postoffice.db-wal" in files
    for path in files:
        path.chmod(0o644)
    before_tables = dump(postoffice_home)
    before_bytes = (postoffice_home / "postoffice.db").read_bytes()
    before_modes = {
        path: stat.S_IMODE(path.stat().st_mode) for path in [postoffice_home, *files]
    }

    def refuse(*args: object, **kwargs: object) -> None:
        raise AssertionError("glance must not write")

    monkeypatch.setattr(db, "connect", refuse)
    monkeypatch.setattr(audit, "record", refuse)
    code, out, err = run_glance(capsys)
    monkeypatch.undo()
    assert (code, err) == (0, "")
    assert json.loads(out) == {"in_line": 1, "flagged": 1, "to_sign": 1}
    assert (postoffice_home / "postoffice.db").read_bytes() == before_bytes
    assert {
        path: stat.S_IMODE(path.stat().st_mode) for path in before_modes
    } == before_modes
    assert dump(postoffice_home) == before_tables


def test_needs_no_token_keychain_or_server(conn, clock, tmp_path):
    send(conn, "claude_code", to="troy", summary="in line")
    stub = tmp_path / "bin"
    stub.mkdir()
    marker = tmp_path / "security-called"
    security = stub / "security"
    security.write_text(f'#!/bin/sh\ntouch "{marker}"\nexit 44\n')
    security.chmod(0o755)
    env = dict(os.environ)
    for name in ("POSTOFFICE_TOKEN", "POSTOFFICE_URL"):
        env.pop(name, None)
    env["PATH"] = f"{stub}{os.pathsep}{env.get('PATH', '')}"
    finished = subprocess.run(
        [POSTOFFICE, "glance"],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert finished.returncode == 0
    assert finished.stderr == ""
    assert finished.stdout == '{"in_line": 1, "flagged": 0, "to_sign": 0}\n'
    assert not marker.exists()


def test_a_missing_data_home_is_refused_and_not_created(tmp_path, monkeypatch, capsys):
    home = tmp_path / "missing"
    monkeypatch.setenv("POSTOFFICE_HOME", str(home))
    code, out, err = run_glance(capsys)
    assert (code, out) == (1, "")
    assert err == f"postoffice: no post office store at {home}\n"
    assert not home.exists()


def test_an_empty_data_home_stays_empty(tmp_path, monkeypatch, capsys):
    home = tmp_path / "empty"
    home.mkdir()
    monkeypatch.setenv("POSTOFFICE_HOME", str(home))
    code, out, err = run_glance(capsys)
    assert (code, out) == (1, "")
    assert err == f"postoffice: no post office store at {home}\n"
    assert list(home.iterdir()) == []


def test_output_holds_no_mail_content(conn, clock, capsys):
    with conn:
        conn.execute(
            "INSERT INTO boxes (box_id, display_name) VALUES"
            " ('zephyr_sender', 'Zephyr'), ('quill_reader', 'Quill')"
        )
    secrets = ["zephyr_sender", "quill_reader", "R9", "R8"]
    letters = []
    for summary, to in (
        ("Marmalade inventory", "troy"),
        ("Basilisk timetable", ["troy", "quill_reader"]),
        ("Juniper ledger", "troy"),
    ):
        letter = send(conn, "zephyr_sender", to=to, summary=summary)
        letters.append(letter)
        secrets += [summary, letter["message_id"], letter["thread_id"]]
    screen(conn, letters[0]["message_id"], "flagged", '["R9"]')
    screen(conn, letters[2]["message_id"], "certified", '["R8"]')
    code, out, err = run_glance(capsys)
    assert (code, err) == (0, "")
    assert json.loads(out) == {"in_line": 2, "flagged": 1, "to_sign": 1}
    for secret in secrets:
        assert secret not in out
        assert secret not in err
