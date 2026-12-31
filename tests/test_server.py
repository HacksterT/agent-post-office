import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest
import uvicorn
from mcp.types import LATEST_PROTOCOL_VERSION

from postoffice import audit, auth, cli, db, server
from tests.helpers import (
    FakeClock,
    add_repo,
    audit_rows,
    call,
    execute,
    issue,
    mcp_session,
    send,
    text_of,
)

INPUT_FREE_TOOLS = {"whoami", "list_boxes", "list_repos"}
MARK_TOOLS = {"read", "ack"}
FILE_TOOLS = {"put_file", "get_file"}
TOOL_NAMES = (
    INPUT_FREE_TOOLS | MARK_TOOLS | FILE_TOOLS | {"send", "check_box", "get_thread"}
)
MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": LATEST_PROTOCOL_VERSION,
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}
TOOLS_LIST = {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}


def post(
    url: str,
    body: dict[str, Any],
    token: str | None = None,
    session_id: str | None = None,
    headers: dict[str, str] | None = None,
) -> httpx.Response:
    all_headers = dict(MCP_HEADERS)
    if token is not None:
        all_headers["Authorization"] = f"Bearer {token}"
    if session_id is not None:
        all_headers["mcp-session-id"] = session_id
        all_headers["mcp-protocol-version"] = LATEST_PROTOCOL_VERSION
    all_headers.update(headers or {})
    return httpx.post(f"{url}/mcp", json=body, headers=all_headers, timeout=10)


def rpc_message(response: httpx.Response) -> dict[str, Any]:
    """Return the JSON-RPC response carried by a JSON or SSE response body."""
    if response.headers["content-type"].startswith("application/json"):
        message: dict[str, Any] = response.json()
        return message
    for line in response.text.splitlines():
        if line.startswith("data:"):
            message = json.loads(line[len("data:") :])
            if "id" in message:
                return message
    raise AssertionError(f"no JSON-RPC response in {response.text!r}")


def open_session(url: str, token: str, headers: dict[str, str] | None = None) -> str:
    response = post(url, INITIALIZE, token, headers=headers)
    assert response.status_code == 200
    session_id = response.headers["mcp-session-id"]
    notification = {"jsonrpc": "2.0", "method": "notifications/initialized"}
    assert post(url, notification, token, session_id).status_code == 202
    return session_id


def raw_whoami(
    url: str, token: str, session_id: str, headers: dict[str, str] | None = None
) -> httpx.Response:
    body = {
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "whoami", "arguments": {}},
    }
    return post(url, body, token, session_id, headers)


@pytest.mark.anyio
async def test_lists_exactly_the_tools_and_whoami_names_the_box(url):
    async with mcp_session(url, issue("claude_code")) as (session, _):
        tools = await session.list_tools()
        assert {tool.name for tool in tools.tools} == TOOL_NAMES
        assert len(tools.tools) == 10
        assert await call(session, "whoami") == {
            "box_id": "claude_code",
            "current_repo": None,
            "repo_path": None,
            "protocol": 2,
        }
    async with mcp_session(url, issue("troy")) as (session, _):
        assert (await call(session, "whoami"))["box_id"] == "troy"


@pytest.mark.parametrize("body", [INITIALIZE, TOOLS_LIST])
@pytest.mark.parametrize(
    "authorization", [None, "", "Bearer", "bearer", "Basic dXNlcjpwYXNz", "po_abc"]
)
def test_missing_or_malformed_token_is_401(url, body, authorization):
    headers = {} if authorization is None else {"Authorization": authorization}
    response = post(url, body, headers=headers)
    assert response.status_code == 401
    assert not any(name in response.text for name in TOOL_NAMES)
    assert audit_rows() == []


def test_repeated_authorization_header_is_401(url):
    token = issue("claude_code")
    headers = [("Authorization", f"Bearer {token}")] * 2
    response = httpx.post(
        f"{url}/mcp",
        json=INITIALIZE,
        headers=[*MCP_HEADERS.items(), *headers],
        timeout=10,
    )
    assert response.status_code == 401


@pytest.mark.parametrize("method", ["GET", "DELETE"])
def test_other_methods_need_a_token(url, method):
    response = httpx.request(method, f"{url}/mcp", headers=MCP_HEADERS, timeout=10)
    assert response.status_code == 401


def assert_auth_fail(url: str, token: str) -> None:
    before = audit_rows()
    response = post(url, INITIALIZE, token)
    assert response.status_code == 401
    assert not any(name in response.text for name in TOOL_NAMES)
    added = audit_rows()[len(before) :]
    assert len(added) == 1
    box_id, action, detail = added[0]
    assert (box_id, action) == (None, "auth_fail")
    assert token not in (detail or "")
    assert auth.hash_token(token) not in (detail or "")


def test_revoked_token_is_401_with_one_auth_fail_row(url):
    token = issue("claude_code")
    conn = db.connect()
    try:
        with conn:
            auth.revoke(conn, auth.hash_token(token))
    finally:
        conn.close()
    assert_auth_fail(url, token)


def test_unknown_token_is_401_with_one_auth_fail_row(url):
    assert_auth_fail(url, "po_" + "x" * 43)


def test_inactive_box_token_is_401_with_one_auth_fail_row(url):
    token = issue("claude_desktop")
    execute("UPDATE boxes SET active = 0 WHERE box_id = 'claude_desktop'")
    assert_auth_fail(url, token)


def credential_rows() -> list[Any]:
    conn = db.connect()
    try:
        return conn.execute("SELECT * FROM credentials ORDER BY token_hash").fetchall()
    finally:
        conn.close()


@pytest.mark.anyio
async def test_deactivated_box_token_works_again_after_reactivate(url):
    token = issue("claude_desktop")
    issued = credential_rows()
    assert cli.main(["admin", "deactivate-box", "claude_desktop"]) == 0
    assert_auth_fail(url, token)

    assert cli.main(["admin", "reactivate-box", "claude_desktop"]) == 0
    async with mcp_session(url, token) as (session, _):
        assert (await call(session, "whoami"))["box_id"] == "claude_desktop"
    assert credential_rows() == issued


AUTH_FAIL_DETAIL = re.compile(
    r"hash=[0-9a-f]{8}( suppressed=[0-9]+)?|cap=[0-9]+ suppressed=[0-9]+"
)
BAD_A, BAD_B, BAD_C = ("po_" + letter * 43 for letter in "abc")


def prefix(token: str) -> str:
    return auth.hash_token(token)[: auth.MIN_PREFIX_LEN]


class Throttled:
    """AuthMiddleware on a fake clock, over a stub app that answers 204."""

    def __init__(self, home: Path) -> None:
        async def ok(scope, receive, send):
            await send({"type": "http.response.start", "status": 204, "headers": []})
            await send({"type": "http.response.body", "body": b""})

        self.clock = FakeClock()
        self.app = server.AuthMiddleware(ok, home, "internal", clock=self.clock)
        self.tokens: set[str] = set()

    async def status(self, token: str) -> int:
        transport = httpx.ASGITransport(app=self.app)
        headers = {"Authorization": f"Bearer {token}"}
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
            return (await c.post("/mcp", headers=headers)).status_code

    async def fail(self, token: str, times: int = 1) -> None:
        """Send `token` `times` times, each answered 401, with the tracker bounded."""
        self.tokens.add(token)
        for _ in range(times):
            assert await self.status(token) == 401
            assert len(self.app.auth_fails) <= server.AUTH_FAIL_MAX_PREFIXES

    def details(self) -> list[str]:
        """Return every auth_fail detail, checking none holds token material."""
        rows = audit_rows()
        assert all(row[:2] == (None, "auth_fail") for row in rows)
        details = [row[2] for row in rows]
        for detail in details:
            assert AUTH_FAIL_DETAIL.fullmatch(detail)
            for token in self.tokens:
                assert token not in detail
                assert auth.hash_token(token) not in detail
        return details


@pytest.fixture
def throttled(postoffice_home):
    return Throttled(postoffice_home)


@pytest.mark.anyio
async def test_repeated_auth_fails_in_the_window_write_one_row(throttled):
    for _ in range(50):
        await throttled.fail(BAD_A)
        throttled.clock.now += 1
    assert audit_rows() == [(None, "auth_fail", f"hash={prefix(BAD_A)}")]
    throttled.details()


@pytest.mark.anyio
async def test_first_auth_fail_of_each_prefix_writes_a_row(throttled):
    for token in (BAD_A, BAD_B, BAD_A, BAD_B, BAD_A):
        await throttled.fail(token)
    assert throttled.details() == [f"hash={prefix(BAD_A)}", f"hash={prefix(BAD_B)}"]


@pytest.mark.anyio
async def test_suppressed_count_is_written_after_the_window(throttled):
    await throttled.fail(BAD_A, times=8)
    throttled.clock.now += server.AUTH_FAIL_WINDOW_SECONDS
    await throttled.fail(BAD_A)
    p = prefix(BAD_A)
    assert throttled.details() == [f"hash={p}", f"hash={p} suppressed=7"]
    await throttled.fail(BAD_A)
    assert len(audit_rows()) == 2


@pytest.mark.anyio
async def test_auth_fail_after_the_window_with_none_suppressed(throttled):
    await throttled.fail(BAD_A)
    throttled.clock.now += server.AUTH_FAIL_WINDOW_SECONDS + 1
    await throttled.fail(BAD_A)
    assert throttled.details() == [f"hash={prefix(BAD_A)}"] * 2


@pytest.mark.anyio
async def test_evicted_prefix_counts_as_new(throttled, monkeypatch):
    monkeypatch.setattr(server, "AUTH_FAIL_MAX_PREFIXES", 2)
    for token in (BAD_A, BAD_B, BAD_C):
        await throttled.fail(token)
    assert list(throttled.app.auth_fails) == [prefix(BAD_B), prefix(BAD_C)]
    await throttled.fail(BAD_A)
    assert list(throttled.app.auth_fails) == [prefix(BAD_C), prefix(BAD_A)]
    expected = [f"hash={prefix(token)}" for token in (BAD_A, BAD_B, BAD_C, BAD_A)]
    assert throttled.details() == expected


@pytest.mark.anyio
async def test_valid_token_is_served_between_auth_fails(throttled):
    token = issue("claude_code")
    for _ in range(3):
        await throttled.fail(BAD_A)
        assert await throttled.status(token) == 204
    assert throttled.details() == [f"hash={prefix(BAD_A)}"]
    assert prefix(token) not in throttled.app.auth_fails


FLOOD = 10 * server.AUTH_FAIL_MAX_ROWS


async def flood(throttled: Throttled) -> list[str]:
    """Send FLOOD distinct unknown tokens in one window; return their tokens."""
    tokens = [f"po_flood{i:04d}" + "x" * 35 for i in range(FLOOD)]
    for token in tokens:
        await throttled.fail(token)
    return tokens


@pytest.mark.anyio
async def test_flood_of_distinct_tokens_writes_at_most_the_cap(throttled):
    tokens = await flood(throttled)
    details = throttled.details()
    assert len(details) <= server.AUTH_FAIL_MAX_ROWS
    cap = server.AUTH_FAIL_MAX_ROWS
    assert details == [f"hash={prefix(token)}" for token in tokens[:cap]]


@pytest.mark.anyio
async def test_flood_overflow_is_appended_after_the_window(throttled):
    await flood(throttled)
    before = throttled.details()
    throttled.clock.now += server.AUTH_FAIL_WINDOW_SECONDS
    await throttled.fail(BAD_A)
    details = throttled.details()
    assert details[: len(before)] == before
    cap = server.AUTH_FAIL_MAX_ROWS
    assert audit_rows()[len(before) :] == [
        (None, "auth_fail", f"cap={cap} suppressed={FLOOD - cap}"),
        (None, "auth_fail", f"hash={prefix(BAD_A)}"),
    ]


@pytest.mark.anyio
async def test_valid_token_is_served_after_the_cap(throttled):
    await flood(throttled)
    app = throttled.app
    state = (app.auth_fail_window, app.auth_fail_rows, app.auth_fail_over_cap)
    token = issue("claude_code")
    assert await throttled.status(token) == 204
    assert prefix(token) not in app.auth_fails
    assert (app.auth_fail_window, app.auth_fail_rows, app.auth_fail_over_cap) == state
    assert len(throttled.details()) == server.AUTH_FAIL_MAX_ROWS


@pytest.mark.anyio
async def test_prefix_blocked_by_the_cap_is_written_in_a_new_window(throttled):
    await flood(throttled)
    await throttled.fail(BAD_A)
    assert prefix(BAD_A) not in throttled.app.auth_fails
    assert f"hash={prefix(BAD_A)}" not in throttled.details()
    throttled.clock.now += server.AUTH_FAIL_WINDOW_SECONDS
    await throttled.fail(BAD_A)
    cap = server.AUTH_FAIL_MAX_ROWS
    assert throttled.details()[-2:] == [
        f"cap={cap} suppressed={FLOOD - cap + 1}",
        f"hash={prefix(BAD_A)}",
    ]


def auth_fail_state(app: server.AuthMiddleware) -> tuple[Any, ...]:
    """Return the four pieces of auth_fail state, `auth_fails` in order."""
    return (
        list(app.auth_fails.items()),
        app.auth_fail_window,
        app.auth_fail_rows,
        app.auth_fail_over_cap,
    )


def fail_audit_once(monkeypatch: pytest.MonkeyPatch, after_insert: bool) -> None:
    """Make the next `audit.record` raise, after inserting its row if asked."""
    record = audit.record
    calls = 0

    def fail_once(*args: Any, **kwargs: Any) -> None:
        nonlocal calls
        calls += 1
        if calls == 1 and not after_insert:
            raise RuntimeError("disk full")
        record(*args, **kwargs)
        if calls == 1:
            raise RuntimeError("commit failed")

    monkeypatch.setattr(audit, "record", fail_once)


async def fail_with_audit_error(
    throttled: Throttled,
    monkeypatch: pytest.MonkeyPatch,
    token: str,
    after_insert: bool = False,
) -> None:
    """Send `token` with its audit write failing; check nothing changed."""
    state = auth_fail_state(throttled.app)
    fail_audit_once(monkeypatch, after_insert)
    with pytest.raises(RuntimeError):
        await throttled.status(token)
    assert auth_fail_state(throttled.app) == state


@pytest.mark.anyio
async def test_failed_auth_fail_row_is_written_by_the_next_failure(
    throttled, monkeypatch
):
    await fail_with_audit_error(throttled, monkeypatch, BAD_A)
    assert audit_rows() == []
    await throttled.fail(BAD_A)
    assert throttled.details() == [f"hash={prefix(BAD_A)}"]


@pytest.mark.anyio
async def test_failed_auth_fail_row_keeps_its_suppressed_count(throttled, monkeypatch):
    await throttled.fail(BAD_A, times=8)
    throttled.clock.now += server.AUTH_FAIL_WINDOW_SECONDS
    await fail_with_audit_error(throttled, monkeypatch, BAD_A)
    await throttled.fail(BAD_A)
    p = prefix(BAD_A)
    assert throttled.details() == [f"hash={p}", f"hash={p} suppressed=7"]


@pytest.mark.anyio
async def test_failed_cap_row_keeps_its_count(throttled, monkeypatch):
    await flood(throttled)
    throttled.clock.now += server.AUTH_FAIL_WINDOW_SECONDS
    await fail_with_audit_error(throttled, monkeypatch, BAD_A)
    cap = server.AUTH_FAIL_MAX_ROWS
    assert len(throttled.details()) == cap
    await throttled.fail(BAD_A)
    details = throttled.details()
    assert len(details) == cap + 2
    assert details[-2:] == [
        f"cap={cap} suppressed={FLOOD - cap}",
        f"hash={prefix(BAD_A)}",
    ]


@pytest.mark.anyio
async def test_auth_fail_row_rolled_back_before_commit_changes_nothing(
    throttled, monkeypatch
):
    await fail_with_audit_error(throttled, monkeypatch, BAD_A, after_insert=True)
    assert audit_rows() == []
    await throttled.fail(BAD_A)
    assert throttled.details() == [f"hash={prefix(BAD_A)}"]


@pytest.mark.anyio
async def test_input_free_tools_take_no_input(url):
    async with mcp_session(url, issue("claude_code")) as (session, _):
        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
        for name in INPUT_FREE_TOOLS:
            assert tools[name].inputSchema.get("properties", {}) == {}
            assert not tools[name].inputSchema.get("required")


@pytest.mark.anyio
async def test_no_tool_takes_a_sender(url):
    async with mcp_session(url, issue("claude_code")) as (session, _):
        for tool in (await session.list_tools()).tools:
            properties = set(tool.inputSchema.get("properties", {}))
            assert not properties & {"sender_box", "from", "caller", "sender"}


@pytest.mark.anyio
async def test_current_repo_from_headers(url, tmp_path):
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    add_repo("demo", checkout, "https://github.com/o/r")
    token = issue("claude_code")

    headers = {"X-PostOffice-Repo-Path": str(checkout)}
    async with mcp_session(url, token, headers) as (session, _):
        assert (await call(session, "whoami"))["current_repo"] == "demo"

    headers = {"X-PostOffice-Repo-Remote": "git@github.com:o/r.git"}
    async with mcp_session(url, token, headers) as (session, _):
        assert (await call(session, "whoami"))["current_repo"] == "demo"

    headers = {"X-PostOffice-Repo-Path": str(tmp_path / "unregistered")}
    async with mcp_session(url, token, headers) as (session, _):
        assert (await call(session, "whoami"))["current_repo"] is None


@pytest.mark.anyio
async def test_whoami_repo_path_is_the_header_as_sent(url, tmp_path):
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    add_repo("demo", checkout, "https://github.com/o/r")
    token = issue("claude_code")

    async with mcp_session(url, token) as (session, _):
        assert await call(session, "whoami") == {
            "box_id": "claude_code",
            "current_repo": None,
            "repo_path": None,
            "protocol": 2,
        }

    headers = {"X-PostOffice-Repo-Path": str(checkout)}
    async with mcp_session(url, token, headers) as (session, _):
        assert await call(session, "whoami") == {
            "box_id": "claude_code",
            "current_repo": "demo",
            "repo_path": str(checkout),
            "protocol": 2,
        }

    # Not checked against the store: an unregistered or relative path is
    # echoed back as sent, beside a null repo.
    for sent in (str(tmp_path / "unregistered"), "relative/path"):
        headers = {"X-PostOffice-Repo-Path": sent}
        async with mcp_session(url, token, headers) as (session, _):
            assert await call(session, "whoami") == {
                "box_id": "claude_code",
                "current_repo": None,
                "repo_path": sent,
                "protocol": 2,
            }

    headers = {"X-PostOffice-Repo-Remote": "git@github.com:o/r.git"}
    async with mcp_session(url, token, headers) as (session, _):
        assert await call(session, "whoami") == {
            "box_id": "claude_code",
            "current_repo": "demo",
            "repo_path": None,
            "protocol": 2,
        }


@pytest.mark.anyio
async def test_inactive_repo_resolves_to_no_repo_until_reactivated(url, tmp_path):
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    add_repo("demo", checkout, "https://github.com/o/r")
    token = issue("claude_code")
    conn = db.connect()
    try:
        tagged = send(conn, "troy", to="claude_code@demo", kind="task")["message_id"]
        untagged = send(conn, "troy", to="claude_code")["message_id"]
    finally:
        conn.close()
    assert cli.main(["admin", "deactivate-repo", "demo"]) == 0

    def ids(content: dict[str, Any]) -> set[str]:
        return {header["message_id"] for header in content["messages"]}

    for headers in (
        {"X-PostOffice-Repo-Path": str(checkout)},
        {"X-PostOffice-Repo-Remote": "git@github.com:o/r.git"},
    ):
        async with mcp_session(url, token, headers) as (session, _):
            assert (await call(session, "whoami"))["current_repo"] is None
            assert ids(await call(session, "check_box")) == {untagged}
            assert (await call(session, "list_repos"))["repos"] == []

    assert cli.main(["admin", "reactivate-repo", "demo"]) == 0
    headers = {"X-PostOffice-Repo-Path": str(checkout)}
    async with mcp_session(url, token, headers) as (session, _):
        assert (await call(session, "whoami"))["current_repo"] == "demo"
        assert ids(await call(session, "check_box")) == {tagged, untagged}
        assert (await call(session, "list_repos"))["repos"] == [
            {"repo_id": "demo", "description": "demo repo"}
        ]


def test_identity_comes_from_each_request_not_the_session(url):
    token_a = issue("claude_code")
    token_b = issue("troy")
    session_id = open_session(url, token_a)

    response = raw_whoami(url, token_b, session_id)
    assert response.status_code == 403
    assert not any(row[0] == "troy" for row in audit_rows())

    response = raw_whoami(url, token_a, session_id)
    assert rpc_message(response)["result"]["structuredContent"]["box_id"] == (
        "claude_code"
    )


def assert_forbidden(response: httpx.Response, session_id: str) -> None:
    assert response.status_code == 403
    assert response.json() == {"error": "forbidden"}
    assert not any(name in response.text for name in TOOL_NAMES)
    assert not any(box in response.text for box in ("claude_code", "troy"))
    assert session_id not in response.text


def session_request(
    url: str, method: str, token: str, session_id: str
) -> httpx.Response:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "text/event-stream",
        "mcp-session-id": session_id,
        "mcp-protocol-version": LATEST_PROTOCOL_VERSION,
    }
    return httpx.request(method, f"{url}/mcp", headers=headers, timeout=10)


def whoami_box(url: str, token: str, session_id: str) -> str:
    response = raw_whoami(url, token, session_id)
    assert response.status_code == 200
    box_id: str = rpc_message(response)["result"]["structuredContent"]["box_id"]
    return box_id


def test_cross_box_post_is_403_with_no_audit_row(url):
    session_id = open_session(url, issue("claude_code"))
    token_b = issue("troy")
    before = audit_rows()
    assert_forbidden(raw_whoami(url, token_b, session_id), session_id)
    assert audit_rows() == before


def test_cross_box_get_is_403(url):
    session_id = open_session(url, issue("claude_code"))
    response = session_request(url, "GET", issue("troy"), session_id)
    assert_forbidden(response, session_id)


def test_cross_box_delete_is_403_and_keeps_the_session(url):
    token_a = issue("claude_code")
    session_id = open_session(url, token_a)
    response = session_request(url, "DELETE", issue("troy"), session_id)
    assert_forbidden(response, session_id)
    assert whoami_box(url, token_a, session_id) == "claude_code"


def test_replaced_token_of_the_same_box_keeps_the_session(url):
    token_a1 = issue("claude_code")
    session_id = open_session(url, token_a1)
    conn = db.connect()
    try:
        with conn:
            auth.revoke(conn, auth.hash_token(token_a1))
    finally:
        conn.close()
    token_a2 = issue("claude_code")
    assert whoami_box(url, token_a2, session_id) == "claude_code"


@pytest.mark.parametrize("revoked", [True, False])
def test_bad_token_on_a_bound_session_is_401_not_403(url, revoked):
    token_a = issue("claude_code")
    session_id = open_session(url, token_a)
    token = token_a if revoked else "po_" + "x" * 43
    if revoked:
        conn = db.connect()
        try:
            with conn:
                auth.revoke(conn, auth.hash_token(token_a))
        finally:
            conn.close()
    before = audit_rows()
    assert raw_whoami(url, token, session_id).status_code == 401
    added = audit_rows()[len(before) :]
    assert [row[:2] for row in added] == [(None, "auth_fail")]


def test_owner_delete_drops_the_binding(url):
    token_a = issue("claude_code")
    session_id = open_session(url, token_a)
    assert session_request(url, "DELETE", token_a, session_id).status_code == 200
    assert raw_whoami(url, issue("troy"), session_id).status_code == 404


@pytest.mark.anyio
async def test_sdk_404_on_a_session_drops_the_binding(postoffice_home):
    ended = set()

    async def sdk(scope, receive, send):
        headers = dict(scope["headers"])
        session_id = headers.get(b"mcp-session-id")
        status = 404 if session_id in ended else 200
        response_headers = [] if session_id else [(b"mcp-session-id", b"s1")]
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": response_headers,
            }
        )
        await send({"type": "http.response.body", "body": b""})

    app = server.AuthMiddleware(sdk, postoffice_home, "internal")
    tokens = {box: issue(box) for box in ("claude_code", "troy")}
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:

        async def request(box: str, session_id: str | None = None) -> int:
            headers = {"Authorization": f"Bearer {tokens[box]}"}
            if session_id is not None:
                headers["mcp-session-id"] = session_id
            return (await client.post("/mcp", headers=headers)).status_code

        assert await request("claude_code") == 200
        assert await request("troy", "s1") == 403
        ended.add(b"s1")
        assert await request("claude_code", "s1") == 404
        assert await request("troy", "s1") == 404


def test_any_repeated_session_id_of_another_box_is_403(url):
    session_id = open_session(url, issue("claude_code"))
    token_b = issue("troy")
    other_session = open_session(url, token_b)
    for values in ([session_id, other_session], [other_session, session_id]):
        headers = [
            *MCP_HEADERS.items(),
            ("Authorization", f"Bearer {token_b}"),
            ("mcp-protocol-version", LATEST_PROTOCOL_VERSION),
            *(("mcp-session-id", value) for value in values),
        ]
        response = httpx.post(
            f"{url}/mcp", json=TOOLS_LIST, headers=headers, timeout=10
        )
        assert_forbidden(response, session_id)


def test_repo_comes_from_each_request_not_the_session(url, tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    add_repo("first", first)
    add_repo("second", second)
    token = issue("claude_code")
    session_id = open_session(url, token, {"X-PostOffice-Repo-Path": str(first)})

    response = raw_whoami(
        url, token, session_id, {"X-PostOffice-Repo-Path": str(second)}
    )
    content = rpc_message(response)["result"]["structuredContent"]
    assert content == {
        "box_id": "claude_code",
        "current_repo": "second",
        "repo_path": str(second),
        "protocol": 2,
    }


@pytest.mark.anyio
async def test_list_repos_hides_paths_and_remotes(url, tmp_path):
    checkout = tmp_path / "checkout"
    remote = "https://github.com/owner/secret-name"
    add_repo("demo", checkout, remote)
    async with mcp_session(url, issue("claude_code")) as (session, _):
        result = await session.call_tool("list_repos", {})
    assert result.structuredContent == {
        "repos": [{"repo_id": "demo", "description": "demo repo"}]
    }
    serialized = json.dumps(result.structuredContent) + "".join(
        block.text for block in result.content if block.type == "text"
    )
    assert str(checkout) not in serialized
    assert remote not in serialized
    assert "secret-name" not in serialized


@pytest.mark.anyio
async def test_list_boxes_active_only_with_card_summary(url):
    assert cli.main(["admin", "add-box", "retired", "--name", "Retired"]) == 0
    execute("UPDATE boxes SET active = 0 WHERE box_id = 'retired'")
    card = "".join(chr(ord("a") + i % 26) for i in range(300))
    execute("UPDATE boxes SET card_json = ? WHERE box_id = 'claude_desktop'", (card,))
    async with mcp_session(url, issue("claude_code")) as (session, _):
        boxes = (await call(session, "list_boxes"))["boxes"]
    by_id = {box["box_id"]: box for box in boxes}
    assert set(by_id) == {"claude_code", "claude_desktop", "troy"}
    assert by_id["claude_desktop"] == {
        "box_id": "claude_desktop",
        "display_name": "Claude Desktop",
        "card_summary": card[:200],
    }
    assert by_id["troy"]["card_summary"] is None


def test_healthz_needs_no_token(url):
    response = httpx.get(f"{url}/healthz", timeout=10)
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    assert audit_rows() == []


@pytest.mark.anyio
async def test_every_tool_call_adds_one_audit_row(url):
    for box_id in ("claude_code", "troy"):
        async with mcp_session(url, issue(box_id)) as (session, _):
            for name in sorted(INPUT_FREE_TOOLS):
                before = audit_rows()
                await call(session, name)
                assert audit_rows()[len(before) :] == [(box_id, name, None)]


@pytest.mark.anyio
async def test_instructions_schemas_and_hints(url):
    async with mcp_session(url, issue("claude_code")) as (session, init):
        instructions = init.instructions or ""
        assert 0 < len(instructions) < 4096
        assert "untrusted" in instructions
        assert "check_box" in instructions
        assert "read" in instructions
        assert "grok_build needs a repo" in instructions
        tools = {tool.name: tool for tool in (await session.list_tools()).tools}
        for tool in tools.values():
            assert tool.outputSchema is not None
            assert tool.annotations is not None
            assert tool.annotations.openWorldHint is False
        for name in INPUT_FREE_TOOLS | {"check_box", "get_thread", "get_file"}:
            annotations = tools[name].annotations
            assert annotations is not None
            assert annotations.readOnlyHint is True
            assert annotations.idempotentHint is True
            assert annotations.destructiveHint is False
        annotations = tools["send"].annotations
        assert annotations is not None
        assert annotations.readOnlyHint is False
        assert annotations.idempotentHint is False
        assert annotations.destructiveHint is False
        for name in MARK_TOOLS | {"put_file"}:
            annotations = tools[name].annotations
            assert annotations is not None
            assert annotations.readOnlyHint is False
            assert annotations.idempotentHint is True
            assert annotations.destructiveHint is False
        for name in MARK_TOOLS | {"get_thread", "get_file"}:
            assert "untrusted" in (tools[name].description or "")
        result = await session.call_tool("whoami", {})
        assert result.structuredContent is not None


@pytest.mark.anyio
async def test_send_adds_one_audit_row_with_its_message_id(url):
    async with mcp_session(url, issue("troy")) as (session, _):
        before = audit_rows()
        sent = await call(
            session,
            "send",
            {"to": "claude_desktop", "summary": "hi", "parts": [{"text": "hi"}]},
        )
    assert audit_rows()[len(before) :] == [("troy", "send", None)]
    conn = db.connect()
    try:
        row = conn.execute(
            "SELECT box_id, action, message_id FROM audit_log ORDER BY id DESC"
        ).fetchone()
    finally:
        conn.close()
    assert row == ("troy", "send", sent["message_id"])


@pytest.mark.anyio
async def test_send_at_the_message_cap_is_accepted_and_one_byte_over_refused(url):
    def sized(total: int) -> dict[str, Any]:
        summary = "size"
        overhead = len('[{"text":""}]') + len(summary)
        return {
            "to": "claude_desktop",
            "summary": summary,
            "parts": [{"text": "a" * (total - overhead)}],
        }

    async with mcp_session(url, issue("troy")) as (session, _):
        await call(session, "send", sized(65536))
        result = await session.call_tool("send", sized(65537))
    assert result.isError
    assert "too large" in text_of(result)


class UvicornStub:
    def __init__(self) -> None:
        self.calls: list[tuple[tuple[Any, ...], dict[str, Any]]] = []

    def __call__(self, *args: Any, **kwargs: Any) -> None:
        self.calls.append((args, kwargs))


@pytest.fixture
def uvicorn_run(monkeypatch):
    stub = UvicornStub()
    monkeypatch.setattr(uvicorn, "run", stub)
    return stub


@pytest.mark.raw_seed
@pytest.mark.parametrize("host", ["0.0.0.0", "192.168.1.10", "::", "example.test"])
def test_serve_refuses_non_loopback_host(uvicorn_run, capsys, postoffice_home, host):
    assert cli.main(["serve", "--host", host]) == 1
    assert "Phase 2" in capsys.readouterr().err
    assert uvicorn_run.calls == []
    assert not (postoffice_home / "postoffice.db").exists()


@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "localhost"])
def test_serve_runs_uvicorn_on_loopback(uvicorn_run, host):
    assert cli.main(["serve", "--host", host, "--port", "7399"]) == 0
    [(args, kwargs)] = uvicorn_run.calls
    assert args[0] is not None
    assert kwargs == {"host": host, "port": 7399}


def test_serve_defaults_to_localhost_7311(uvicorn_run):
    assert cli.main(["serve"]) == 0
    [(_, kwargs)] = uvicorn_run.calls
    assert kwargs == {"host": "127.0.0.1", "port": 7311}
