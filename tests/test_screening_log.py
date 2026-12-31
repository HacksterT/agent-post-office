"""The postmaster's screening log, review marks and strictness stats.

Each test seeds letters, screenings and audit rows straight into the
temporary store, so no model is called and no server runs.
"""

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from postoffice import cli, db, screening_log, shim
from tests import test_server

SHA1 = "a1" * 32
SHA2 = "b2" * 32
SRC = Path(__file__).resolve().parent.parent / "src" / "postoffice"


# --- seeding --------------------------------------------------------------------


def letter(
    conn: sqlite3.Connection,
    message_id: str,
    sender: str,
    to: list[str],
    status: str,
    *,
    rules: list[str] | None = None,
    reason: str | None = None,
    sha: str | None = None,
    model: str | None = "gemma",
    at: str | None = None,
    kind: str = "note",
    repo: str | None = None,
) -> None:
    """Store a letter with marked content, its deliveries and its screenings row."""
    conn.execute(
        "INSERT INTO messages (message_id, thread_id, sender_box, origin, kind,"
        " repo_id, summary, parts_json, created_at)"
        " VALUES (?, ?, ?, 'agent', ?, ?, ?, ?, '2026-01-01T00:00:00.000Z')",
        (
            message_id,
            message_id,
            sender,
            kind,
            repo,
            f"SUMMARY-MARKER {message_id}",
            json.dumps([{"text": f"BODY-MARKER {message_id}"}]),
        ),
    )
    for address in to:
        box, _, box_repo = address.partition("@")
        conn.execute(
            "INSERT INTO deliveries (message_id, recipient_box, recipient_repo)"
            " VALUES (?, ?, ?)",
            (message_id, box, box_repo or None),
        )
    conn.execute(
        "INSERT INTO screenings (message_id, status, rules, reason, rules_sha256,"
        " model, screened_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            message_id,
            status,
            json.dumps(rules or []),
            reason,
            sha,
            model,
            at,
        ),
    )


def event(
    conn: sqlite3.Connection, at: str, action: str, message_id: str, detail: str
) -> None:
    conn.execute(
        "INSERT INTO audit_log (at, action, message_id, detail) VALUES (?, ?, ?, ?)",
        (at, action, message_id, detail),
    )


def screened(
    conn: sqlite3.Connection,
    message_id: str,
    at: str,
    status: str,
    *,
    rules: str = "",
    latency: int = 0,
    sha: str | None = None,
) -> None:
    event(
        conn,
        at,
        "postmaster_screen",
        message_id,
        f"status={status} rules={rules} latency_ms={latency}"
        f" rules_sha256={sha or 'none'}",
    )


def store() -> sqlite3.Connection:
    """The temporary store, with a tunnel box `duet` and a repo `demo`."""
    conn = db.connect()
    conn.execute(
        "INSERT INTO boxes (box_id, display_name, door) VALUES ('duet', 'Duet',"
        " 'tunnel')"
    )
    conn.execute("INSERT INTO repos (repo_id, path) VALUES ('demo', '/srv/demo')")
    return conn


def day(n: int, hour: int = 10) -> str:
    return f"2026-12-{n:02d}T{hour:02d}:00:00.000Z"


def seed_log() -> None:
    """The letters of the log tests: every kind of screened letter and two that aren't.

    Newest first they are M08, M07, M06 (same time, so by id), M05, M04,
    M03, M02, M01; M09 is queued and M10 is a hold still being screened.
    """
    conn = store()
    with conn:
        letter(
            conn,
            "M01",
            "claude_code",
            ["claude_desktop"],
            "clear",
            reason="fine",
            sha=SHA1,
            at=day(1),
        )
        screened(conn, "M01", day(1), "clear", latency=120, sha=SHA1)
        letter(
            conn,
            "M02",
            "claude_code",
            ["claude_desktop"],
            "flagged",
            rules=["R1", "R4"],
            reason="asks for a key",
            sha=SHA1,
            at=day(2),
        )
        screened(conn, "M02", day(2, 9), "clear", latency=50, sha=SHA1)
        screened(conn, "M02", day(2), "flagged", rules="R1,R4", latency=300, sha=SHA1)
        letter(
            conn,
            "M03",
            "troy",
            ["claude_code"],
            "unscreened",
            reason="rules file missing",
            at=day(3),
        )
        screened(conn, "M03", day(3), "unscreened")
        letter(
            conn,
            "M04",
            "duet",
            ["claude_code"],
            "clear",
            reason="fine",
            sha=SHA1,
            at=day(4),
        )
        screened(conn, "M04", day(4), "clear", latency=200, sha=SHA1)
        letter(
            conn,
            "M05",
            "duet",
            ["claude_code@demo"],
            "released",
            rules=["R2"],
            reason="odd",
            sha=SHA1,
            at=day(5),
            kind="task",
            repo="demo",
        )
        screened(conn, "M05", day(5), "flagged", rules="R2", latency=400, sha=SHA1)
        event(conn, day(5), "postmaster_certified", "M05", "cause=flagged rules=R2")
        event(conn, day(5, 11), "postmaster_release", "M05", "decided_by=troy")
        letter(
            conn,
            "M06",
            "claude_code",
            ["duet"],
            "rejected",
            rules=["R2", "R4"],
            reason="bad",
            sha=SHA1,
            at=day(6),
        )
        screened(conn, "M06", day(6), "flagged", rules="R2,R4", latency=450, sha=SHA1)
        event(conn, day(6), "postmaster_certified", "M06", "cause=flagged rules=R2,R4")
        event(conn, day(6, 11), "postmaster_reject", "M06", "decided_by=troy")
        letter(
            conn,
            "M07",
            "duet",
            ["claude_desktop"],
            "certified",
            reason="model not reachable",
            sha=SHA1,
            at=day(6),
        )
        screened(conn, "M07", day(6), "unscreened", latency=15, sha=SHA1)
        event(conn, day(6), "postmaster_certified", "M07", "cause=unscreened rules=")
        letter(
            conn,
            "M08",
            "duet",
            ["claude_code", "claude_desktop"],
            "certified",
            reason="over the tunnel volume limit",
            model=None,
        )
        event(
            conn, day(6, 12), "postmaster_certified", "M08", "cause=over_limit rules="
        )
        letter(conn, "M09", "claude_code", ["claude_desktop"], "queued", model=None)
        letter(conn, "M10", "duet", ["claude_code"], "certified", model=None)
    conn.close()


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = cli.main(list(argv))
    out, err = capsys.readouterr()
    return code, out, err


def log_ids(capsys: pytest.CaptureFixture[str], *argv: str) -> list[str]:
    code, out, _ = run(capsys, "postmaster", "log", *argv)
    assert code == 0
    return [line.split("\t")[1] for line in out.splitlines()]


def query(sql: str, params: tuple[object, ...] = ()) -> list[Any]:
    conn = db.connect()
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def counts() -> dict[str, int]:
    conn = db.connect()
    try:
        tables = [
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        ]
        return {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in tables
        }
    finally:
        conn.close()


# --- log ------------------------------------------------------------------------


def test_log_lists_screened_letters_newest_first_with_every_field(capsys):
    seed_log()
    code, out, err = run(capsys, "postmaster", "log")
    assert (code, err) == (0, "")
    lines = {line.split("\t")[1]: line.split("\t") for line in out.splitlines()}
    assert [line.split("\t")[1] for line in out.splitlines()] == [
        "M08",
        "M07",
        "M06",
        "M05",
        "M04",
        "M03",
        "M02",
        "M01",
    ]
    assert lines["M01"] == [
        day(1),
        "M01",
        "claude_code",
        "claude_desktop",
        "internal",
        "note",
        "clear",
        "-",
        "-",
        "-",
        "120",
        SHA1[:8],
        "gemma",
        "-",
        "fine",
        "-",
    ]
    assert lines["M02"] == [
        day(2),
        "M02",
        "claude_code",
        "claude_desktop",
        "internal",
        "note",
        "flagged",
        "-",
        "-",
        "R1,R4",
        "300",
        SHA1[:8],
        "gemma",
        "-",
        "asks for a key",
        "-",
    ]
    assert lines["M03"][4:13] == [
        "internal",
        "note",
        "unscreened",
        "-",
        "-",
        "-",
        "0",
        "-",
        "gemma",
    ]
    assert lines["M04"][4] == "tunnel"
    assert lines["M05"] == [
        day(5),
        "M05",
        "duet",
        "claude_code@demo",
        "tunnel",
        "task",
        "released",
        "flagged",
        "released",
        "R2",
        "400",
        SHA1[:8],
        "gemma",
        "-",
        "odd",
        "-",
    ]
    assert lines["M06"][2:10] == [
        "claude_code",
        "duet",
        "tunnel",
        "note",
        "rejected",
        "flagged",
        "rejected",
        "R2,R4",
    ]
    assert lines["M07"][4:11] == [
        "tunnel",
        "note",
        "certified",
        "unscreened",
        "-",
        "-",
        "15",
    ]
    assert lines["M08"] == [
        day(6, 12),
        "M08",
        "duet",
        "claude_code,claude_desktop",
        "tunnel",
        "note",
        "certified",
        "over_limit",
        "-",
        "-",
        "-",
        "-",
        "-",
        "-",
        "over the tunnel volume limit",
        "-",
    ]


def test_held_verdict_ignores_a_screen_row_after_the_decision():
    rows = [
        screening_log.AuditRow(1, day(1), "postmaster_screen", {"status": "flagged"}),
        screening_log.AuditRow(2, day(1), "postmaster_certified", {"cause": "flagged"}),
        screening_log.AuditRow(3, day(2), "postmaster_release", {}),
        screening_log.AuditRow(4, day(3), "postmaster_screen", {"status": "clear"}),
    ]
    assert screening_log.held_verdict("released", rows) == "flagged"
    assert screening_log.held_verdict("certified", rows) == "clear"
    assert screening_log.held_verdict("clear", rows) is None
    assert screening_log.held_verdict("rejected", rows[1:2]) == "flagged"


def test_log_prints_nothing_without_screened_letters(capsys):
    db.connect().close()
    assert run(capsys, "postmaster", "log") == (0, "", "")
    assert run(capsys, "postmaster", "stats") == (0, "", "")


@pytest.mark.parametrize(
    ("argv", "expected"),
    [
        (["--status", "flagged"], ["M02"]),
        (["--status", "certified"], ["M08", "M07"]),
        (["--status", "released"], ["M05"]),
        (["--rule", "R4"], ["M06", "M02"]),
        (["--rule", "R2"], ["M06", "M05"]),
        (["--rule", "R9"], []),
        (["--door", "tunnel"], ["M08", "M07", "M06", "M05", "M04"]),
        (["--door", "internal"], ["M03", "M02", "M01"]),
        (["--since", "2026-12-05"], ["M08", "M07", "M06", "M05"]),
        (["--since", "2026-12-07"], []),
        (["--limit", "2"], ["M08", "M07"]),
        (["--door", "internal", "--limit", "2"], ["M03", "M02"]),
        (["--since", "2026-12-02", "--door", "internal"], ["M03", "M02"]),
    ],
)
def test_log_filters(capsys, argv, expected):
    seed_log()
    assert log_ids(capsys, *argv) == expected


@pytest.mark.parametrize(
    "argv",
    [
        ["log", "--since", "2026-13-01"],
        ["log", "--since", "20261201"],
        ["log", "--since", "2026-12-1"],
        ["log", "--since", "2026-W01-1"],
        ["stats", "--since", "2026-W01-1"],
        ["log", "--since", "2026-02-30"],
        ["log", "--since", "2026-1-5"],
        ["log", "--since", "\uff12\uff10\uff12\uff16-01-05"],
        ["log", "--since", "2026-01-05\n"],
        ["log", "--limit", "0"],
        ["log", "--limit", "x"],
        ["log", "--status", "queued"],
        ["log", "--door", "side"],
        ["stats", "--since", "yesterday"],
        ["review", "M01", "maybe"],
    ],
)
@pytest.mark.raw_seed
def test_bad_arguments_exit_2_before_the_store_opens(capsys, postoffice_home, argv):
    with pytest.raises(SystemExit) as raised:
        cli.main(["postmaster", *argv])
    assert raised.value.code == 2
    assert not (postoffice_home / "postoffice.db").exists()


@pytest.mark.raw_seed
def test_log_since_refuses_an_iso_week_date(capsys, postoffice_home):
    with pytest.raises(SystemExit) as raised:
        cli.main(["postmaster", "log", "--since", "2026-W01-1"])
    assert raised.value.code == 2
    assert "not a YYYY-MM-DD date" in capsys.readouterr().err
    assert not (postoffice_home / "postoffice.db").exists()


def test_log_since_accepts_a_monday_of_iso_week_2(capsys):
    seed_log()
    code, out, err = run(capsys, "postmaster", "log", "--since", "2026-01-05")
    assert (code, err) == (0, "")
    ids = [line.split("\t")[1] for line in out.splitlines()]
    assert ids == ["M08", "M07", "M06", "M05", "M04", "M03", "M02", "M01"]


def test_log_never_prints_letter_content(capsys):
    seed_log()
    for argv in ([], ["--json"]):
        code, out, _ = run(capsys, "postmaster", "log", *argv)
        assert code == 0
        assert out
        assert "MARKER" not in out


def test_log_escapes_the_reason_and_the_note(capsys):
    seed_log()
    nasty = "a\tb\nc\x1bdé"
    conn = db.connect()
    with conn:
        conn.execute(
            "UPDATE screenings SET reason = ? WHERE message_id = 'M02'", (nasty,)
        )
    conn.close()
    assert (
        run(capsys, "postmaster", "review", "M02", "too-strict", "--note", nasty)[0]
        == 0
    )
    code, out, _ = run(capsys, "postmaster", "log", "--status", "flagged")
    assert code == 0
    assert out.count("\n") == 1
    fields = out.rstrip("\n").split("\t")
    assert len(fields) == 16
    escaped = "a\\tb\\nc\\u001bd\\u00e9"
    assert fields[14] == escaped
    assert fields[15] == escaped
    assert out.isascii()
    assert "\x1b" not in out


def test_log_json_lines(capsys):
    seed_log()
    code, out, _ = run(capsys, "postmaster", "log", "--json")
    assert code == 0
    lines = out.splitlines()
    assert len(lines) == 8
    for line in lines:
        assert line.isascii()
        assert list(json.loads(line)) == list(screening_log.LOG_FIELDS)
    m08 = json.loads(lines[0])
    assert m08["recipients"] == ["claude_code", "claude_desktop"]
    assert m08["rules"] == []
    assert m08["latency_ms"] is None
    assert m08["held"] == "over_limit"
    assert m08["rules_sha8"] is None
    assert m08["mark"] is None
    assert json.loads(lines[3])["latency_ms"] == 400
    assert ", " not in lines[3] and '": ' not in lines[3]


# --- review ---------------------------------------------------------------------


def test_review_stores_replaces_and_shows(capsys):
    seed_log()
    code, out, err = run(
        capsys, "postmaster", "review", "M04", "too-strict", "--note", "x private"
    )
    assert (code, out, err) == (0, "reviewed M04 too-strict\n", "")
    [(mark, note, reviewed_at)] = query(
        "SELECT mark, note, reviewed_at FROM screening_reviews WHERE message_id = 'M04'"
    )
    assert (mark, note) == ("too-strict", "x private")
    assert reviewed_at.endswith("Z")
    code, out, _ = run(capsys, "postmaster", "log", "--json", "--since", "2026-12-04")
    m04 = json.loads(out.splitlines()[-1])
    assert (m04["mark"], m04["note"]) == ("too-strict", "x private")

    assert run(capsys, "postmaster", "review", "M04", "agree") == (
        0,
        "reviewed M04 agree\n",
        "",
    )
    assert query("SELECT mark, note FROM screening_reviews") == [("agree", None)]
    code, out, _ = run(capsys, "postmaster", "log")
    m04_line = next(line for line in out.splitlines() if "\tM04\t" in line)
    assert m04_line.split("\t")[13:16] == ["agree", "fine", "-"]
    reviews = query(
        "SELECT box_id, message_id, detail FROM audit_log"
        " WHERE action = 'postmaster_review' ORDER BY id"
    )
    assert reviews == [(None, "M04", "mark=too-strict"), (None, "M04", "mark=agree")]
    assert query("SELECT 1 FROM audit_log WHERE detail LIKE '%private%'") == []


def test_unscreened_letter_can_be_reviewed(capsys):
    seed_log()
    assert run(capsys, "postmaster", "review", "M03", "too-lenient")[0] == 0
    assert run(capsys, "postmaster", "review", "M08", "agree")[0] == 0
    assert query("SELECT message_id, mark FROM screening_reviews ORDER BY 1") == [
        ("M03", "too-lenient"),
        ("M08", "agree"),
    ]


@pytest.mark.parametrize(
    ("argv", "text"),
    [
        (["nope", "agree"], "message not found"),
        (["M09", "agree"], "the letter has no verdict to review"),
        (["M10", "too-strict"], "the letter has no verdict to review"),
        (["M01", "agree", "--note", "n" * 201], "the note is over 200 characters"),
    ],
)
def test_review_refusals_write_nothing(capsys, argv, text):
    seed_log()
    before = counts()
    assert run(capsys, "postmaster", "review", *argv) == (
        1,
        "",
        f"postoffice: {text}\n",
    )
    assert counts() == before


@pytest.mark.raw_seed
def test_review_note_length_is_checked_before_the_store_opens(capsys, postoffice_home):
    code = cli.main(["postmaster", "review", "M01", "agree", "--note", "n" * 201])
    assert code == 1
    assert not (postoffice_home / "postoffice.db").exists()


def test_review_takes_a_200_character_note(capsys):
    seed_log()
    assert (
        run(capsys, "postmaster", "review", "M01", "agree", "--note", "n" * 200)[0] == 0
    )


def test_letter_without_a_screenings_row_has_no_verdict(capsys):
    conn = store()
    with conn:
        conn.execute(
            "INSERT INTO messages (message_id, thread_id, sender_box, origin, kind,"
            " summary, parts_json, created_at) VALUES ('M11', 'M11', 'duet', 'agent',"
            " 'note', 's', '[]', '2026-01-01T00:00:00.000Z')"
        )
    conn.close()
    assert run(capsys, "postmaster", "review", "M11", "agree") == (
        1,
        "",
        "postoffice: the letter has no verdict to review\n",
    )


# --- stats ----------------------------------------------------------------------


def seed_stats() -> None:
    """Two rules files and a hash-less group, across both doors.

    Group SHA1 starts on 11-01, the hash-less group on 11-10, SHA2 on 11-20.
    """
    conn = store()
    with conn:
        internal = ("claude_code", ["claude_desktop"])
        tunnel = ("duet", ["claude_code"])
        a = [
            ("A1", internal, "clear", [], 100, "agree"),
            ("A2", internal, "flagged", ["R1"], 300, "too-strict"),
            ("A3", internal, "flagged", ["R10", "R2", "R1"], 200, None),
            ("A4", internal, "unscreened", [], 0, None),
            ("A5", tunnel, "released", ["R3"], 500, "agree"),
            ("A6", tunnel, "released", ["R3"], 700, None),
            ("A7", tunnel, "released", [], 50, "too-lenient"),
            ("A9", tunnel, "rejected", ["R3"], 600, None),
        ]
        for n, (message_id, (sender, to), status, rules, latency, mark) in enumerate(a):
            at = f"2026-11-0{n + 1}T10:00:00.000Z"
            letter(conn, message_id, sender, to, status, rules=rules, sha=SHA1, at=at)
            verdict = "unscreened" if message_id in ("A4", "A7") else status
            if status in ("released", "rejected"):
                verdict = "unscreened" if message_id == "A7" else "flagged"
            screened(
                conn,
                message_id,
                at,
                verdict,
                rules=",".join(rules),
                latency=latency,
                sha=SHA1,
            )
            if status in ("released", "rejected"):
                event(
                    conn,
                    at,
                    "postmaster_certified",
                    message_id,
                    f"cause={verdict} rules={','.join(rules)}",
                )
                action = (
                    "postmaster_release"
                    if status == "released"
                    else "postmaster_reject"
                )
                event(conn, at, action, message_id, "decided_by=troy")
            if mark is not None:
                conn.execute(
                    "INSERT INTO screening_reviews (message_id, mark, reviewed_at)"
                    " VALUES (?, ?, ?)",
                    (message_id, mark, at),
                )
        letter(
            conn,
            "N1",
            "claude_code",
            ["claude_desktop"],
            "unscreened",
            reason="rules file missing",
            at="2026-11-10T10:00:00.000Z",
        )
        screened(conn, "N1", "2026-11-10T10:00:00.000Z", "unscreened")
        letter(conn, "A8", "duet", ["claude_code"], "certified", model=None)
        event(
            conn,
            "2026-11-15T10:00:00.000Z",
            "postmaster_certified",
            "A8",
            "cause=over_limit rules=",
        )
        for message_id, status, rules, latency, mark in [
            ("B1", "flagged", ["R5"], 1000, "too-strict"),
            ("B2", "clear", [], 800, None),
        ]:
            at = f"2026-11-2{message_id[1]}T10:00:00.000Z"
            letter(
                conn,
                message_id,
                "claude_code",
                ["claude_desktop"],
                status,
                rules=rules,
                sha=SHA2,
                at=at,
            )
            screened(
                conn,
                message_id,
                at,
                status,
                rules=",".join(rules),
                latency=latency,
                sha=SHA2,
            )
            if mark is not None:
                conn.execute(
                    "INSERT INTO screening_reviews (message_id, mark, reviewed_at)"
                    " VALUES (?, ?, ?)",
                    (message_id, mark, at),
                )
    conn.close()


def stat(
    sha8: str | None, door: str, screened_count: int, **values: Any
) -> dict[str, Any]:
    line: dict[str, Any] = {
        "rules_sha8": sha8,
        "door": door,
        "screened": screened_count,
        "clear": 0,
        "flagged": 0,
        "unscreened": 0,
        "certified": 0,
        "released": 0,
        "rejected": 0,
        "flag_rate": 0.0,
        "rules": {},
        "latency_median_ms": None,
        "latency_p95_ms": None,
        "reviewed": 0,
        "agree": 0,
        "too_strict": 0,
        "too_lenient": 0,
        "held_then_released": 0,
    }
    line.update(values)
    return line


EXPECTED_STATS = [
    stat(
        SHA1[:8],
        "internal",
        4,
        clear=1,
        flagged=2,
        unscreened=1,
        flag_rate=0.5,
        rules={"R1": 2, "R2": 1, "R10": 1},
        latency_median_ms=200,
        latency_p95_ms=300,
        reviewed=2,
        agree=1,
        too_strict=1,
    ),
    stat(
        SHA1[:8],
        "tunnel",
        4,
        released=3,
        rejected=1,
        flag_rate=0.75,
        rules={"R3": 3},
        latency_median_ms=500,
        latency_p95_ms=700,
        reviewed=2,
        agree=1,
        too_lenient=1,
        held_then_released=1,
    ),
    stat(None, "internal", 1, unscreened=1),
    stat(None, "tunnel", 1, certified=1),
    stat(
        SHA2[:8],
        "internal",
        2,
        clear=1,
        flagged=1,
        flag_rate=0.5,
        rules={"R5": 1},
        latency_median_ms=800,
        latency_p95_ms=1000,
        reviewed=1,
        too_strict=1,
    ),
]


def test_stats_json(capsys):
    seed_stats()
    code, out, err = run(capsys, "postmaster", "stats", "--json")
    assert (code, err) == (0, "")
    lines = out.splitlines()
    assert all(line.isascii() and ", " not in line for line in lines)
    parsed = [json.loads(line) for line in lines]
    assert parsed == EXPECTED_STATS
    for line in parsed:
        assert list(line) == list(EXPECTED_STATS[0])
    assert list(parsed[0]["rules"]) == ["R1", "R2", "R10"]


def text_of(value: Any) -> str:
    if value is None:
        return "none"
    if isinstance(value, dict):
        return ",".join(f"{rule}:{n}" for rule, n in value.items()) or "-"
    return str(value)


def test_stats_text_has_the_same_values(capsys):
    seed_stats()
    code, out, _ = run(capsys, "postmaster", "stats")
    assert code == 0
    lines = out.splitlines()
    assert lines[0].split("\t")[:3] == [
        f"rules_sha8={SHA1[:8]}",
        "door=internal",
        "screened=4",
    ]
    assert lines[0].split("\t")[9:11] == ["flag_rate=0.5", "rules=R1:2,R2:1,R10:1"]
    assert lines[2].split("\t")[10:13] == [
        "rules=-",
        "latency_median_ms=none",
        "latency_p95_ms=none",
    ]
    assert [line.split("\t") for line in lines] == [
        [f"{key}={text_of(value)}" for key, value in expected.items()]
        for expected in EXPECTED_STATS
    ]


def test_stats_since(capsys):
    seed_stats()
    code, out, _ = run(capsys, "postmaster", "stats", "--json", "--since", "2026-11-15")
    assert code == 0
    assert [json.loads(line) for line in out.splitlines()] == [
        stat(None, "tunnel", 1, certified=1),
        EXPECTED_STATS[4],
    ]


def test_p95_is_the_nearest_rank():
    assert screening_log.p95([7]) == 7
    assert screening_log.p95(list(range(1, 21))) == 19
    assert screening_log.p95(list(range(1, 22))) == 20


# --- read-only and surface ------------------------------------------------------


def test_log_and_stats_write_nothing(capsys, monkeypatch):
    seed_log()
    seed_extra = db.connect()
    with seed_extra:
        seed_extra.execute(
            "INSERT INTO screening_reviews (message_id, mark, reviewed_at)"
            " VALUES ('M01', 'agree', ?)",
            (day(7),),
        )
    seed_extra.close()
    monkeypatch.delenv("POSTOFFICE_POSTMASTER_URL", raising=False)
    monkeypatch.delenv("POSTOFFICE_POSTMASTER_MODEL", raising=False)
    before = counts()
    for argv in (["log"], ["log", "--json"], ["stats"], ["stats", "--json"]):
        code, out, _ = run(capsys, "postmaster", *argv)
        assert code == 0 and out
        assert counts() == before


def test_not_reachable_over_mcp():
    assert set(shim.TOOL_NAMES) == test_server.TOOL_NAMES
    for name in ("server", "shim", "client", "hook", "mail"):
        assert "screening_log" not in (SRC / f"{name}.py").read_text()
    # The window reaches only `review`, for Troy's Fair flag and Too strict.
    uses = re.findall(r"screening_log\.(\w+)", (SRC / "window.py").read_text())
    assert set(uses) == {"review", "Refused"}


def test_postmaster_help_lists_every_command(capsys):
    with pytest.raises(SystemExit):
        cli.main(["postmaster", "--help"])
    out = capsys.readouterr().out
    for command in ("check", "log", "review", "stats"):
        assert command in out
    with pytest.raises(SystemExit):
        cli.main(["postmaster", "log", "--help"])
    out = capsys.readouterr().out
    for option in ("--since", "--status", "--rule", "--door", "--limit", "--json"):
        assert option in out
