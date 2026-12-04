"""The window: the owner's read-only browser view of every box's mail.

`postoffice window` runs this app on loopback, separate from the MCP server.
Every response carries SECURITY_HEADERS. Every request passes the Host check
(421 unless `Host` is a loopback name with the window's port) and then
admission: `GET /?key=<launch key>` sets the session cookie and redirects to
`/`; any other request without that cookie gets 401. Both secrets live in
memory only, so a new launch invalidates them. Each API request reads the
store through its own `mode=ro` connection, so viewing never changes it.
"""

import hmac
import json
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import (
    FileResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from postoffice import ids, mail
from postoffice.server import header_values

STATIC_DIR = Path(__file__).parent / "window"
COOKIE = "po_window"
ADMIT_TEXT = "Open the link postoffice window printed."
ACKED_PER_BOX = 20
SECURITY_HEADERS = {
    "content-security-policy": (
        "default-src 'none'; script-src 'self'; style-src 'self';"
        " img-src 'self' data:; connect-src 'self'; font-src 'self';"
        " frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    ),
    "x-content-type-options": "nosniff",
    "referrer-policy": "no-referrer",
    "cache-control": "no-store",
}
HEADER_KEYS = (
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
)
MESSAGE_KEYS = (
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
)
DELIVERY_KEYS = (
    "recipient_box",
    "recipient_repo",
    "read_at",
    "acked_at",
    "notified_at",
)
THREAD_KEYS = ("message_id", "sender_box", "summary", "created_at")
# Per active box: every unacked delivery, plus the ACKED_PER_BOX deliveries
# with the latest acked_at. The ranking runs before the `since` filter.
MAIL_SQL = f"""
WITH ranked AS (
  SELECT d.*, ROW_NUMBER() OVER (
    PARTITION BY d.recipient_box, d.acked_at IS NULL
    ORDER BY d.acked_at DESC, d.message_id DESC
  ) AS acked_rank
  FROM deliveries d
)
SELECT d.message_id, m.thread_id, m.sender_box, d.recipient_box,
  d.recipient_repo, m.kind, m.summary, m.task_state, m.created_at,
  d.read_at, d.acked_at, d.notified_at, m.parts_json
FROM ranked d
JOIN messages m ON m.message_id = d.message_id
JOIN boxes b ON b.box_id = d.recipient_box AND b.active = 1
WHERE (d.acked_at IS NULL OR d.acked_rank <= {ACKED_PER_BOX})
  AND d.message_id > ?
ORDER BY d.message_id DESC, d.recipient_box
"""


def same_secret(given: str, secret: str) -> bool:
    """Compare a presented value with a secret in constant time."""
    return hmac.compare_digest(given.encode(), secret.encode())


class SecurityHeaders:
    """Set SECURITY_HEADERS on every HTTP response, replacing any the app set."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [
                    (key, value)
                    for key, value in message.get("headers", [])
                    if key.decode("latin-1").lower() not in SECURITY_HEADERS
                ]
                headers += [
                    (key.encode(), value.encode())
                    for key, value in SECURITY_HEADERS.items()
                ]
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)


class Gate:
    """The Host check, then admission by launch key or session cookie."""

    def __init__(self, app: ASGIApp, key: str, session: str, port: int) -> None:
        self.app = app
        self.key = key
        self.session = session
        self.hosts = {
            f"{host}:{port}".encode() for host in ("127.0.0.1", "localhost", "[::1]")
        }

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        hosts = header_values(scope, b"host")
        if len(hosts) != 1 or hosts[0] not in self.hosts:
            await Response(status_code=421)(scope, receive, send)
            return
        request = Request(scope)
        key = request.query_params.get("key")
        if request.method == "GET" and request.url.path == "/" and key is not None:
            if not same_secret(key, self.key):
                await PlainTextResponse(ADMIT_TEXT, 401)(scope, receive, send)
                return
            response = RedirectResponse("/", status_code=303)
            response.set_cookie(
                COOKIE, self.session, path="/", httponly=True, samesite="strict"
            )
            await response(scope, receive, send)
            return
        cookie = request.cookies.get(COOKIE)
        if cookie is None or not same_secret(cookie, self.session):
            await PlainTextResponse(ADMIT_TEXT, 401)(scope, receive, send)
            return
        await self.app(scope, receive, send)


def read_only(home: Path) -> sqlite3.Connection:
    """Open `<home>/postoffice.db` read-only through a `mode=ro` URI."""
    uri = (home / "postoffice.db").absolute().as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True)


def has_files(parts_json: str) -> bool:
    return any("url" in part for part in json.loads(parts_json))


def window_part(conn: sqlite3.Connection, part: dict[str, Any]) -> dict[str, Any]:
    """Return a stored part tagged by kind; a file part shows blob metadata only."""
    if "text" in part:
        return {"text": part["text"]}
    if "data" in part:
        return {"data": part["data"]}
    match = mail.BLOB_URL_PATTERN.fullmatch(part["url"])
    blob = None
    if match is not None:
        blob = conn.execute(
            "SELECT filename, media_type, size_bytes FROM blobs WHERE blob_id = ?",
            (match.group(1),),
        ).fetchone()
    if blob is None:
        blob = (part.get("filename"), part.get("mediaType"), None)
    return {"file": dict(zip(("filename", "media_type", "size_bytes"), blob))}


def build_window_app(home: Path, key: str, port: int) -> ASGIApp:
    """Build the window app for the store in `home`, admitting with `key`.

    `port` is the port the window binds, which the Host check requires.
    """
    session = secrets.token_urlsafe(32)

    def index(request: Request) -> Response:
        return FileResponse(STATIC_DIR / "index.html", media_type="text/html")

    def boxes(request: Request) -> Response:
        with closing(read_only(home)) as conn:
            rows = conn.execute(
                "SELECT box_id, display_name FROM boxes WHERE active = 1"
                " ORDER BY box_id != 'troy', box_id"
            ).fetchall()
        return JSONResponse(
            [{"box_id": box_id, "display_name": name} for box_id, name in rows]
        )

    def mail_headers(request: Request) -> Response:
        since = request.query_params.get("since")
        if since is not None and not ids.valid_ulid(since):
            return JSONResponse({"error": "since must be a message id"}, 400)
        with closing(read_only(home)) as conn:
            rows = conn.execute(MAIL_SQL, (since or "",)).fetchall()
        return JSONResponse(
            [
                {**dict(zip(HEADER_KEYS, row[:-1])), "has_files": has_files(row[-1])}
                for row in rows
            ]
        )

    def message(request: Request) -> Response:
        message_id: str = request.path_params["message_id"]
        if not ids.valid_ulid(message_id):
            return JSONResponse({"error": mail.NOT_FOUND}, 404)
        with closing(read_only(home)) as conn:
            row = conn.execute(
                f"SELECT {', '.join(MESSAGE_KEYS)}, parts_json FROM messages"
                " WHERE message_id = ?",
                (message_id,),
            ).fetchone()
            if row is None:
                return JSONResponse({"error": mail.NOT_FOUND}, 404)
            found = dict(zip(MESSAGE_KEYS, row[:-1]))
            if found["response_expected"] is not None:
                found["response_expected"] = bool(found["response_expected"])
            found["parts"] = [window_part(conn, part) for part in json.loads(row[-1])]
            found["deliveries"] = [
                dict(zip(DELIVERY_KEYS, delivery))
                for delivery in conn.execute(
                    f"SELECT {', '.join(DELIVERY_KEYS)} FROM deliveries"
                    " WHERE message_id = ? ORDER BY recipient_box",
                    (message_id,),
                )
            ]
            found["thread"] = [
                dict(zip(THREAD_KEYS, item))
                for item in conn.execute(
                    f"SELECT {', '.join(THREAD_KEYS)} FROM messages"
                    " WHERE thread_id = ? ORDER BY message_id",
                    (found["thread_id"],),
                )
            ]
        return JSONResponse(found)

    app = Starlette(
        routes=[
            Route("/", index, methods=["GET"]),
            Route("/api/boxes", boxes, methods=["GET"]),
            Route("/api/mail", mail_headers, methods=["GET"]),
            Route("/api/messages/{message_id}", message, methods=["GET"]),
            Mount("/static", StaticFiles(directory=STATIC_DIR)),
        ]
    )
    return SecurityHeaders(Gate(app, key, session, port))
