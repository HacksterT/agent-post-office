"""The window: the owner's browser view of every box's mail, and troy's pen.

`postoffice window` runs this app on loopback, separate from the MCP server.
Every response carries SECURITY_HEADERS. Every request passes the Host check
(421 unless `Host` is a loopback name with the window's port) and then
admission: `GET /?key=<launch key>` sets the session cookie and redirects to
`/`; any other request without that cookie gets 401. The launch key, the
session value and the CSRF value live in memory only, so a new launch
invalidates them. Each read request reads the store through its own `mode=ro`
connection, so viewing never changes it.

`POST /api/send` (CSRF value, exact `Origin` and a JSON body required, else
403 `Refused.`; a body over SEND_BODY_MAX_BYTES gets 413) calls the post
office server's own `send` tool over MCP with troy's Keychain token, so the
server stamps, scans, audits and pushes the message as for any agent.

The window writes the store only for admin actions, the `POST` routes under
`/api/admin/`. Each passes the same guard as `/api/send` and a body cap of
ADMIN_BODY_MAX_BYTES before its body is parsed or the store is opened, then
opens its own `db.connect`, makes the change with the CLI's shared function
in `admin` and writes the CLI's audit row plus ` via=window` in one
transaction. A refusal rolls back and writes no row. `GET /api/admin/tokens`
also writes the store: it lists the credentials on a `db.connect` and writes
the CLI's `admin_tokens` row in the same transaction. The token routes never
return a token: an issued token goes only to the Keychain and/or the box's
token file, and responses carry its 8-character hash prefix. The Certified
routes list held letters on the read-only connection, and release (with the
PIN from the POST body, never kept) or reject one through `admin`, whose
functions write their own transaction and audit row. `GET /api/counter`
reads the open counter's closing time on the read-only connection; the
counter routes open it with the PIN (from the POST body, never kept) or close
it through `counter`, whose rows carry ` via=window`.
"""

import hmac
import json
import os
import secrets
import sqlite3
from collections.abc import Awaitable, Callable
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple, TypeVar

import anyio
import anyio.to_thread
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import CallToolResult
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

from postoffice import (
    admin,
    audit,
    auth,
    counter,
    db,
    ids,
    mail,
    screening_log,
    shim,
    token,
)
from postoffice.server import header_values

T = TypeVar("T")

STATIC_DIR = Path(__file__).parent / "window"
COOKIE = "po_window"
ADMIT_TEXT = "Open the link postoffice window printed."
HANDLED_HOLD_HOURS = 8
HANDLED_CAP_PER_BOX = 100
SENDER = "troy"
CSRF_HEADER = "x-window-csrf"
REFUSED = "Refused."
SEND_DEADLINE_SECONDS = 10.0
INACTIVE = "The troy box is not active."
NO_TOKEN = (
    "No token for troy in the Keychain."
    " Run: postoffice admin issue-token troy --keychain"
)
TOKEN_REFUSED = (
    "The post office server refused the troy token."
    " Run: postoffice admin issue-token troy --keychain"
)
NOT_OBJECT = "The request body must be a JSON object."
NOT_UNICODE = "The request body must be valid Unicode text."
SEND_BODY_MAX_BYTES = 512 * 1024
SEND_TOO_LARGE = f"The request body is over {SEND_BODY_MAX_BYTES} bytes."
SEND_FIELDS = ("kind", "summary", "text")
TO_MAX = 16
TO_LIST = f"to must be a box id or a list of 1 to {TO_MAX} different box ids."
ADMIN_BODY_MAX_BYTES = 16384
ADMIN_TOO_LARGE = f"The request body is over {ADMIN_BODY_MAX_BYTES} bytes."
TROY_STAYS = (
    "The window can't deactivate troy. Use postoffice admin deactivate-box troy."
)
NO_DESTINATION = "Choose the Keychain, the token file, or both."
TROY_KEYCHAIN_ONLY = "troy's token goes in the Keychain only."
FILE_REPLACED = (
    "The token file held an earlier token, which is still live."
    " Find it in the token list and revoke it."
)
TROY_EARLIER_LIVE = (
    "An earlier troy credential is still live. Find it in the token list and revoke it."
)
WRITE_FAILED = {
    "keychain": "The Keychain write failed. The new credential was revoked.",
    "token_file": "The token file write failed. The new credential was revoked.",
}
TROY_REVOKED = (
    "The window can't send as troy until you issue a new troy token to the Keychain."
)
TOKEN_DESTINATIONS = ("keychain", "token_file")
WRONG_PIN = "Wrong PIN."
PIN_STRING = "pin must be a string."
ACK_ID = "message_id must be a message id."
REVIEW_MARK = "mark must be agree or too-strict."
REVIEW_MARKS = ("agree", "too-strict")
OPTIONAL_SEND_FIELDS = ("repo", "in_reply_to")
REPLY_WANTED = "response_expected must be true or false."
SECURITY_HEADERS = {
    "content-security-policy": (
        "default-src 'none'; script-src 'self'; style-src 'self';"
        " img-src 'self'; connect-src 'self'; font-src 'self';"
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
# The names of a MAIL_SQL row's columns, in order.
COUNTER_KEYS = (
    *HEADER_KEYS,
    "parts_json",
    "status",
    "rules",
    "mark",
    "owed",
    "response_expected",
)
# Per active box: every unacked delivery, plus the deliveries acked at or after
# the cutoff (the first parameter, HANDLED_HOLD_HOURS before the request), at
# most the HANDLED_CAP_PER_BOX with the latest acked_at. The time filter and
# the ranking run before the `since` filter. Each row ends with parts_json,
# the letter's screening status and rules, Troy's review mark, 1 when the
# recipient owes the letter a reply (mail.OWED), else 0, and the letter's
# response_expected (0, 1 or NULL). Certified and rejected letters are left
# out by mail.NOT_HELD.
MAIL_SQL = f"""
WITH ranked AS (
  SELECT d.*, ROW_NUMBER() OVER (
    PARTITION BY d.recipient_box, d.acked_at IS NULL
    ORDER BY d.acked_at DESC, d.message_id DESC
  ) AS acked_rank
  FROM deliveries d
  WHERE d.acked_at IS NULL OR d.acked_at >= ?
)
SELECT d.message_id, m.thread_id, m.sender_box, d.recipient_box,
  d.recipient_repo, m.kind, m.summary, m.task_state, m.created_at,
  d.read_at, d.acked_at, d.notified_at, m.parts_json, s.status, s.rules,
  r.mark, {mail.OWED} AS owed, m.response_expected
FROM ranked d
JOIN messages m ON m.message_id = d.message_id
LEFT JOIN screenings s ON s.message_id = d.message_id
LEFT JOIN screening_reviews r ON r.message_id = d.message_id
JOIN boxes b ON b.box_id = d.recipient_box AND b.active = 1
WHERE (d.acked_at IS NULL OR d.acked_rank <= {HANDLED_CAP_PER_BOX})
  AND d.message_id > ?
  AND {mail.NOT_HELD}
ORDER BY d.message_id DESC, d.recipient_box
"""


def handled_cutoff() -> str:
    """Return the time HANDLED_HOLD_HOURS before now, formatted as db.utc_now."""
    cutoff = datetime.fromisoformat(db.utc_now()) - timedelta(hours=HANDLED_HOLD_HOURS)
    return cutoff.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def counter_rows(conn: sqlite3.Connection, since: str = "") -> list[Any]:
    """Return the counter's MAIL_SQL rows after `since` (all for ""), cut off now."""
    return conn.execute(MAIL_SQL, (handled_cutoff(), since)).fetchall()


class OwedSummary(NamedTuple):
    """The owed counts the window and glance show, from one mail.owed read."""

    # Each active box's overdue owed deliveries, troy's included, keyed by box
    # id; a box with none is left out.
    overdue: dict[str, int]
    # Troy's owed deliveries at any age: the letters waiting on his answer.
    # 0 while troy is inactive, since his column is gone then.
    to_answer: int


def owed_summary(conn: sqlite3.Connection) -> OwedSummary:
    """Return the overdue owed deliveries by box and troy's owed deliveries."""
    active = {box_id for box_id, _name in active_boxes(conn)}
    overdue: dict[str, int] = {}
    to_answer = 0
    for owed in mail.owed(conn):
        debtor = owed["debtor_box"]
        if debtor not in active:
            continue
        if owed["overdue"]:
            overdue[debtor] = overdue.get(debtor, 0) + 1
        if debtor == SENDER:
            to_answer += 1
    return OwedSummary(overdue, to_answer)


def owed_total(by_box: dict[str, int]) -> int:
    """Return the overdue owed deliveries in `by_box` that troy does not owe."""
    return sum(count for box_id, count in by_box.items() if box_id != SENDER)


def active_boxes(conn: sqlite3.Connection) -> list[tuple[str, str]]:
    """Return every active box as `(box_id, display_name)`, troy first, then by id."""
    return conn.execute(
        "SELECT box_id, display_name FROM boxes WHERE active = 1"
        " ORDER BY box_id != 'troy', box_id"
    ).fetchall()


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


def send_allowed(request: Request, csrf: str) -> bool:
    """Whether a send carries the CSRF value, the window's Origin and JSON.

    The Origin must be exactly `http://` plus the Host, which Gate has
    already confined to the window's loopback names and port.
    """
    given = request.headers.getlist(CSRF_HEADER)
    if len(given) != 1 or not same_secret(given[0], csrf):
        return False
    origins = request.headers.getlist("origin")
    if origins != [f"http://{request.headers['host']}"]:
        return False
    types = request.headers.getlist("content-type")
    if len(types) != 1:
        return False
    return types[0].partition(";")[0].strip().lower() == "application/json"


async def send_body(request: Request, limit: int) -> bytes | None:
    """Return a request's body, or None once it is over `limit` bytes.

    A Content-Length over the cap is refused unread, and the bytes read are
    counted too, so a missing or understated header cannot pass the cap.
    """
    try:
        declared = int(request.headers.get("content-length", ""))
    except ValueError:
        declared = 0
    if declared > limit:
        return None
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


async def admin_fields(request: Request, csrf: str) -> dict[str, Any] | Response:
    """Return an admin POST's JSON object body, or the response refusing it.

    The guard (403) runs before the body is read and the cap (413) before it
    is parsed; neither opens the store.
    """
    if not send_allowed(request, csrf):
        return PlainTextResponse(REFUSED, 403)
    body = await send_body(request, ADMIN_BODY_MAX_BYTES)
    if body is None:
        return JSONResponse({"error": ADMIN_TOO_LARGE}, 413)
    try:
        fields = json.loads(body)
    except ValueError:
        return JSONResponse({"error": NOT_OBJECT}, 400)
    if not isinstance(fields, dict):
        return JSONResponse({"error": NOT_OBJECT}, 400)
    try:
        json.dumps(fields, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        return JSONResponse({"error": NOT_UNICODE}, 400)
    return fields


def repo_path_refusal(path: str) -> str | None:
    """The window's rule a repo path breaks, or None for a folder in ~/Projects.

    Symlinks are resolved in both the path and ~/Projects before the parent
    is compared.
    """
    if not os.path.isabs(path):
        return "repo path must be absolute"
    if not os.path.exists(path):
        return "repo path does not exist"
    if not os.path.isdir(path):
        return "repo path is not a directory"
    projects = os.path.realpath(Path.home() / "Projects")
    if os.path.dirname(os.path.realpath(path)) != projects:
        return "repo path must be a folder directly inside ~/Projects"
    return None


def send_arguments(body: bytes) -> dict[str, Any] | str:
    """Return the `send` tool arguments for a request body, or an error text."""
    try:
        fields = json.loads(body)
    except ValueError:
        return NOT_OBJECT
    if not isinstance(fields, dict):
        return NOT_OBJECT
    to = fields.get("to")
    if isinstance(to, list):
        if (
            not 1 <= len(to) <= TO_MAX
            or not all(isinstance(box, str) for box in to)
            or len(set(to)) != len(to)
        ):
            return TO_LIST
    elif not isinstance(to, str):
        return "to must be a string."
    for name in SEND_FIELDS:
        if not isinstance(fields.get(name), str):
            return f"{name} must be a string."
    for name in OPTIONAL_SEND_FIELDS:
        if not isinstance(fields.get(name), str | None):
            return f"{name} must be a string or null."
    response_expected = fields.get("response_expected", False)
    if not isinstance(response_expected, bool):
        return REPLY_WANTED
    arguments: dict[str, Any] = {
        "to": to,
        "summary": fields["summary"],
        "parts": [{"text": fields["text"]}],
        "kind": fields["kind"],
    }
    for name in OPTIONAL_SEND_FIELDS:
        if fields.get(name) is not None:
            arguments[name] = fields[name]
    # Passed only when asked for, so the server's default stands otherwise.
    if response_expected:
        arguments["response_expected"] = True
    return arguments


async def call_send(
    url: str, token_value: str, arguments: dict[str, Any]
) -> CallToolResult | str:
    """Call the server's `send` as the token's box; a failure gives fixed text."""
    return await call_tool(url, token_value, "send", arguments)


async def call_tool(
    url: str, token_value: str, name: str, arguments: dict[str, Any]
) -> CallToolResult | str:
    """Call the server's tool `name` as the token's box; a failure gives fixed text."""
    url = shim.strip_userinfo(url)
    headers = {"Authorization": f"Bearer {token_value}"}
    timeout = httpx.Timeout(SEND_DEADLINE_SECONDS)
    statuses: list[int] = []
    result: CallToolResult | None = None

    async def record(response: httpx.Response) -> None:
        statuses.append(response.status_code)

    try:
        with anyio.fail_after(SEND_DEADLINE_SECONDS):
            async with (
                shim.http_client(headers=headers, timeout=timeout) as http,
                streamable_http_client(url, http_client=http) as (read, write, _),
                ClientSession(read, write) as session,
            ):
                http.event_hooks["response"].append(record)
                await session.initialize()
                result = await session.call_tool(name, arguments)
    # Transport failures arrive as exception groups whose text may name the
    # URL; none of it is returned or logged.
    except Exception:  # noqa: BLE001
        # A failure closing the session after the call still reports the
        # result: the call has happened.
        if result is not None:
            return result
        if 401 in statuses:
            return TOKEN_REFUSED
        return f"The post office server isn't answering at {url}."
    return result


def tool_error(result: CallToolResult) -> str:
    """The text of a tool error result."""
    return " ".join(block.text for block in result.content if block.type == "text")


def send_response(result: CallToolResult) -> Response:
    """Map a `send` tool result to the window's JSON response."""
    structured = result.structuredContent or {}
    if not result.isError:
        return JSONResponse({"message_id": structured.get("message_id")})
    text = tool_error(result)
    if structured.get("error") == "repo_required":
        return JSONResponse({"error": text, "repos": structured.get("repos")}, 400)
    return JSONResponse({"error": text}, 400)


def read_only(home: Path) -> sqlite3.Connection:
    """Open `<home>/postoffice.db` read-only through a `mode=ro` URI."""
    uri = (home / "postoffice.db").absolute().as_uri() + "?mode=ro"
    return sqlite3.connect(uri, uri=True)


def has_files(parts_json: str) -> bool:
    return any("url" in part for part in json.loads(parts_json))


def screening(
    status: str | None, rules: str | None, mark: str | None = None
) -> dict[str, Any] | None:
    """Return a letter's screening as `{status, rules, review}`, or None without a row.

    `review` is Troy's mark on the verdict, or None before he reviews it.
    """
    if status is None:
        return None
    return {
        "status": status,
        "rules": [] if rules is None else json.loads(rules),
        "review": mark,
    }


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


def build_window_app(
    home: Path, key: str, port: int, server_url: str = shim.DEFAULT_URL
) -> ASGIApp:
    """Build the window app for the store in `home`, admitting with `key`.

    `port` is the port the window binds, which the Host check requires.
    `server_url` is the MCP endpoint of the post office troy's sends go to.
    """
    session = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(32)

    def index(request: Request) -> Response:
        return FileResponse(STATIC_DIR / "index.html", media_type="text/html")

    def boxes(request: Request) -> Response:
        with closing(read_only(home)) as conn:
            rows = active_boxes(conn)
        return JSONResponse(
            [{"box_id": box_id, "display_name": name} for box_id, name in rows]
        )

    def send_state(request: Request) -> Response:
        with closing(read_only(home)) as conn:
            active = conn.execute(
                "SELECT 1 FROM boxes WHERE box_id = ? AND active = 1", (SENDER,)
            ).fetchone()
        reason = None
        if active is None:
            reason = INACTIVE
        elif token.load_keychain_token(SENDER) is None:
            reason = NO_TOKEN
        return JSONResponse(
            {"csrf": csrf, "can_send": reason is None, "reason": reason}
        )

    def repos(request: Request) -> Response:
        with closing(read_only(home)) as conn:
            rows = conn.execute(
                "SELECT repo_id, description FROM repos WHERE active = 1"
                " ORDER BY repo_id"
            ).fetchall()
        return JSONResponse(
            [{"repo_id": repo_id, "description": text} for repo_id, text in rows]
        )

    async def send(request: Request) -> Response:
        if not send_allowed(request, csrf):
            return PlainTextResponse(REFUSED, 403)
        body = await send_body(request, SEND_BODY_MAX_BYTES)
        if body is None:
            return JSONResponse({"error": SEND_TOO_LARGE}, 413)
        arguments = send_arguments(body)
        if isinstance(arguments, str):
            return JSONResponse({"error": arguments}, 400)
        # Read at each send, never kept: a revoked or replaced token takes
        # effect without restarting the window.
        token_value = await anyio.to_thread.run_sync(token.load_keychain_token, SENDER)
        if token_value is None:
            return JSONResponse({"error": NO_TOKEN}, 503)
        result = await call_send(server_url, token_value, arguments)
        if isinstance(result, str):
            return JSONResponse({"error": result}, 503)
        return send_response(result)

    async def ack(request: Request) -> Response:
        fields = await admin_fields(request, csrf)
        if isinstance(fields, Response):
            return fields
        message_id = fields.get("message_id")
        if not isinstance(message_id, str) or not ids.valid_ulid(message_id):
            return JSONResponse({"error": ACK_ID}, 400)
        # Read at each ack, never kept, like the token for a send.
        token_value = await anyio.to_thread.run_sync(token.load_keychain_token, SENDER)
        if token_value is None:
            return JSONResponse({"error": NO_TOKEN}, 503)
        result = await call_tool(
            server_url, token_value, "ack", {"message_id": message_id}
        )
        if isinstance(result, str):
            return JSONResponse({"error": result}, 503)
        if result.isError:
            return JSONResponse({"error": tool_error(result)}, 400)
        return JSONResponse({"message_id": message_id, "acked": True})

    def mail_headers(request: Request) -> Response:
        since = request.query_params.get("since")
        if since is not None and not ids.valid_ulid(since):
            return JSONResponse({"error": "since must be a message id"}, 400)
        with closing(read_only(home)) as conn:
            rows = counter_rows(conn, since or "")
        return JSONResponse(
            [
                {
                    **dict(zip(HEADER_KEYS, row[:-6])),
                    "has_files": has_files(row[-6]),
                    "screening": screening(row[-5], row[-4], row[-3]),
                    "owed": bool(row[-2]),
                    "response_expected": None if row[-1] is None else bool(row[-1]),
                }
                for row in rows
            ]
        )

    def owed_counts(request: Request) -> Response:
        with closing(read_only(home)) as conn:
            summary = owed_summary(conn)
        return JSONResponse(
            {
                "owed": owed_total(summary.overdue),
                "boxes": {
                    box_id: count
                    for box_id, count in summary.overdue.items()
                    if box_id != SENDER
                },
                "to_answer": summary.to_answer,
            }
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
            screened = conn.execute(
                "SELECT s.status, s.rules, r.mark, s.reason FROM screenings s"
                " LEFT JOIN screening_reviews r ON r.message_id = s.message_id"
                " WHERE s.message_id = ?",
                (message_id,),
            ).fetchone()
            summary = None if screened is None else screening(*screened[:3])
            found["screening"] = (
                None if summary is None else {**summary, "reason": screened[3]}
            )
        return JSONResponse(found)

    def admin_write(
        change: Callable[[sqlite3.Connection], T],
        action: str,
        detail: str | Callable[[T], str],
    ) -> T:
        """Make `change` and its audit row in one transaction on a new connection.

        `detail` is the row's detail, or a function giving it from the
        change's result. Runs in a worker thread. An `admin.Refused` or
        `auth.AuthError` rolls back and propagates.
        """
        conn = db.connect(home)
        try:
            with conn:
                result = change(conn)
                text = detail if isinstance(detail, str) else detail(result)
                audit.record(conn, None, action, detail=f"{text} via=window")
            return result
        finally:
            conn.close()

    async def admin_result(run: Callable[[], dict[str, Any] | Response]) -> Response:
        """Run `run` off the event loop; a refusal gives 400 with its text."""
        try:
            result = await anyio.to_thread.run_sync(run)
        except (admin.Refused, auth.AuthError) as exc:
            return JSONResponse({"error": str(exc)}, 400)
        if isinstance(result, Response):
            return result
        return JSONResponse(result)

    def admin_repos(request: Request) -> Response:
        with closing(read_only(home)) as conn:
            rows = admin.list_repos(conn)
        return JSONResponse(
            [
                {
                    "repo_id": repo.repo_id,
                    "path": repo.path,
                    "remote": repo.remote,
                    "description": repo.description,
                    "active": repo.active,
                }
                for repo in rows
            ]
        )

    async def admin_add_repo(request: Request) -> Response:
        fields = await admin_fields(request, csrf)
        if isinstance(fields, Response):
            return fields
        path = fields.get("path")
        if not isinstance(path, str):
            return JSONResponse({"error": "path must be a string."}, 400)
        description = fields.get("description")
        if not isinstance(description, str | None):
            return JSONResponse({"error": "description must be a string or null."}, 400)

        def run() -> dict[str, Any]:
            # The path rules run before git is called or the store is opened.
            refusal = repo_path_refusal(path)
            if refusal is not None:
                raise admin.Refused(refusal)
            repo_id = admin.derive_repo_id(os.path.basename(os.path.normpath(path)))
            remote = admin.origin_remote(path)
            stored = admin_write(
                lambda conn: admin.add_repo(conn, repo_id, path, remote, description),
                "admin_add_repo",
                f"repo={repo_id}",
            )
            return {"repo_id": repo_id, "path": stored, "remote": remote}

        return await admin_result(run)

    def admin_boxes(request: Request) -> Response:
        with closing(read_only(home)) as conn:
            rows = admin.list_boxes(conn)
        return JSONResponse(
            [
                {
                    "box_id": box.box_id,
                    "display_name": box.display_name,
                    "active": box.active,
                    "live_credentials": box.live_credentials,
                    "door": box.door,
                }
                for box in rows
            ]
        )

    async def admin_add_box(request: Request) -> Response:
        fields = await admin_fields(request, csrf)
        if isinstance(fields, Response):
            return fields
        for name in ("box_id", "name"):
            if not isinstance(fields.get(name), str):
                return JSONResponse({"error": f"{name} must be a string."}, 400)
        box_id: str = fields["box_id"]
        display_name: str = fields["name"]

        def run() -> dict[str, Any]:
            admin_write(
                lambda conn: admin.add_box(conn, box_id, display_name),
                "admin_add_box",
                f"box={box_id}",
            )
            return {"box_id": box_id, "display_name": display_name, "active": True}

        return await admin_result(run)

    def toggle(
        key: str,
        change: Callable[[sqlite3.Connection, str], None],
        action: str,
        active: bool,
    ) -> Callable[[Request], Awaitable[Response]]:
        """A route that sets the repo or box named by path param `key` to `active`.

        Its JSON object body is required and its fields are ignored.
        """
        name = key.removesuffix("_id")

        async def route(request: Request) -> Response:
            fields = await admin_fields(request, csrf)
            if isinstance(fields, Response):
                return fields
            target: str = request.path_params[key]
            if key == "box_id" and target == SENDER and not active:
                return JSONResponse({"error": TROY_STAYS}, 400)

            def run() -> dict[str, Any]:
                admin_write(
                    lambda conn: change(conn, target), action, f"{name}={target}"
                )
                return {key: target, "active": active}

            return await admin_result(run)

        return route

    def admin_tokens(request: Request) -> Response:
        rows = admin_write(
            admin.list_tokens, "admin_tokens", lambda rows: f"count={len(rows)}"
        )
        return JSONResponse(
            [
                {
                    "box_id": row.box_id,
                    "label": row.label,
                    "hash_prefix": row.hash_prefix,
                    "created_at": row.created_at,
                    "revoked_at": row.revoked_at,
                }
                for row in rows
            ]
        )

    async def admin_issue_token(request: Request) -> Response:
        fields = await admin_fields(request, csrf)
        if isinstance(fields, Response):
            return fields
        if not isinstance(fields.get("box_id"), str):
            return JSONResponse({"error": "box_id must be a string."}, 400)
        if not isinstance(fields.get("label"), str | None):
            return JSONResponse({"error": "label must be a string or null."}, 400)
        for name in TOKEN_DESTINATIONS:
            if not isinstance(fields.get(name, False), bool):
                return JSONResponse({"error": f"{name} must be true or false."}, 400)
        box_id: str = fields["box_id"]
        label: str | None = fields.get("label")
        keychain: bool = fields.get("keychain", False)
        token_file: bool = fields.get("token_file", False)
        if not keychain and not token_file:
            return JSONResponse({"error": NO_DESTINATION}, 400)
        if token_file and box_id == SENDER:
            return JSONResponse({"error": TROY_KEYCHAIN_ONLY}, 400)

        def detail(issued: admin.Issued) -> str:
            text = f"box={box_id} label={label or ''} hash={issued.hash_prefix}"
            return text if issued.failed is None else f"{text} failed; revoked"

        def run() -> dict[str, Any] | Response:
            # A failed destination still commits: the credential stays, revoked.
            issued = admin_write(
                lambda conn: admin.issue_token(
                    conn,
                    box_id,
                    label,
                    keychain=keychain,
                    env_path=None,
                    token_file=token_file,
                ),
                "admin_issue_token",
                detail,
            )
            if issued.failed is not None:
                return JSONResponse({"error": WRITE_FAILED[issued.failed]}, 500)
            result: dict[str, Any] = {
                "box_id": issued.box_id,
                "hash_prefix": issued.hash_prefix,
                "destinations": [
                    name
                    for name, chosen in zip(TOKEN_DESTINATIONS, (keychain, token_file))
                    if chosen
                ],
                "replaced_file": issued.replaced_file,
            }
            if issued.replaced_file:
                result["warning"] = FILE_REPLACED
            if box_id == SENDER and keychain and issued.earlier_live:
                result["warning"] = TROY_EARLIER_LIVE
            return result

        return await admin_result(run)

    async def admin_revoke_token(request: Request) -> Response:
        """Revoke one credential by hash prefix; the body's fields are ignored."""
        fields = await admin_fields(request, csrf)
        if isinstance(fields, Response):
            return fields
        prefix: str = request.path_params["hash_prefix"]

        def run() -> dict[str, Any]:
            box_id, revoked = admin_write(
                lambda conn: auth.revoke(conn, prefix),
                "admin_revoke",
                lambda found: f"box={found[0]} hash={found[1]}",
            )
            result = {"box_id": box_id, "hash_prefix": revoked}
            if box_id == SENDER:
                result["warning"] = TROY_REVOKED
            return result

        return await admin_result(run)

    def admin_certified(request: Request) -> Response:
        with closing(read_only(home)) as conn:
            letters = admin.list_certified(conn)
        return JSONResponse(
            [
                {
                    "message_id": letter.message_id,
                    "sender": letter.sender,
                    "recipients": letter.recipients,
                    "kind": letter.kind,
                    "repo": letter.repo,
                    "summary": letter.summary,
                    "rules": letter.rules,
                    "reason": letter.reason,
                    "created_at": letter.created_at,
                }
                for letter in letters
            ]
        )

    def decide(decision: Callable[[sqlite3.Connection], None]) -> None:
        """Run an `admin` decision on its own connection, in a worker thread."""
        conn = db.connect(home)
        try:
            decision(conn)
        finally:
            conn.close()

    async def admin_release(request: Request) -> Response:
        """Release a Certified letter with `{pin}`; the PIN is never echoed."""
        fields = await admin_fields(request, csrf)
        if isinstance(fields, Response):
            return fields
        pin_text = fields.get("pin")
        if not isinstance(pin_text, str):
            return JSONResponse({"error": PIN_STRING}, 400)
        message_id: str = request.path_params["message_id"]

        def run() -> dict[str, Any]:
            try:
                decide(
                    lambda conn: admin.release_certified(
                        conn, message_id, pin_text, via="window"
                    )
                )
            except admin.WrongPin:
                raise admin.Refused(WRONG_PIN) from None
            except admin.PinLocked as locked:
                raise admin.Refused(
                    f"The PIN is locked until {locked.until}."
                ) from None
            return {"message_id": message_id, "status": "released"}

        return await admin_result(run)

    async def admin_reject(request: Request) -> Response:
        """Reject a Certified letter; the body's fields are ignored."""
        fields = await admin_fields(request, csrf)
        if isinstance(fields, Response):
            return fields
        message_id: str = request.path_params["message_id"]

        def run() -> dict[str, Any]:
            decide(lambda conn: admin.reject_certified(conn, message_id, via="window"))
            return {"message_id": message_id, "status": "rejected"}

        return await admin_result(run)

    def counter_state(request: Request) -> Response:
        with closing(read_only(home)) as conn:
            until = counter.open_until(conn)
        return JSONResponse({"open_until": until})

    async def admin_open_counter(request: Request) -> Response:
        """Open the counter with `{pin}`; the PIN is never echoed."""
        fields = await admin_fields(request, csrf)
        if isinstance(fields, Response):
            return fields
        pin_text = fields.get("pin")
        if not isinstance(pin_text, str):
            return JSONResponse({"error": PIN_STRING}, 400)

        def run() -> dict[str, Any]:
            conn = db.connect(home)
            try:
                until = counter.open_counter(conn, pin_text, via="window")
            except admin.WrongPin:
                raise admin.Refused(WRONG_PIN) from None
            except admin.PinLocked as locked:
                raise admin.Refused(
                    f"The PIN is locked until {locked.until}."
                ) from None
            finally:
                conn.close()
            return {"open_until": until}

        return await admin_result(run)

    async def admin_close_counter(request: Request) -> Response:
        """Close the counter; the body's fields are ignored."""
        fields = await admin_fields(request, csrf)
        if isinstance(fields, Response):
            return fields

        def run() -> dict[str, Any]:
            conn = db.connect(home)
            try:
                with conn:
                    closed = counter.close_counter(conn, via="window")
            finally:
                conn.close()
            return {"closed": closed}

        return await admin_result(run)

    async def admin_review(request: Request) -> Response:
        """Mark a flagged letter reviewed with `{mark}` (agree or too-strict)."""
        fields = await admin_fields(request, csrf)
        if isinstance(fields, Response):
            return fields
        mark = fields.get("mark")
        if mark not in REVIEW_MARKS:
            return JSONResponse({"error": REVIEW_MARK}, 400)
        message_id: str = request.path_params["message_id"]

        def run() -> dict[str, Any]:
            conn = db.connect(home)
            try:
                with conn:
                    screening_log.review(conn, message_id, mark, None, via="window")
            finally:
                conn.close()
            return {"message_id": message_id, "review": mark}

        try:
            return await admin_result(run)
        except screening_log.Refused as exc:
            return JSONResponse({"error": str(exc)}, 400)

    app = Starlette(
        routes=[
            Route("/", index, methods=["GET"]),
            Route("/admin", index, methods=["GET"]),
            Route("/api/boxes", boxes, methods=["GET"]),
            Route("/api/session", send_state, methods=["GET"]),
            Route("/api/repos", repos, methods=["GET"]),
            Route("/api/send", send, methods=["POST"]),
            Route("/api/ack", ack, methods=["POST"]),
            Route(
                "/api/admin/screenings/{message_id}/review",
                admin_review,
                methods=["POST"],
            ),
            Route("/api/mail", mail_headers, methods=["GET"]),
            Route("/api/owed", owed_counts, methods=["GET"]),
            Route("/api/messages/{message_id}", message, methods=["GET"]),
            Route("/api/admin/repos", admin_repos, methods=["GET"]),
            Route("/api/admin/repos", admin_add_repo, methods=["POST"]),
            Route(
                "/api/admin/repos/{repo_id}/deactivate",
                toggle(
                    "repo_id", admin.deactivate_repo, "admin_deactivate_repo", False
                ),
                methods=["POST"],
            ),
            Route(
                "/api/admin/repos/{repo_id}/reactivate",
                toggle("repo_id", admin.reactivate_repo, "admin_reactivate_repo", True),
                methods=["POST"],
            ),
            Route("/api/admin/boxes", admin_boxes, methods=["GET"]),
            Route("/api/admin/boxes", admin_add_box, methods=["POST"]),
            Route(
                "/api/admin/boxes/{box_id}/deactivate",
                toggle("box_id", admin.deactivate_box, "admin_deactivate_box", False),
                methods=["POST"],
            ),
            Route(
                "/api/admin/boxes/{box_id}/reactivate",
                toggle("box_id", admin.reactivate_box, "admin_reactivate_box", True),
                methods=["POST"],
            ),
            Route("/api/admin/tokens", admin_tokens, methods=["GET"]),
            Route("/api/admin/tokens", admin_issue_token, methods=["POST"]),
            Route(
                "/api/admin/tokens/{hash_prefix}/revoke",
                admin_revoke_token,
                methods=["POST"],
            ),
            Route("/api/admin/certified", admin_certified, methods=["GET"]),
            Route(
                "/api/admin/certified/{message_id}/release",
                admin_release,
                methods=["POST"],
            ),
            Route(
                "/api/admin/certified/{message_id}/reject",
                admin_reject,
                methods=["POST"],
            ),
            Route("/api/counter", counter_state, methods=["GET"]),
            Route("/api/admin/counter/open", admin_open_counter, methods=["POST"]),
            Route("/api/admin/counter/close", admin_close_counter, methods=["POST"]),
            Mount("/static", StaticFiles(directory=STATIC_DIR)),
        ]
    )
    return SecurityHeaders(Gate(app, key, session, port))
