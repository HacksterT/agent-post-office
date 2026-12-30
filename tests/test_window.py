"""The owner's window: admission, the host check, and the read-only mail API."""

import http.cookies
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import anyio
import pytest
from starlette.testclient import TestClient

from postoffice import db, ids, mail, window
from tests.helpers import add_blob, send

PORT = 7312
KEY = "test-launch-key"
BASE = f"http://127.0.0.1:{PORT}"
ADMIT = "Open the link postoffice window printed."
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self';"
    " img-src 'self'; connect-src 'self'; font-src 'self';"
    " frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)
HEADER_KEYS = {
    "message_id",
    "thread_id",
    "sender_box",
    "recipient_box",
    "recipient_repo",
    "kind",
    "summary",
    "task_state",
    "created_at",
    "read_at",
    "acked_at",
    "notified_at",
    "has_files",
    "screening",
    "owed",
    "response_expected",
}
MESSAGE_KEYS = {
    "message_id",
    "thread_id",
    "in_reply_to",
    "sender_box",
    "origin",
    "kind",
    "repo_id",
    "summary",
    "task_id",
    "task_state",
    "response_expected",
    "created_at",
    "expires_at",
    "parts",
    "deliveries",
    "thread",
    "screening",
}


@dataclass(frozen=True)
class Seeded:
    acked: list[str]
    pending: str
    note: str
    task: str
    file_id: str
    blob_id: str
    reply: str
    flagged: str
    unscreened: str


def ack(conn: sqlite3.Connection, box_id: str, message_id: str) -> None:
    with conn:
        mail.ack(conn, box_id, message_id)


def assert_secure(response) -> None:
    assert response.headers["content-security-policy"] == CSP
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["cache-control"] == "no-store"


def newest_first(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(
        sorted(items, key=lambda item: item["recipient_box"]),
        key=lambda item: item["message_id"],
        reverse=True,
    )


def snapshot(home: Path) -> dict[str, list[Any]]:
    connection = sqlite3.connect(home / "postoffice.db")
    try:
        names = [
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
                " AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        dumped = {}
        for name in names:
            dumped[name] = connection.execute(
                f'SELECT rowid, * FROM "{name}" ORDER BY rowid'
            ).fetchall()
        return dumped
    finally:
        connection.close()


def raw_response(
    app: Any, headers: list[tuple[bytes, bytes]], path: str = "/api/boxes"
) -> tuple[int, bytes, list[tuple[bytes, bytes]]]:
    outcome: dict[str, Any] = {}

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict[str, Any]) -> None:
        if message["type"] == "http.response.start":
            outcome["status"] = message["status"]
            outcome["headers"] = message["headers"]
            outcome["body"] = b""
        elif message["type"] == "http.response.body":
            outcome["body"] += message.get("body", b"")

    scope = {
        "type": "http",
        "asgi": {"spec_version": "2.3", "version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": headers,
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", PORT),
    }
    anyio.run(app, scope, receive, send)
    return outcome["status"], outcome["body"], outcome["headers"]


@pytest.fixture
def seeded(conn: sqlite3.Connection, clock: None) -> Seeded:
    acked = []
    for number in range(21):
        sent = send(conn, "troy", to="claude_desktop", summary=f"acked {number}")
        ack(conn, "claude_desktop", sent["message_id"])
        acked.append(sent["message_id"])
    pending = send(conn, "troy", to="claude_desktop", summary="still open")
    note = send(
        conn,
        "troy",
        to=["claude_code", "troy"],
        summary="for both",
        parts=[{"text": "hello both"}],
    )
    task = send(
        conn,
        "troy",
        to="claude_code",
        kind="task",
        repo="repo-a",
        summary="do the thing",
        task_state="submitted",
        response_expected=True,
    )
    blob_id = add_blob(conn)
    file_msg = send(
        conn,
        "troy",
        to="claude_code",
        summary="the file",
        parts=[
            {
                "url": f"blob:sha256:{blob_id}",
                "filename": "kept.md",
                "mediaType": "text/plain",
            }
        ],
    )
    reply = send(
        conn,
        "claude_code",
        to="troy",
        summary="replying",
        parts=[{"data": {"ok": True}}],
        in_reply_to=note["message_id"],
        response_expected=False,
    )
    flagged = send(conn, "claude_code", to="troy", summary="flagged one")
    unscreened = send(conn, "claude_code", to="troy", summary="unscreened one")
    with conn:
        conn.executemany(
            "INSERT INTO screenings (message_id, status, rules, reason)"
            " VALUES (?, ?, ?, ?)",
            [
                (note["message_id"], "queued", None, None),
                (flagged["message_id"], "flagged", '["R1", "R3"]', "Asks for it."),
                (unscreened["message_id"], "unscreened", "[]", "model timed out"),
            ],
        )
    return Seeded(
        acked=acked,
        pending=pending["message_id"],
        note=note["message_id"],
        task=task["message_id"],
        file_id=file_msg["message_id"],
        blob_id=blob_id,
        reply=reply["message_id"],
        flagged=flagged["message_id"],
        unscreened=unscreened["message_id"],
    )


@pytest.fixture
def client(seeded: Seeded, postoffice_home: Path) -> Any:
    app = window.build_window_app(postoffice_home, KEY, PORT)
    with TestClient(app, base_url=BASE, follow_redirects=False) as test_client:
        yield test_client


@pytest.fixture
def authed(client: TestClient) -> TestClient:
    response = client.get("/", params={"key": KEY})
    assert response.status_code == 303
    client.cookies.set("po_window", response.cookies["po_window"])
    return client


def test_admission(client: TestClient, seeded: Seeded) -> None:
    paths = (
        "/",
        "/api/boxes",
        "/api/mail",
        f"/api/messages/{seeded.note}",
        "/static/window.js",
    )
    for path in paths:
        response = client.get(path)
        assert response.status_code == 401
        assert response.text == ADMIT
        assert response.headers["content-type"].startswith("text/plain")
        assert_secure(response)

    client.cookies.set("po_window", "wrong-cookie")
    wrong_cookie = client.get("/api/boxes")
    assert wrong_cookie.status_code == 401
    assert wrong_cookie.text == ADMIT
    client.cookies.clear()

    admin_page = client.get("/admin")
    assert admin_page.status_code == 401
    assert admin_page.text == ADMIT
    assert_secure(admin_page)
    admin_key = client.get("/admin", params={"key": KEY})
    assert admin_key.status_code == 401
    assert admin_key.text == ADMIT
    assert "set-cookie" not in admin_key.headers

    wrong_key = client.get("/", params={"key": "wrong-key"})
    assert wrong_key.status_code == 401
    assert wrong_key.text == ADMIT
    assert "set-cookie" not in wrong_key.headers

    admitted = client.get("/", params={"key": KEY})
    assert admitted.status_code == 303
    assert admitted.headers["location"] == "/"
    assert_secure(admitted)
    cookie = admitted.headers["set-cookie"]
    morsel = http.cookies.SimpleCookie(cookie)["po_window"]
    assert morsel.value != KEY
    assert morsel["httponly"]
    assert str(morsel["samesite"]).lower() == "strict"
    assert morsel["path"] == "/"
    assert not morsel["secure"]
    assert not morsel["max-age"]
    assert not morsel["expires"]
    assert "HttpOnly" in cookie
    assert "samesite=strict" in cookie.lower()
    assert "Path=/" in cookie

    again = client.get("/", params={"key": KEY})
    assert again.status_code == 303
    assert http.cookies.SimpleCookie(again.headers["set-cookie"])[
        "po_window"
    ].value == (morsel.value)

    client.cookies.set("po_window", morsel.value)
    page = client.get("/")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert 'id="columns"' in page.text
    assert "/static/window.css" in page.text
    assert "/static/window.js" in page.text
    for path in paths:
        if path == "/":
            continue
        assert client.get(path).status_code == 200


def test_host_must_be_loopback_with_the_window_port(authed: TestClient) -> None:
    session = next(
        cookie.value for cookie in authed.cookies.jar if cookie.name == "po_window"
    )
    for host in (f"evil.example:{PORT}", f"127.0.0.1:{PORT + 1}", "127.0.0.1"):
        response = authed.get("/api/boxes", headers={"Host": host})
        assert response.status_code == 421, host
        assert response.content == b""
        assert_secure(response)
    for host in (f"127.0.0.1:{PORT}", f"localhost:{PORT}", f"[::1]:{PORT}"):
        response = authed.get("/api/boxes", headers={"Host": host})
        assert response.status_code == 200, host

    status, body, raw_headers = raw_response(
        authed.app,
        [(b"cookie", f"po_window={session}".encode())],
    )
    assert status == 421
    assert body == b""
    header_map = {key.decode().lower(): value.decode() for key, value in raw_headers}
    assert header_map["content-security-policy"] == CSP
    assert header_map["cache-control"] == "no-store"

    authed.cookies.clear()
    refused = authed.get("/api/boxes", headers={"Host": f"evil.example:{PORT}"})
    assert refused.status_code == 421
    assert refused.content == b""


def test_boxes_lists_active_boxes_troy_first(authed: TestClient, conn) -> None:
    with conn:
        conn.execute(
            "INSERT INTO boxes (box_id, display_name, notify_kind, active)"
            " VALUES ('alpha', 'Alpha', 'none', 1)"
        )
    assert authed.get("/api/boxes").json() == [
        {"box_id": "troy", "display_name": "Troy"},
        {"box_id": "alpha", "display_name": "Alpha"},
        {"box_id": "claude_code", "display_name": "Claude Code"},
        {"box_id": "claude_desktop", "display_name": "Claude Desktop"},
    ]
    with conn:
        conn.execute("UPDATE boxes SET active = 0 WHERE box_id = 'alpha'")
    assert authed.get("/api/boxes").json() == [
        {"box_id": "troy", "display_name": "Troy"},
        {"box_id": "claude_code", "display_name": "Claude Code"},
        {"box_id": "claude_desktop", "display_name": "Claude Desktop"},
    ]
    for box in authed.get("/api/boxes").json():
        assert set(box) == {"box_id", "display_name"}


def test_mail_headers(authed: TestClient, seeded: Seeded) -> None:
    mail_items = authed.get("/api/mail").json()
    assert mail_items == newest_first(mail_items)
    assert len(mail_items) == 29
    for item in mail_items:
        assert set(item) == HEADER_KEYS

    note_rows = [item for item in mail_items if item["message_id"] == seeded.note]
    assert [item["recipient_box"] for item in note_rows] == ["claude_code", "troy"]
    assert all(
        item["kind"] == "note" and item["recipient_repo"] is None for item in note_rows
    )

    task_rows = [item for item in mail_items if item["message_id"] == seeded.task]
    assert len(task_rows) == 1
    assert task_rows[0]["kind"] == "task"
    assert task_rows[0]["recipient_box"] == "claude_code"
    assert task_rows[0]["recipient_repo"] == "repo-a"
    assert task_rows[0]["summary"] == "do the thing"

    file_rows = [item for item in mail_items if item["message_id"] == seeded.file_id]
    assert len(file_rows) == 1
    assert file_rows[0]["has_files"] is True
    assert all(
        item["has_files"] is False
        for item in mail_items
        if item["message_id"] != seeded.file_id
    )

    desktop = [item for item in mail_items if item["recipient_box"] == "claude_desktop"]
    acked = [item for item in desktop if item["acked_at"] is not None]
    unacked = [item for item in desktop if item["acked_at"] is None]
    assert {item["message_id"] for item in acked} == set(seeded.acked)
    assert len(acked) == 21
    assert [item["message_id"] for item in unacked] == [seeded.pending]
    assert all(
        item["read_at"] is None and item["notified_at"] is None for item in unacked
    )


def test_mail_keeps_acked_letters_for_8_hours(
    authed: TestClient, conn, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(db, "utc_now", lambda: "2026-12-04T12:00:00.000Z")
    letters = {
        name: send(conn, "troy", to="claude_code", summary=name)["message_id"]
        for name in ("recent", "boundary", "stale", "old_open")
    }
    with conn:
        conn.executemany(
            "UPDATE deliveries SET acked_at = ? WHERE message_id = ?",
            [
                ("2026-12-04T04:01:00.000Z", letters["recent"]),
                ("2026-12-04T04:00:00.000Z", letters["boundary"]),
                ("2026-12-04T03:59:00.000Z", letters["stale"]),
            ],
        )
        conn.execute(
            "UPDATE messages SET created_at = '2026-11-01T00:00:00.000Z'"
            " WHERE message_id = ?",
            (letters["old_open"],),
        )

    for params in ({}, {"since": "0" * 26}):
        listed = {
            item["message_id"]
            for item in authed.get("/api/mail", params=params).json()
            if item["recipient_box"] == "claude_code"
        }
        assert letters["recent"] in listed
        assert letters["boundary"] in listed
        assert letters["stale"] not in listed
        assert letters["old_open"] in listed


def test_mail_keeps_at_most_100_acked_per_box(
    authed: TestClient, conn, seeded: Seeded
) -> None:
    sent = [
        send(conn, "troy", to="claude_code", summary=f"handled {number}")["message_id"]
        for number in range(101)
    ]
    for message_id in reversed(sent):
        ack(conn, "claude_code", message_id)

    mail_items = authed.get("/api/mail").json()
    acked = [
        item["message_id"]
        for item in mail_items
        if item["recipient_box"] == "claude_code" and item["acked_at"] is not None
    ]
    assert len(acked) == 100
    assert set(acked) == set(sent[:-1])
    desktop = [item for item in mail_items if item["recipient_box"] == "claude_desktop"]
    assert {
        item["message_id"] for item in desktop if item["acked_at"] is not None
    } == set(seeded.acked)
    assert [item["message_id"] for item in desktop if item["acked_at"] is None] == [
        seeded.pending
    ]


def test_mail_and_message_carry_the_screening(
    authed: TestClient, seeded: Seeded
) -> None:
    by_id = {
        (item["message_id"], item["recipient_box"]): item["screening"]
        for item in authed.get("/api/mail").json()
    }
    assert by_id[(seeded.note, "claude_code")] == {
        "status": "queued",
        "rules": [],
        "review": None,
    }
    assert by_id[(seeded.note, "troy")] == {
        "status": "queued",
        "rules": [],
        "review": None,
    }
    assert by_id[(seeded.flagged, "troy")] == {
        "status": "flagged",
        "rules": ["R1", "R3"],
        "review": None,
    }
    assert by_id[(seeded.unscreened, "troy")] == {
        "status": "unscreened",
        "rules": [],
        "review": None,
    }
    screened = {seeded.note, seeded.flagged, seeded.unscreened}
    assert all(
        value is None
        for (message_id, _), value in by_id.items()
        if message_id not in screened
    )
    newer = authed.get("/api/mail", params={"since": seeded.reply}).json()
    assert [item["screening"]["status"] for item in newer] == [
        "unscreened",
        "flagged",
    ]

    assert authed.get(f"/api/messages/{seeded.flagged}").json()["screening"] == {
        "status": "flagged",
        "rules": ["R1", "R3"],
        "review": None,
        "reason": "Asks for it.",
    }
    assert authed.get(f"/api/messages/{seeded.note}").json()["screening"] == {
        "status": "queued",
        "rules": [],
        "review": None,
        "reason": None,
    }
    assert authed.get(f"/api/messages/{seeded.unscreened}").json()["screening"] == {
        "status": "unscreened",
        "rules": [],
        "review": None,
        "reason": "model timed out",
    }
    assert authed.get(f"/api/messages/{seeded.task}").json()["screening"] is None


def test_mail_returns_a_200_character_summary_whole(
    authed: TestClient, conn: sqlite3.Connection
) -> None:
    summary = "word " * 39 + "words"
    assert len(summary) == 200
    sent = send(conn, "troy", to="claude_code", summary=summary)
    summaries = [
        item["summary"]
        for item in authed.get("/api/mail").json()
        if item["message_id"] == sent["message_id"]
    ]
    assert summaries == [summary]


def test_since_filters_and_rejects_a_bad_id(authed: TestClient, seeded: Seeded) -> None:
    full = authed.get("/api/mail").json()
    earlier = full[-1]["message_id"]
    newer = authed.get("/api/mail", params={"since": earlier}).json()
    assert newer == [item for item in full if item["message_id"] > earlier]
    assert newer
    assert authed.get("/api/mail", params={"since": full[0]["message_id"]}).json() == []
    assert authed.get("/api/mail", params={"since": "0" * 26}).json() == full
    bad = authed.get("/api/mail", params={"since": "not-a-ulid"})
    assert bad.status_code == 400
    assert bad.json() == {"error": "since must be a message id"}
    assert_secure(bad)
    lowered = authed.get("/api/mail", params={"since": seeded.note.lower()})
    assert lowered.status_code == 400
    assert lowered.json() == {"error": "since must be a message id"}


def test_message_shape(authed: TestClient, seeded: Seeded) -> None:
    file_body = authed.get(f"/api/messages/{seeded.file_id}").json()
    assert set(file_body) == MESSAGE_KEYS
    assert file_body["parts"] == [
        {"file": {"filename": "x.md", "media_type": "text/markdown", "size_bytes": 9}}
    ]
    raw = authed.get(f"/api/messages/{seeded.file_id}").text
    assert "blob:sha256:" not in raw
    assert seeded.blob_id not in raw
    assert file_body["response_expected"] is None
    assert file_body["expires_at"] is None
    assert file_body["in_reply_to"] is None
    assert file_body["origin"] == "agent"
    assert file_body["sender_box"] == "troy"
    assert file_body["kind"] == "note"
    assert file_body["thread"] == [
        {
            "message_id": seeded.file_id,
            "sender_box": "troy",
            "summary": "the file",
            "created_at": file_body["created_at"],
        }
    ]

    note = authed.get(f"/api/messages/{seeded.note}").json()
    assert note["parts"] == [{"text": "hello both"}]
    assert note["deliveries"] == [
        {
            "recipient_box": "claude_code",
            "recipient_repo": None,
            "read_at": None,
            "acked_at": None,
            "notified_at": None,
        },
        {
            "recipient_box": "troy",
            "recipient_repo": None,
            "read_at": None,
            "acked_at": None,
            "notified_at": None,
        },
    ]
    assert [item["message_id"] for item in note["thread"]] == [
        seeded.note,
        seeded.reply,
    ]

    reply = authed.get(f"/api/messages/{seeded.reply}").json()
    assert reply["parts"] == [{"data": {"ok": True}}]
    assert reply["in_reply_to"] == seeded.note
    assert reply["response_expected"] is False
    assert reply["sender_box"] == "claude_code"
    assert [item["message_id"] for item in reply["thread"]] == [
        seeded.note,
        seeded.reply,
    ]
    assert reply["thread"][0]["sender_box"] == "troy"
    assert reply["thread"][0]["summary"] == "for both"
    assert reply["thread"][1]["sender_box"] == "claude_code"
    assert reply["thread"][1]["summary"] == "replying"
    for item in reply["thread"]:
        assert set(item) == {"message_id", "sender_box", "summary", "created_at"}

    task = authed.get(f"/api/messages/{seeded.task}").json()
    assert task["kind"] == "task"
    assert task["repo_id"] == "repo-a"
    assert task["task_id"] == seeded.task
    assert task["task_state"] == "submitted"
    assert task["response_expected"] is True
    assert task["deliveries"] == [
        {
            "recipient_box": "claude_code",
            "recipient_repo": "repo-a",
            "read_at": None,
            "acked_at": None,
            "notified_at": None,
        }
    ]


def test_message_404s(authed: TestClient, seeded: Seeded) -> None:
    for message_id in ("abc", seeded.file_id.lower(), ids.new_ulid()):
        response = authed.get(f"/api/messages/{message_id}")
        assert response.status_code == 404
        assert response.json() == {"error": "message not found"}
        assert_secure(response)


def test_missing_blob_row_falls_back_to_the_part(
    authed: TestClient, conn, seeded: Seeded
) -> None:
    bare = send(
        conn,
        "troy",
        to="troy",
        summary="bare file",
        parts=[{"url": f"blob:sha256:{seeded.blob_id}"}],
    )
    with conn:
        conn.execute("DELETE FROM blob_uploads WHERE blob_id = ?", (seeded.blob_id,))
        conn.execute("DELETE FROM blobs WHERE blob_id = ?", (seeded.blob_id,))
    kept = authed.get(f"/api/messages/{seeded.file_id}").json()
    assert kept["parts"] == [
        {
            "file": {
                "filename": "kept.md",
                "media_type": "text/plain",
                "size_bytes": None,
            }
        }
    ]
    fallen = authed.get(f"/api/messages/{bare['message_id']}").json()
    assert fallen["parts"] == [
        {"file": {"filename": None, "media_type": None, "size_bytes": None}}
    ]
    text = authed.get(f"/api/messages/{seeded.file_id}").text
    assert "blob:sha256:" not in text
    assert seeded.blob_id not in text


def test_security_headers_on_every_response_kind(
    authed: TestClient, seeded: Seeded
) -> None:
    admitted = authed.get("/", params={"key": KEY})
    assert admitted.status_code == 303
    assert_secure(admitted)

    ok_json = authed.get("/api/boxes")
    assert ok_json.status_code == 200
    assert ok_json.headers["content-type"].startswith("application/json")
    assert_secure(ok_json)

    ok_html = authed.get("/")
    assert ok_html.status_code == 200
    assert_secure(ok_html)

    static = authed.get("/static/window.js")
    assert static.status_code == 200
    assert "textContent" in static.text
    assert "innerHTML" not in static.text
    assert_secure(static)
    css = authed.get("/static/window.css")
    assert css.status_code == 200
    assert_secure(css)

    bad_since = authed.get("/api/mail", params={"since": "not-a-ulid"})
    assert bad_since.status_code == 400
    assert_secure(bad_since)

    missing = authed.get("/api/messages/abc")
    assert missing.status_code == 404
    assert_secure(missing)

    wrong_host = authed.get("/api/mail", headers={"Host": f"evil.example:{PORT}"})
    assert wrong_host.status_code == 421
    assert wrong_host.content == b""
    assert_secure(wrong_host)

    method = authed.post("/api/boxes")
    assert method.status_code == 405
    assert_secure(method)

    authed.cookies.clear()
    denied = authed.get("/api/boxes")
    assert denied.status_code == 401
    assert denied.text == ADMIT
    assert_secure(denied)


def test_requests_do_not_change_the_store(
    authed: TestClient, seeded: Seeded, postoffice_home: Path
) -> None:
    before = snapshot(postoffice_home)
    assert authed.get("/", params={"key": KEY}).status_code == 303
    assert authed.get("/").status_code == 200
    assert authed.get("/api/boxes").status_code == 200
    assert authed.get("/api/mail").status_code == 200
    assert authed.get("/api/mail", params={"since": seeded.note}).status_code == 200
    assert authed.get("/api/mail", params={"since": "not-a-ulid"}).status_code == 400
    assert authed.get(f"/api/messages/{seeded.file_id}").status_code == 200
    assert authed.get(f"/api/messages/{seeded.note}").status_code == 200
    assert authed.get(f"/api/messages/{seeded.reply}").status_code == 200
    assert authed.get(f"/api/messages/{seeded.flagged}").status_code == 200
    assert authed.get("/api/messages/abc").status_code == 404
    assert authed.get(f"/api/messages/{seeded.file_id.lower()}").status_code == 404
    assert authed.get(f"/api/messages/{ids.new_ulid()}").status_code == 404
    assert authed.get("/static/window.js").status_code == 200
    assert authed.get("/static/window.css").status_code == 200
    assert authed.post("/api/boxes").status_code == 405
    assert (
        authed.get("/api/boxes", headers={"Host": f"evil.example:{PORT}"}).status_code
        == 421
    )
    authed.cookies.clear()
    assert authed.get("/api/boxes").status_code == 401
    assert authed.get("/", params={"key": "wrong-key"}).status_code == 401
    after = snapshot(postoffice_home)
    assert after == before
    connection = sqlite3.connect(postoffice_home / "postoffice.db")
    try:
        unread = connection.execute(
            "SELECT read_at, acked_at, notified_at FROM deliveries"
            " WHERE message_id = ?",
            (seeded.pending,),
        ).fetchall()
    finally:
        connection.close()
    assert unread == [(None, None, None)]


def test_each_request_opens_its_own_read_only_connection(
    authed: TestClient, monkeypatch: pytest.MonkeyPatch, postoffice_home: Path
) -> None:
    opened: list[tuple[Any, tuple[Any, ...], dict[str, Any]]] = []
    real_connect = sqlite3.connect

    def capture(database: Any, *args: Any, **kwargs: Any) -> Any:
        opened.append((database, args, kwargs))
        return real_connect(database, *args, **kwargs)

    monkeypatch.setattr("postoffice.window.sqlite3.connect", capture)
    assert authed.get("/api/boxes").status_code == 200
    assert authed.get("/api/mail").status_code == 200
    expected = (postoffice_home / "postoffice.db").absolute().as_uri() + "?mode=ro"
    assert len(opened) == 2
    for database, args, kwargs in opened:
        assert database == expected
        assert args == ()
        assert kwargs == {"uri": True}
    probe = real_connect(expected, uri=True)
    try:
        with pytest.raises(sqlite3.OperationalError):
            probe.execute("UPDATE boxes SET display_name = display_name")
    finally:
        probe.close()


def test_read_only_uri_with_a_space_in_the_home(tmp_path: Path, monkeypatch) -> None:
    home = tmp_path / "post office"
    monkeypatch.setenv("POSTOFFICE_HOME", str(home))
    connection = db.connect()
    connection.close()
    app = window.build_window_app(home, KEY, PORT)
    with TestClient(app, base_url=BASE, follow_redirects=False) as client:
        response = client.get("/", params={"key": KEY})
        assert response.status_code == 303
        client.cookies.set("po_window", response.cookies["po_window"])
        assert [box["box_id"] for box in client.get("/api/boxes").json()] == [
            "troy",
            "claude_code",
            "claude_desktop",
        ]


def test_placeholder_page_has_no_inline_script_or_style(authed: TestClient) -> None:
    html = authed.get("/").text
    assert "<style" not in html
    assert "style=" not in html
    assert "<script" in html
    assert all("src=" in tag for tag in html.split("<script")[1:])
    javascript = authed.get("/static/window.js").text
    assert "textContent" in javascript
    assert "innerHTML" not in javascript
    assert 'fetch("/api/boxes")' in javascript


def test_admin_page_is_the_back_office(authed: TestClient) -> None:
    page = authed.get("/admin")
    assert page.status_code == 200
    assert "Back office" in page.text
