"""The window's admin API: listing, adding, deactivating and reactivating repos and boxes.

The guard tests also cover the token routes, whose own tests are in
`test_window_tokens.py`.
"""

import json
import os
import sqlite3
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from starlette.testclient import TestClient

from postoffice import cli, db, ids, shim, token, window
from tests.helpers import audit_rows, issue, mcp_session
from tests.test_admin_cli import KeychainStub
from tests.test_screening_log import letter, screened
from tests.test_window import snapshot
from tests.test_window_send import admitted, chunks_of, csrf_of, guarded

ADMIT = "Open the link postoffice window printed."
TROY_STAYS = (
    "The window can't deactivate troy. Use postoffice admin deactivate-box troy."
)
TOO_LARGE = {"error": "The request body is over 16384 bytes."}
NO_ID = "the folder name does not give a valid repo id"
ORIGIN = "https://user:secret@example.invalid/o/e.git"
STRIPPED = "https://example.invalid/o/e.git"
WRITE_ROUTES = [
    "/api/admin/repos",
    "/api/admin/repos/example/deactivate",
    "/api/admin/repos/example/reactivate",
    "/api/admin/boxes",
    "/api/admin/boxes/claude_desktop/deactivate",
    "/api/admin/boxes/claude_desktop/reactivate",
    "/api/admin/tokens",
    "/api/admin/tokens/abcdef12/revoke",
    "/api/admin/certified/01JZ0000000000000000000000/release",
    "/api/admin/certified/01JZ0000000000000000000000/reject",
    "/api/admin/screenings/01JZ0000000000000000000000/review",
    "/api/admin/counter/open",
    "/api/admin/counter/close",
    "/api/ack",
]


@pytest.fixture(autouse=True)
def isolated_git(user_home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep git away from the user's config and from any repo above the test HOME."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(user_home / "xdg"))
    monkeypatch.setenv(
        "GIT_CEILING_DIRECTORIES",
        f"{user_home.parent}{os.pathsep}{os.path.realpath(user_home.parent)}",
    )


@pytest.fixture(autouse=True)
def no_keychain(monkeypatch: pytest.MonkeyPatch) -> None:
    """`/api/session` asks the Keychain for troy's token; never ask the real one."""
    monkeypatch.setattr(token, "load_keychain_token", lambda box_id: None)


@pytest.fixture(autouse=True)
def security(monkeypatch: pytest.MonkeyPatch) -> KeychainStub:
    """A token write's `security` call goes to a stub that records it."""
    stub = KeychainStub()
    monkeypatch.setattr(subprocess, "run", stub)
    return stub


@pytest.fixture
def projects(user_home: Path) -> Path:
    """`~/Projects` under the test HOME, with a plain `example` folder in it."""
    folder = user_home / "Projects"
    (folder / "example").mkdir(parents=True)
    return folder


@pytest.fixture
def client(postoffice_home: Path) -> Iterator[TestClient]:
    db.connect(postoffice_home).close()
    with admitted(postoffice_home, shim.DEFAULT_URL) as admitted_client:
        yield admitted_client


class Spy:
    """Records each call of the function it wraps."""

    def __init__(self, real: Any) -> None:
        self.real = real
        self.calls: list[tuple[Any, ...]] = []

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        self.calls.append(args)
        return self.real(*args, **kwargs)


@pytest.fixture
def connects(monkeypatch: pytest.MonkeyPatch) -> Spy:
    spy = Spy(db.connect)
    monkeypatch.setattr("postoffice.db.connect", spy)
    return spy


@pytest.fixture
def gits(monkeypatch: pytest.MonkeyPatch) -> Spy:
    spy = Spy(shim.git)
    monkeypatch.setattr("postoffice.shim.git", spy)
    return spy


def git(path: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True)


def git_repo(path: Path, origin: str | None = None) -> Path:
    path.mkdir(parents=True)
    git(path, "init", "-q")
    if origin is not None:
        git(path, "remote", "add", "origin", origin)
    return path


def post(
    client: TestClient, path: str, body: Any = None, content: bytes | None = None
) -> httpx.Response:
    """POST `body` as JSON (`{}` by default), or raw `content`, with the guard."""
    if content is None:
        content = json.dumps({} if body is None else body).encode()
    response: httpx.Response = client.post(
        path, content=content, headers=guarded(csrf_of(client))
    )
    return response


def query(sql: str, params: tuple[object, ...] = ()) -> list[Any]:
    conn = db.connect()
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def cli_run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = cli.main(["admin", *argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def store_rows() -> list[Any]:
    return [
        query("SELECT * FROM repos ORDER BY repo_id"),
        query("SELECT * FROM boxes ORDER BY box_id"),
        audit_rows(),
    ]


# --- adding a repo from its path ---------------------------------------------


def test_add_repo_from_its_path_alone(client, projects):
    path = git_repo(projects / "Eleven-To-Three", ORIGIN)
    response = post(client, "/api/admin/repos", {"path": str(path)})
    assert response.status_code == 200
    assert response.json() == {
        "repo_id": "eleven-to-three",
        "path": str(path),
        "remote": STRIPPED,
    }
    rows = query("SELECT repo_id, path, remote, description, active FROM repos")
    assert rows == [("eleven-to-three", str(path), STRIPPED, None, 1)]
    assert audit_rows()[-1] == (
        None,
        "admin_add_repo",
        "repo=eleven-to-three via=window",
    )
    for text in (
        response.json()["remote"],
        *(remote for _, _, remote, _, _ in rows),
        *(str(row) for row in audit_rows()),
    ):
        assert "user" not in text
        assert "secret" not in text
    assert "secret" not in response.text
    assert "user:" not in response.text


@pytest.mark.parametrize("make", ["git-without-origin", "plain-folder"])
def test_add_repo_without_an_origin_has_no_remote(client, projects, make):
    path = projects / "Selah"
    if make == "plain-folder":
        path.mkdir()
    else:
        git_repo(path)
    response = post(
        client, "/api/admin/repos", {"path": f"{path}/", "description": "Selah"}
    )
    assert response.status_code == 200
    assert response.json() == {"repo_id": "selah", "path": str(path), "remote": None}
    assert query("SELECT repo_id, path, remote, description, active FROM repos") == [
        ("selah", str(path), None, "Selah", 1)
    ]
    assert audit_rows() == [(None, "admin_add_repo", "repo=selah via=window")]


def test_add_repo_derives_the_id_from_the_folder_name(client, projects):
    path = projects / "My Repo.v2"
    path.mkdir()
    response = post(client, "/api/admin/repos", {"path": str(path)})
    assert response.status_code == 200
    assert response.json()["repo_id"] == "my-repo-v2"


@pytest.mark.parametrize(
    ("make", "message"),
    [
        (lambda p: "Projects/example", "repo path must be absolute"),
        (lambda p: str(p / "missing"), "repo path does not exist"),
        (lambda p: str(p / "broken-link"), "repo path does not exist"),
        (lambda p: str(p / "notes.txt"), "repo path is not a directory"),
        (
            lambda p: str(p / "example" / "inner"),
            "repo path must be a folder directly inside ~/Projects",
        ),
        (
            lambda p: str(p.parent / "Elsewhere"),
            "repo path must be a folder directly inside ~/Projects",
        ),
        (
            lambda p: str(p / "escape"),
            "repo path must be a folder directly inside ~/Projects",
        ),
        (
            lambda p: str(p),
            "repo path must be a folder directly inside ~/Projects",
        ),
        (lambda p: str(p / "---"), NO_ID),
        (lambda p: str(p / "___"), NO_ID),
        (lambda p: str(p / "Ελλάδα"), NO_ID),
        (lambda p: str(p / ("a" * 65)), NO_ID),
    ],
    ids=[
        "relative",
        "missing",
        "broken-symlink",
        "regular-file",
        "nested",
        "outside",
        "symlink-outside",
        "projects-itself",
        "dashes",
        "underscores",
        "non-ascii",
        "too-long",
    ],
)
def test_window_path_rules_refuse_without_git_or_the_store(
    client, projects, user_home, connects, gits, make, message
):
    git_repo(projects / "example" / "inner", ORIGIN)
    git_repo(user_home / "Elsewhere", ORIGIN)
    (projects / "escape").symlink_to(user_home / "Elsewhere")
    (projects / "broken-link").symlink_to(user_home / "nowhere")
    (projects / "notes.txt").write_text("notes")
    for name in ("---", "___", "Ελλάδα", "a" * 65):
        git_repo(projects / name, ORIGIN)
    before = store_rows()
    connects.calls.clear()
    response = post(client, "/api/admin/repos", {"path": make(projects)})
    assert response.status_code == 400
    assert response.json() == {"error": message}
    assert connects.calls == []
    assert gits.calls == []
    assert store_rows() == before


def test_a_symlink_to_a_folder_in_projects_is_registered_by_its_own_name(
    client, projects
):
    (projects / "alias").symlink_to(projects / "example")
    response = post(client, "/api/admin/repos", {"path": str(projects / "alias")})
    assert response.status_code == 200
    assert response.json() == {
        "repo_id": "alias",
        "path": str(projects / "alias"),
        "remote": None,
    }


def test_the_repo_path_reaches_git_as_an_argument(client, projects, gits):
    path = git_repo(projects / "x; touch pwned", ORIGIN)
    response = post(client, "/api/admin/repos", {"path": str(path)})
    assert response.status_code == 200
    assert response.json()["remote"] == STRIPPED
    assert gits.calls == [("-C", str(path), "remote", "get-url", "origin")]
    assert not (projects / "pwned").exists()


# --- each write route ---------------------------------------------------------


WRITES = {
    "add-repo": (
        [],
        "/api/admin/repos",
        "PATH",
        {"repo_id": "example", "path": "PATH", "remote": None},
        ("admin_add_repo", "repo=example via=window"),
    ),
    "deactivate-repo": (
        [["add-repo", "example", "--path", "/tmp/example-repo"]],
        "/api/admin/repos/example/deactivate",
        {},
        {"repo_id": "example", "active": False},
        ("admin_deactivate_repo", "repo=example via=window"),
    ),
    "reactivate-repo": (
        [
            ["add-repo", "example", "--path", "/tmp/example-repo"],
            ["deactivate-repo", "example"],
        ],
        "/api/admin/repos/example/reactivate",
        {},
        {"repo_id": "example", "active": True},
        ("admin_reactivate_repo", "repo=example via=window"),
    ),
    "add-box": (
        [],
        "/api/admin/boxes",
        {"box_id": "hermes", "name": "Hermes"},
        {"box_id": "hermes", "display_name": "Hermes", "active": True},
        ("admin_add_box", "box=hermes via=window"),
    ),
    "deactivate-box": (
        [],
        "/api/admin/boxes/x/deactivate",
        {},
        {"box_id": "x", "active": False},
        ("admin_deactivate_box", "box=x via=window"),
    ),
    "reactivate-box": (
        [["deactivate-box", "x"]],
        "/api/admin/boxes/x/reactivate",
        {},
        {"box_id": "x", "active": True},
        ("admin_reactivate_box", "box=x via=window"),
    ),
}


@pytest.mark.parametrize("case", WRITES.values(), ids=WRITES.keys())
def test_each_write_matches_the_cli_with_via_window(
    client, projects, postoffice_home, capsys, connects, case
):
    setup, route, body, expected, audit = case
    path = str(projects / "example")
    assert cli_run(capsys, "add-box", "x", "--name", "X")[0] == 0
    for step in setup:
        assert cli_run(capsys, *step)[0] == 0
    before = audit_rows()
    connects.calls.clear()
    if body == "PATH":
        body = {"path": path}
    response = post(client, route, body)
    assert response.status_code == 200
    assert response.json() == {
        key: path if value == "PATH" else value for key, value in expected.items()
    }
    assert connects.calls == [(postoffice_home,)]
    after = audit_rows()
    assert after[:-1] == before
    assert after[-1] == (None, *audit)


def test_writes_change_the_rows_as_the_cli_does(client, projects):
    response = post(client, "/api/admin/boxes", {"box_id": "hermes", "name": "Hermes"})
    assert response.status_code == 200
    assert query("SELECT * FROM boxes WHERE box_id = 'hermes'") == [
        ("hermes", "Hermes", None, "none", None, 1, "internal")
    ]
    assert post(client, "/api/admin/boxes/hermes/deactivate").status_code == 200
    assert query("SELECT active FROM boxes WHERE box_id = 'hermes'") == [(0,)]
    assert post(client, "/api/admin/boxes/hermes/reactivate").status_code == 200
    assert query("SELECT active FROM boxes WHERE box_id = 'hermes'") == [(1,)]
    path = str(projects / "example")
    assert post(client, "/api/admin/repos", {"path": path}).status_code == 200
    assert post(client, "/api/admin/repos/example/deactivate").status_code == 200
    assert query("SELECT active FROM repos") == [(0,)]
    assert post(client, "/api/admin/repos/example/reactivate").status_code == 200
    assert query("SELECT active FROM repos") == [(1,)]


# --- refusals match the CLI -----------------------------------------------------


REFUSALS = {
    "duplicate-repo-id": (
        [["add-repo", "example", "--path", "/tmp/elsewhere"]],
        ["add-repo", "example", "--path", "{example}"],
        ("/api/admin/repos", {"path": "{example}"}),
    ),
    "duplicate-repo-path": (
        [["add-repo", "other", "--path", "{example}"]],
        ["add-repo", "example", "--path", "{example}"],
        ("/api/admin/repos", {"path": "{example}"}),
    ),
    "inactive-repo-id": (
        [
            ["add-repo", "example", "--path", "/tmp/elsewhere"],
            ["deactivate-repo", "example"],
        ],
        ["add-repo", "example", "--path", "{example}"],
        ("/api/admin/repos", {"path": "{example}"}),
    ),
    "inactive-repo-path": (
        [["add-repo", "other", "--path", "{example}"], ["deactivate-repo", "other"]],
        ["add-repo", "example", "--path", "{example}"],
        ("/api/admin/repos", {"path": "{example}"}),
    ),
    "no-id-from-folder": (
        [],
        ["add-repo", "--path", "{dashes}"],
        ("/api/admin/repos", {"path": "{dashes}"}),
    ),
    "deactivate-no-such-repo": (
        [],
        ["deactivate-repo", "x"],
        ("/api/admin/repos/x/deactivate", {}),
    ),
    "reactivate-no-such-repo": (
        [],
        ["reactivate-repo", "x"],
        ("/api/admin/repos/x/reactivate", {}),
    ),
    "repo-already-inactive": (
        [["add-repo", "x", "--path", "/tmp/x"], ["deactivate-repo", "x"]],
        ["deactivate-repo", "x"],
        ("/api/admin/repos/x/deactivate", {}),
    ),
    "repo-already-active": (
        [["add-repo", "x", "--path", "/tmp/x"]],
        ["reactivate-repo", "x"],
        ("/api/admin/repos/x/reactivate", {}),
    ),
    "invalid-box-id": (
        [],
        ["add-box", "Bad!", "--name", "X"],
        ("/api/admin/boxes", {"box_id": "Bad!", "name": "X"}),
    ),
    "duplicate-box-id": (
        [],
        ["add-box", "claude_code", "--name", "X"],
        ("/api/admin/boxes", {"box_id": "claude_code", "name": "X"}),
    ),
    "deactivate-no-such-box": (
        [],
        ["deactivate-box", "x"],
        ("/api/admin/boxes/x/deactivate", {}),
    ),
    "reactivate-no-such-box": (
        [],
        ["reactivate-box", "x"],
        ("/api/admin/boxes/x/reactivate", {}),
    ),
    "box-already-inactive": (
        [["add-box", "x", "--name", "X"], ["deactivate-box", "x"]],
        ["deactivate-box", "x"],
        ("/api/admin/boxes/x/deactivate", {}),
    ),
    "box-already-active": (
        [["add-box", "x", "--name", "X"]],
        ["reactivate-box", "x"],
        ("/api/admin/boxes/x/reactivate", {}),
    ),
}


@pytest.mark.parametrize("case", REFUSALS.values(), ids=REFUSALS.keys())
def test_window_refusals_give_the_cli_text_and_write_nothing(
    client, projects, capsys, case
):
    setup, argv, (route, body) = case
    (projects / "---").mkdir()
    names = {"example": str(projects / "example"), "dashes": str(projects / "---")}
    for step in setup:
        assert cli_run(capsys, *(arg.format(**names) for arg in step))[0] == 0
    before = store_rows()
    code, out, err = cli_run(capsys, *(arg.format(**names) for arg in argv))
    assert (code, out) == (1, "")
    assert store_rows() == before
    body = {key: value.format(**names) for key, value in body.items()}
    response = post(client, route, body)
    assert response.status_code == 400
    assert response.json() == {"error": err.removeprefix("postoffice: ").rstrip("\n")}
    assert store_rows() == before


# --- troy ---------------------------------------------------------------------


def test_deactivating_troy_is_refused_without_opening_the_store(client, connects):
    before = store_rows()
    connects.calls.clear()
    response = post(client, "/api/admin/boxes/troy/deactivate")
    assert response.status_code == 400
    assert response.json() == {"error": TROY_STAYS}
    assert connects.calls == []
    assert store_rows() == before
    assert query("SELECT active FROM boxes WHERE box_id = 'troy'") == [(1,)]


def test_reactivating_troy_is_allowed(client, capsys):
    assert cli_run(capsys, "deactivate-box", "troy")[0] == 0
    response = post(client, "/api/admin/boxes/troy/reactivate")
    assert response.status_code == 200
    assert response.json() == {"box_id": "troy", "active": True}
    assert audit_rows()[-1] == (None, "admin_reactivate_box", "box=troy via=window")


# --- guards -------------------------------------------------------------------


GUARD_BREAKS = {
    "no-csrf": lambda headers: headers.pop("X-Window-CSRF"),
    "wrong-csrf": lambda headers: headers.update({"X-Window-CSRF": "nope"}),
    "no-origin": lambda headers: headers.pop("Origin"),
    "wrong-origin": lambda headers: headers.update({"Origin": "http://evil.example"}),
    "text-content-type": lambda headers: headers.update({"Content-Type": "text/plain"}),
    "form-content-type": lambda headers: headers.update(
        {"Content-Type": "application/x-www-form-urlencoded"}
    ),
}


def bodies(route: str) -> dict[str, Any]:
    if route == "/api/admin/repos":
        return {"path": "/nowhere"}
    if route == "/api/admin/boxes":
        return {"box_id": "hermes", "name": "Hermes"}
    if route == "/api/admin/tokens":
        return {"box_id": "claude_code", "keychain": True, "token_file": True}
    if route.endswith("/release") or route == "/api/admin/counter/open":
        return {"pin": "4826"}
    if route.endswith("/review"):
        return {"mark": "agree"}
    if route == "/api/ack":
        return {"message_id": "01JZ0000000000000000000000"}
    return {}


def untouched(security: KeychainStub, user_home: Path) -> bool:
    """Whether no token was written: no `security` call and no token folder."""
    return security.calls == [] and not (user_home / ".config").exists()


@pytest.mark.parametrize("route", WRITE_ROUTES)
@pytest.mark.parametrize("brake", GUARD_BREAKS.values(), ids=GUARD_BREAKS.keys())
def test_guard_refuses_before_the_store_is_opened(
    client, postoffice_home, user_home, connects, security, route, brake
):
    headers = guarded(csrf_of(client))
    brake(headers)
    before = snapshot(postoffice_home)
    connects.calls.clear()
    response = client.post(route, content=json.dumps(bodies(route)), headers=headers)
    assert response.status_code == 403
    assert response.text == "Refused."
    assert connects.calls == []
    assert snapshot(postoffice_home) == before
    assert untouched(security, user_home)


OVER_CAP = b" " * (window.ADMIN_BODY_MAX_BYTES + 1)
OVERSIZED = {
    "content-length": ({}, OVER_CAP),
    "chunked": ({}, None),
    "understated-content-length": ({"Content-Length": "10"}, OVER_CAP),
}


@pytest.mark.parametrize("route", WRITE_ROUTES)
@pytest.mark.parametrize("case", OVERSIZED.values(), ids=OVERSIZED.keys())
def test_body_over_the_cap_is_refused_before_the_store_is_opened(
    client, postoffice_home, user_home, connects, security, route, case
):
    extra, body = case
    headers = {**guarded(csrf_of(client)), **extra}
    content = chunks_of(OVER_CAP, 4096) if body is None else body
    request = client.build_request("POST", route, content=content, headers=headers)
    if body is None:
        assert "content-length" not in request.headers
    before = snapshot(postoffice_home)
    connects.calls.clear()
    response = client.send(request)
    assert response.status_code == 413
    assert response.json() == TOO_LARGE
    assert connects.calls == []
    assert snapshot(postoffice_home) == before
    assert untouched(security, user_home)


def test_body_at_the_cap_is_accepted(client, capsys):
    assert cli_run(capsys, "add-box", "x", "--name", "X")[0] == 0
    body = b"{}".ljust(window.ADMIN_BODY_MAX_BYTES)
    response = post(client, "/api/admin/boxes/x/deactivate", content=body)
    assert response.status_code == 200
    assert response.json() == {"box_id": "x", "active": False}


@pytest.mark.parametrize("route", WRITE_ROUTES)
def test_no_cookie_gets_401_before_the_store_is_opened(
    client, postoffice_home, user_home, connects, security, route
):
    headers = guarded(csrf_of(client))
    client.cookies.clear()
    before = snapshot(postoffice_home)
    connects.calls.clear()
    response = client.post(route, content=json.dumps(bodies(route)), headers=headers)
    assert response.status_code == 401
    assert response.text == ADMIT
    assert connects.calls == []
    assert snapshot(postoffice_home) == before
    assert untouched(security, user_home)


@pytest.mark.parametrize(
    "route",
    [
        "/api/admin/repos",
        "/api/admin/boxes",
        "/api/admin/tokens",
        "/api/admin/certified",
    ],
)
def test_admin_lists_need_the_cookie(client, route):
    client.cookies.clear()
    response = client.get(route)
    assert response.status_code == 401
    assert response.text == ADMIT


# --- malformed bodies -----------------------------------------------------------


NOT_OBJECT = "The request body must be a JSON object."
MALFORMED = [
    ("/api/admin/repos", b"{", NOT_OBJECT),
    ("/api/admin/repos", b"", NOT_OBJECT),
    ("/api/admin/repos", b"[]", NOT_OBJECT),
    ("/api/admin/repos", b'"path"', NOT_OBJECT),
    ("/api/admin/repos", b"{}", "path must be a string."),
    ("/api/admin/repos", b'{"path": 1}', "path must be a string."),
    ("/api/admin/repos", b'{"path": null}', "path must be a string."),
    (
        "/api/admin/repos",
        b'{"path": "/x", "description": 1}',
        "description must be a string or null.",
    ),
    ("/api/admin/boxes", b"[1]", NOT_OBJECT),
    ("/api/admin/boxes", b'{"name": "X"}', "box_id must be a string."),
    ("/api/admin/boxes", b'{"box_id": 1, "name": "X"}', "box_id must be a string."),
    ("/api/admin/boxes", b'{"box_id": "hermes"}', "name must be a string."),
    (
        "/api/admin/boxes",
        b'{"box_id": "hermes", "name": null}',
        "name must be a string.",
    ),
    ("/api/admin/repos/example/deactivate", b"", NOT_OBJECT),
    ("/api/admin/repos/example/reactivate", b"[]", NOT_OBJECT),
    ("/api/admin/boxes/claude_desktop/deactivate", b"null", NOT_OBJECT),
    ("/api/admin/boxes/troy/deactivate", b"nope", NOT_OBJECT),
    ("/api/admin/boxes/claude_desktop/reactivate", b"1", NOT_OBJECT),
    ("/api/admin/tokens", b"[]", NOT_OBJECT),
    ("/api/admin/tokens", b"", NOT_OBJECT),
    ("/api/admin/tokens/abcdef12/revoke", b"null", NOT_OBJECT),
    ("/api/admin/certified/01JZ0000000000000000000000/release", b"[]", NOT_OBJECT),
    (
        "/api/admin/certified/01JZ0000000000000000000000/release",
        b"{}",
        "pin must be a string.",
    ),
    (
        "/api/admin/certified/01JZ0000000000000000000000/release",
        b'{"pin": 4826}',
        "pin must be a string.",
    ),
    ("/api/admin/certified/01JZ0000000000000000000000/reject", b"", NOT_OBJECT),
    ("/api/admin/counter/open", b"[]", NOT_OBJECT),
    ("/api/admin/counter/open", b"{}", "pin must be a string."),
    ("/api/admin/counter/open", b'{"pin": 4826}', "pin must be a string."),
    ("/api/admin/counter/close", b"", NOT_OBJECT),
]


@pytest.mark.parametrize(("route", "content", "message"), MALFORMED)
def test_malformed_bodies_get_fixed_texts_without_the_store(
    client, postoffice_home, connects, route, content, message
):
    before = snapshot(postoffice_home)
    connects.calls.clear()
    response = post(client, route, content=content)
    assert response.status_code == 400
    assert response.json() == {"error": message}
    assert connects.calls == []
    assert snapshot(postoffice_home) == before


def test_toggle_routes_ignore_body_fields(client, capsys):
    assert cli_run(capsys, "add-box", "x", "--name", "X")[0] == 0
    response = post(
        client, "/api/admin/boxes/x/deactivate", {"box_id": "troy", "active": True}
    )
    assert response.json() == {"box_id": "x", "active": False}
    assert query("SELECT active FROM boxes WHERE box_id = 'troy'") == [(1,)]


NOT_UNICODE = {"error": "The request body must be valid Unicode text."}
LONE = "\ud800"
SURROGATES = {
    "box-id": ("/api/admin/boxes", {"box_id": LONE, "name": "Hermes"}),
    "box-name": ("/api/admin/boxes", {"box_id": "hermes", "name": LONE}),
    "box-key": ("/api/admin/boxes", {"box_id": "hermes", "name": "Hermes", LONE: 1}),
    "box-list": ("/api/admin/boxes", {"box_id": "hermes", "name": "H", "x": [LONE]}),
    "repo-path": ("/api/admin/repos", {"path": LONE}),
    "repo-description": ("/api/admin/repos", {"path": "EXAMPLE", "description": LONE}),
    "token-label": (
        "/api/admin/tokens",
        {"box_id": "claude_code", "keychain": True, "label": LONE},
    ),
    "box-deactivate": ("/api/admin/boxes/claude_desktop/deactivate", {"x": LONE}),
    "token-revoke": ("/api/admin/tokens/abcdef12/revoke", {"x": LONE}),
}


@pytest.mark.parametrize("case", SURROGATES.values(), ids=SURROGATES.keys())
def test_lone_surrogates_are_refused_before_git_the_keychain_or_the_store(
    client, postoffice_home, user_home, projects, connects, gits, security, case
):
    route, body = case
    if body.get("path") == "EXAMPLE":
        body = {**body, "path": str(projects / "example")}
    before = snapshot(postoffice_home)
    connects.calls.clear()
    response = post(client, route, body)
    assert b"\\ud800" in response.request.content
    assert response.status_code == 400
    assert response.json() == NOT_UNICODE
    assert gits.calls == []
    assert untouched(security, user_home)
    assert connects.calls == []
    assert snapshot(postoffice_home) == before


def test_raw_surrogate_bytes_are_refused_without_the_store(
    client, postoffice_home, connects
):
    before = snapshot(postoffice_home)
    connects.calls.clear()
    content = b'{"box_id": "hermes", "name": "\xed\xa0\x80"}'
    response = post(client, "/api/admin/boxes", content=content)
    assert response.status_code == 400
    assert response.json() == NOT_UNICODE
    assert connects.calls == []
    assert snapshot(postoffice_home) == before


def test_a_surrogate_pair_is_stored_unchanged(client):
    response = post(client, "/api/admin/boxes", {"box_id": "hermes", "name": "Mail 📨"})
    assert b"\\ud83d\\udce8" in response.request.content
    assert response.status_code == 200
    assert query("SELECT display_name FROM boxes WHERE box_id = 'hermes'") == [
        ("Mail \U0001f4e8",)
    ]


# --- reads ----------------------------------------------------------------------


def test_admin_lists_include_inactive_rows(client, capsys):
    cli_run(capsys, "add-repo", "b-repo", "--path", "/tmp/b", "--remote", ORIGIN)
    cli_run(capsys, "add-repo", "a-repo", "--path", "/tmp/a", "--description", "A")
    cli_run(capsys, "deactivate-repo", "b-repo")
    cli_run(capsys, "deactivate-box", "claude_desktop")
    cli_run(capsys, "set-door", "claude_desktop", "tunnel")
    issue("troy")
    assert client.get("/api/admin/repos").json() == [
        {
            "repo_id": "a-repo",
            "path": "/tmp/a",
            "remote": None,
            "description": "A",
            "active": True,
        },
        {
            "repo_id": "b-repo",
            "path": "/tmp/b",
            "remote": STRIPPED,
            "description": None,
            "active": False,
        },
    ]
    assert client.get("/api/admin/boxes").json() == [
        {
            "box_id": "claude_code",
            "display_name": "Claude Code",
            "active": True,
            "live_credentials": 0,
            "door": "internal",
        },
        {
            "box_id": "claude_desktop",
            "display_name": "Claude Desktop",
            "active": False,
            "live_credentials": 0,
            "door": "tunnel",
        },
        {
            "box_id": "troy",
            "display_name": "Troy",
            "active": True,
            "live_credentials": 1,
            "door": "internal",
        },
    ]


@pytest.mark.parametrize(
    "path",
    [
        "/api/admin/boxes/claude_desktop/door",
        "/api/admin/boxes/claude_desktop/tunnel",
        "/api/admin/boxes/claude_desktop/recipients",
        "/api/admin/boxes/claude_desktop/allow-recipient",
        "/api/admin/recipients",
    ],
)
def test_no_admin_route_changes_a_door_or_recipients(client, path):
    doors = query("SELECT box_id, door FROM boxes ORDER BY box_id")
    for body in ({"door": "tunnel"}, {"recipient": "claude_code"}):
        assert post(client, path, body).status_code in (404, 405)
    body = {"box_id": "x", "name": "X", "door": "tunnel"}
    assert post(client, "/api/admin/boxes", body).status_code == 200
    assert query("SELECT door FROM boxes WHERE box_id = 'x'") == [("internal",)]
    assert (
        query("SELECT box_id, door FROM boxes WHERE box_id != 'x' ORDER BY box_id")
        == doors
    )
    assert query("SELECT * FROM allowed_recipients") == []


def test_admin_lists_open_only_the_read_only_uri(
    client, postoffice_home, connects, monkeypatch
):
    opened: list[tuple[Any, tuple[Any, ...], dict[str, Any]]] = []
    real_connect = sqlite3.connect

    def capture(database: Any, *args: Any, **kwargs: Any) -> Any:
        opened.append((database, args, kwargs))
        return real_connect(database, *args, **kwargs)

    before = snapshot(postoffice_home)
    connects.calls.clear()
    monkeypatch.setattr("postoffice.window.sqlite3.connect", capture)
    assert client.get("/api/admin/repos").status_code == 200
    assert client.get("/api/admin/boxes").status_code == 200
    assert client.get("/api/admin/certified").status_code == 200
    monkeypatch.undo()
    expected = (postoffice_home / "postoffice.db").absolute().as_uri() + "?mode=ro"
    assert opened == [(expected, (), {"uri": True})] * 3
    assert connects.calls == []
    assert snapshot(postoffice_home) == before


def test_deactivated_rows_leave_the_mail_views(client, projects):
    path = str(projects / "example")
    assert post(client, "/api/admin/repos", {"path": path}).status_code == 200

    def mail_repos() -> list[str]:
        return [repo["repo_id"] for repo in client.get("/api/repos").json()]

    def mail_boxes() -> list[str]:
        return [box["box_id"] for box in client.get("/api/boxes").json()]

    def admin_active(route: str, key: str, value: str) -> bool:
        [row] = [row for row in client.get(route).json() if row[key] == value]
        active: bool = row["active"]
        return active

    assert "example" in mail_repos()
    assert post(client, "/api/admin/repos/example/deactivate").status_code == 200
    assert "example" not in mail_repos()
    assert admin_active("/api/admin/repos", "repo_id", "example") is False
    assert post(client, "/api/admin/repos/example/reactivate").status_code == 200
    assert "example" in mail_repos()
    assert admin_active("/api/admin/repos", "repo_id", "example") is True

    assert "claude_desktop" in mail_boxes()
    assert post(client, "/api/admin/boxes/claude_desktop/deactivate").status_code == 200
    assert "claude_desktop" not in mail_boxes()
    assert admin_active("/api/admin/boxes", "box_id", "claude_desktop") is False
    assert post(client, "/api/admin/boxes/claude_desktop/reactivate").status_code == 200
    assert "claude_desktop" in mail_boxes()
    assert admin_active("/api/admin/boxes", "box_id", "claude_desktop") is True


# --- a write beside the running server --------------------------------------------


@pytest.mark.anyio
async def test_deactivating_a_box_while_the_server_runs(url, postoffice_home):
    token_value = issue("claude_desktop")
    async with mcp_session(url, token_value) as (session, _):
        result = await session.call_tool("whoami", {})
        assert not result.isError
        with admitted(postoffice_home, shim.DEFAULT_URL) as admin_client:
            response = post(admin_client, "/api/admin/boxes/claude_desktop/deactivate")
        assert response.status_code == 200
        assert response.json() == {"box_id": "claude_desktop", "active": False}
    async with httpx.AsyncClient() as http:
        refused = await http.post(
            f"{url}/mcp",
            headers={
                "Authorization": f"Bearer {token_value}",
                "Accept": "application/json, text/event-stream",
                "Content-Type": "application/json",
            },
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
        )
    assert refused.status_code == 401
    assert (None, "admin_deactivate_box", "box=claude_desktop via=window") in (
        audit_rows()
    )
    assert audit_rows()[-1][1] == "auth_fail"


# --- flag review -----------------------------------------------------------


AT = "2026-12-06T10:00:00.000Z"


def flagged(*, screen: bool = True) -> str:
    """A flagged letter to claude_code; with `screen`, its postmaster_screen row too."""
    message_id = ids.new_ulid()
    conn = db.connect()
    try:
        with conn:
            letter(
                conn,
                message_id,
                "claude_desktop",
                ["claude_code"],
                "flagged",
                rules=["R2"],
                reason="asks for an install",
                at=AT,
            )
            if screen:
                screened(conn, message_id, AT, "flagged", rules="R2", latency=900)
    finally:
        conn.close()
    return message_id


def review_path(message_id: str) -> str:
    return f"/api/admin/screenings/{message_id}/review"


def screening_of(client, message_id: str) -> dict[str, object]:
    [row] = [
        item
        for item in client.get("/api/mail").json()
        if item["message_id"] == message_id
    ]
    screening: dict[str, object] = row["screening"]
    return screening


def test_fair_flag_marks_the_letter_reviewed(client):
    message_id = flagged()
    assert screening_of(client, message_id)["review"] is None
    response = post(client, review_path(message_id), {"mark": "agree"})
    assert response.status_code == 200
    assert response.json() == {"message_id": message_id, "review": "agree"}
    [(mark, note)] = query(
        "SELECT mark, note FROM screening_reviews WHERE message_id = ?", (message_id,)
    )
    assert (mark, note) == ("agree", None)
    assert query(
        "SELECT box_id, detail FROM audit_log WHERE action = 'postmaster_review'"
        " AND message_id = ?",
        (message_id,),
    ) == [(None, "mark=agree via=window")]
    assert screening_of(client, message_id)["review"] == "agree"
    letter_view = client.get(f"/api/messages/{message_id}").json()
    assert letter_view["screening"]["review"] == "agree"


def test_too_strict_replaces_an_earlier_mark(client):
    message_id = flagged()
    assert post(client, review_path(message_id), {"mark": "agree"}).status_code == 200
    response = post(client, review_path(message_id), {"mark": "too-strict"})
    assert response.json() == {"message_id": message_id, "review": "too-strict"}
    assert query("SELECT mark FROM screening_reviews") == [("too-strict",)]
    assert screening_of(client, message_id)["review"] == "too-strict"


@pytest.mark.parametrize("body", [{}, {"mark": "too-lenient"}, {"mark": 1}])
def test_only_fair_flag_or_too_strict(client, body):
    message_id = flagged()
    response = post(client, review_path(message_id), body)
    assert response.status_code == 400
    assert response.json() == {"error": window.REVIEW_MARK}
    assert query("SELECT * FROM screening_reviews") == []


def test_unknown_and_unscreened_letters_are_refused(client):
    unknown = post(client, review_path(ids.new_ulid()), {"mark": "agree"})
    assert unknown.status_code == 400
    assert unknown.json() == {"error": "message not found"}
    unscreened = post(client, review_path(flagged(screen=False)), {"mark": "agree"})
    assert unscreened.status_code == 400
    assert unscreened.json() == {"error": "the letter has no verdict to review"}
    assert query("SELECT * FROM screening_reviews") == []
    assert query("SELECT 1 FROM audit_log WHERE action = 'postmaster_review'") == []
