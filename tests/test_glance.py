"""`postoffice glance`: troy's line, the unreviewed flagged letters, those to sign
and each agent box's mail."""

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

from postoffice import audit, cli, db, glance, mail, window
from tests.helpers import POSTOFFICE, send

PORT = 7312
KEY = "test-launch-key"
BASE = f"http://127.0.0.1:{PORT}"
IDLE_BOXES = (
    '[{"box_id": "claude_code", "display_name": "Claude Code", "unopened": 0,'
    ' "count": 0, "owed": 0}, {"box_id": "claude_desktop", "display_name":'
    ' "Claude Desktop", "unopened": 0, "count": 0, "owed": 0}]'
)
EMPTY = (
    '{"in_line": 0, "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": 0,'
    ' "boxes": ' + IDLE_BOXES + "}\n"
)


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


def counts(home: Path) -> dict[str, Any]:
    with closing(window.read_only(home)) as connection:
        return glance.counts(connection)


def totals(found: dict[str, Any]) -> dict[str, Any]:
    """The three counts for Troy, without the owed counts or the box list."""
    return {
        key: value
        for key, value in found.items()
        if key not in ("owed", "to_answer", "boxes")
    }


def window_client(home: Path) -> TestClient:
    return TestClient(
        window.build_window_app(home, KEY, PORT), base_url=BASE, follow_redirects=False
    )


def admit(client: TestClient) -> None:
    admitted = client.get("/", params={"key": KEY})
    assert admitted.status_code == 303
    client.cookies.set("po_window", admitted.cookies["po_window"])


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
    assert totals(counts(postoffice_home)) == window_counts


def test_boxes_match_the_window(conn, clock, postoffice_home):
    with conn:
        conn.execute(
            "INSERT INTO boxes (box_id, display_name) VALUES"
            " ('grok', 'Grok'), ('hermes', 'Hermes'), ('quiet', 'Quiet')"
        )
    send(conn, "claude_code", to="grok", kind="admin", summary="admin")
    opened = send(conn, "claude_code", to="grok", summary="untagged, read")
    with conn:
        mail.read(conn, "grok", opened["message_id"])
    send(conn, "claude_desktop", to="claude_code", repo="repo-a", summary="tagged")
    acked = send(conn, "claude_code", to="grok", summary="acked")
    ack_all(conn, acked["message_id"], db.utc_now())
    for status in ("certified", "rejected"):
        held = send(conn, "claude_code", to="grok", summary=status)
        screen(conn, held["message_id"], status)
    send(conn, "claude_code", to="troy", summary="for troy")
    send(conn, "claude_code", to="hermes", summary="to a box made inactive")
    with conn:
        conn.execute("UPDATE boxes SET active = 0 WHERE box_id = 'hermes'")

    with window_client(postoffice_home) as client:
        admit(client)
        listed = client.get("/api/boxes").json()
        rows = client.get("/api/mail").json()
    waiting = [row for row in rows if row["acked_at"] is None]
    window_boxes = [
        {
            "box_id": box["box_id"],
            "display_name": box["display_name"],
            "unopened": sum(
                1
                for row in waiting
                if row["recipient_box"] == box["box_id"] and row["read_at"] is None
            ),
            "count": sum(1 for row in waiting if row["recipient_box"] == box["box_id"]),
            "owed": 0,
        }
        for box in listed
        if box["box_id"] != "troy"
    ]
    assert window_boxes == [
        {
            "box_id": "claude_code",
            "display_name": "Claude Code",
            "unopened": 1,
            "count": 1,
            "owed": 0,
        },
        {
            "box_id": "claude_desktop",
            "display_name": "Claude Desktop",
            "unopened": 0,
            "count": 0,
            "owed": 0,
        },
        {
            "box_id": "grok",
            "display_name": "Grok",
            "unopened": 1,
            "count": 2,
            "owed": 0,
        },
        {
            "box_id": "quiet",
            "display_name": "Quiet",
            "unopened": 0,
            "count": 0,
            "owed": 0,
        },
    ]
    found = counts(postoffice_home)
    assert found["boxes"] == window_boxes
    assert list(found["boxes"][0]) == [
        "box_id",
        "display_name",
        "unopened",
        "count",
        "owed",
    ]
    assert totals(found) == {"in_line": 1, "flagged": 0, "to_sign": 1}


@pytest.mark.parametrize("kind", ["note", "task", "admin"])
def test_every_kind_counts_for_its_box(conn, clock, postoffice_home, kind):
    send(conn, "claude_code", to="claude_desktop", kind=kind, summary=kind)
    boxes = {box["box_id"]: box for box in counts(postoffice_home)["boxes"]}
    assert (boxes["claude_desktop"]["unopened"], boxes["claude_desktop"]["count"]) == (
        1,
        1,
    )


def test_a_read_letter_counts_until_it_is_acked(conn, clock, postoffice_home):
    letter = send(conn, "claude_code", to="claude_desktop", summary="read me")

    def desktop() -> dict[str, Any]:
        found: dict[str, Any] = counts(postoffice_home)["boxes"][1]
        assert found["box_id"] == "claude_desktop"
        return found

    assert (desktop()["unopened"], desktop()["count"]) == (1, 1)
    with conn:
        mail.read(conn, "claude_desktop", letter["message_id"])
    assert (desktop()["unopened"], desktop()["count"]) == (0, 1)
    ack_all(conn, letter["message_id"], db.utc_now())
    assert (desktop()["unopened"], desktop()["count"]) == (0, 0)


def test_released_letters_count_and_held_ones_do_not(conn, clock, postoffice_home):
    for status in ("certified", "released", "rejected"):
        letter = send(conn, "claude_code", to="claude_desktop", summary=status)
        screen(conn, letter["message_id"], status)
    desktop = counts(postoffice_home)["boxes"][1]
    assert desktop == {
        "box_id": "claude_desktop",
        "display_name": "Claude Desktop",
        "unopened": 1,
        "count": 1,
        "owed": 0,
    }


def test_troy_and_inactive_boxes_are_not_listed(conn, clock, postoffice_home):
    send(conn, "claude_code", to=["troy", "claude_desktop"], summary="both")
    with conn:
        conn.execute("UPDATE boxes SET active = 0 WHERE box_id = 'claude_desktop'")
    found = counts(postoffice_home)
    assert found["in_line"] == 1
    assert found["boxes"] == [
        {
            "box_id": "claude_code",
            "display_name": "Claude Code",
            "unopened": 0,
            "count": 0,
            "owed": 0,
        }
    ]


def test_prints_one_json_line(conn, clock, capsys):
    assert run_glance(capsys) == (0, EMPTY, "")
    send(conn, "claude_code", to="troy", summary="in line")
    code, out, err = run_glance(capsys)
    assert (code, err) == (0, "")
    assert out.endswith("\n")
    assert out.count("\n") == 1
    found = json.loads(out)
    assert list(found) == [
        "in_line",
        "flagged",
        "to_sign",
        "owed",
        "to_answer",
        "boxes",
    ]
    assert all(type(value) is int for value in totals(found).values())
    assert type(found["owed"]) is int
    assert type(found["to_answer"]) is int
    assert totals(found) == {"in_line": 1, "flagged": 0, "to_sign": 0}
    assert found["boxes"] == json.loads(IDLE_BOXES)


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
    assert totals(counts(postoffice_home)) == {"in_line": 0, "flagged": 1, "to_sign": 0}
    ack_all(conn, recent["message_id"], "2026-12-04T03:58:00.000Z")
    assert counts(postoffice_home)["flagged"] == 0


def test_held_letters_count_by_their_screening(conn, clock, postoffice_home):
    letters = {
        status: send(conn, "claude_code", to="troy", summary=status)["message_id"]
        for status in ("certified", "released", "rejected")
    }
    for status, message_id in letters.items():
        screen(conn, message_id, status)
    assert totals(counts(postoffice_home)) == {"in_line": 1, "flagged": 0, "to_sign": 1}
    ack_all(conn, letters["released"], db.utc_now())
    assert totals(counts(postoffice_home)) == {"in_line": 0, "flagged": 0, "to_sign": 1}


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
    assert totals(json.loads(out)) == {"in_line": 1, "flagged": 1, "to_sign": 1}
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
    assert finished.stdout == (
        '{"in_line": 1, "flagged": 0, "to_sign": 0, "owed": 0, "to_answer": 0,'
        ' "boxes": ' + IDLE_BOXES + "}\n"
    )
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
    # Box ids and display names are the box list, not mail content.
    secrets = ["R9", "R8"]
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
    found = json.loads(out)
    assert totals(found) == {"in_line": 2, "flagged": 1, "to_sign": 1}
    assert [box["count"] for box in found["boxes"]] == [0, 0, 1, 0]
    for secret in secrets:
        assert secret not in out
        assert secret not in err
