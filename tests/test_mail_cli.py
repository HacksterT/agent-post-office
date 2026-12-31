"""`postoffice mail ...` end to end: the command as a subprocess, the server in-process.

Each run uses the shim helper's env (a fake `security` first on PATH, a child
POSTOFFICE_HOME that must never be created) and checks that no issued token
reaches its stdout or stderr.
"""

import json
import os
import socket
import subprocess
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from postoffice import auth, cli, client, db
from postoffice import shim as shim_module
from tests.helpers import (
    FAKE_SECURITY,
    POSTOFFICE,
    Shim,
    audit_rows,
    call,
    free_port,
    issue,
    mcp_session,
)

INLINE_LIMIT = 65536
BODY = "Body line one.\nCafé, line two.\n"


@dataclass
class Run:
    code: int
    stdout: str
    stderr: str

    def json(self) -> dict[str, Any]:
        """Return stdout parsed as the one JSON object on one line."""
        assert self.stdout.endswith("\n")
        [line] = self.stdout.splitlines()
        parsed: dict[str, Any] = json.loads(line)
        return parsed


def run_mail(shim: Shim, cwd: Path, *args: str, stdin: str = "") -> Run:
    """Run `postoffice mail <args>` from `cwd` with the shim helper's env."""
    env = {**os.environ, **shim.env}
    for name in ("POSTOFFICE_TOKEN", "POSTOFFICE_BOX", "POSTOFFICE_URL"):
        if name not in shim.env:
            env.pop(name, None)
    finished = subprocess.run(
        [POSTOFFICE, "mail", *args],
        cwd=cwd,
        env=env,
        input=stdin.encode(),
        capture_output=True,
        timeout=60,
        check=False,
    )
    run = Run(finished.returncode, finished.stdout.decode(), finished.stderr.decode())
    for secret in shim.secrets:
        assert secret not in run.stdout
        assert secret not in run.stderr
    assert not shim.home.exists()
    return run


def ok(run: Run) -> dict[str, Any]:
    assert (run.code, run.stderr) == (0, ""), run
    return run.json()


def refused(run: Run) -> dict[str, Any]:
    assert (run.code, run.stderr) == (1, ""), run
    return run.json()


def failed(run: Run) -> str:
    """Exit 2, empty stdout and one `postoffice mail:` stderr line; return it."""
    assert run.code == 2
    assert run.stdout == ""
    assert run.stderr.endswith("\n")
    [line] = run.stderr.splitlines()
    assert line.startswith("postoffice mail: ")
    assert "Traceback" not in run.stderr
    return line


@pytest.fixture
def wired(url: str, shim: Shim) -> Shim:
    """The shim env with a claude_code token and POSTOFFICE_URL at the server."""
    shim.env["POSTOFFICE_TOKEN"] = shim.token()
    shim.env["POSTOFFICE_BOX"] = "claude_code"
    shim.env["POSTOFFICE_URL"] = f"{url}/mcp"
    return shim


async def send_as(url: str, box: str, **arguments: Any) -> str:
    """Send through MCP as `box`; return the message id."""
    arguments.setdefault("to", "claude_code")
    arguments.setdefault("summary", "hello")
    arguments.setdefault("parts", [{"text": "hi"}])
    async with mcp_session(url, issue(box)) as (session, _):
        sent = await call(session, "send", arguments)
    message_id: str = sent["message_id"]
    return message_id


async def tool(
    url: str, box: str, name: str, arguments: dict[str, Any] | None = None
) -> dict[str, Any]:
    """Call one tool through MCP as `box`; return its structured result."""
    async with mcp_session(url, issue(box)) as (session, _):
        return await call(session, name, arguments)


async def deliver_file(url: str, content: str) -> str:
    """Upload `content` as troy and send it to claude_code; return its blob id."""
    async with mcp_session(url, issue("troy")) as (session, _):
        stored = await call(
            session,
            "put_file",
            {"filename": "notes.md", "media_type": "text/markdown", "content": content},
        )
        await call(
            session,
            "send",
            {
                "to": "claude_code",
                "summary": "file attached",
                "parts": [{"url": f"blob:sha256:{stored['blob_id']}"}],
            },
        )
    blob_id: str = stored["blob_id"]
    return blob_id


def test_help_lists_the_subcommands():
    finished = subprocess.run(
        [POSTOFFICE, "mail", "--help"], capture_output=True, text=True, check=False
    )
    assert finished.returncode == 0
    for name in (
        "whoami",
        "boxes",
        "repos",
        "check",
        "read",
        "ack",
        "send",
        "thread",
        "get-file",
    ):
        assert name in finished.stdout
    top = subprocess.run(
        [POSTOFFICE, "--help"], capture_output=True, text=True, check=False
    )
    assert (
        "{admin,serve,window,glance,home,shim,hook,setup,mail,postmaster,relay}"
        in top.stdout
    )


def test_mail_without_a_subcommand_is_a_usage_error(shim, plain_dir):
    run = run_mail(shim, plain_dir)
    assert run.code == 2
    assert run.stdout == ""
    assert "usage: postoffice mail" in run.stderr


def test_whoami(url, wired, plain_dir):
    run = run_mail(wired, plain_dir, "whoami")
    assert run.json() == {
        "box_id": "claude_code",
        "current_repo": None,
        "repo_path": None,
        "protocol": 2,
    }
    assert ok(run) == run.json()


def test_whoami_ignores_proxy_variables(url, wired, plain_dir, proxy):
    """The command's subprocess has every proxy variable set and still goes direct."""
    run = run_mail(wired, plain_dir, "whoami")
    assert ok(run) == {
        "box_id": "claude_code",
        "current_repo": None,
        "repo_path": None,
        "protocol": 2,
    }
    assert proxy.accepted == 0


@pytest.mark.parametrize("userinfo", ["", "user:pw@"])
def test_whoami_in_a_repo_with_server_option(url, wired, repo_a, userinfo):
    """A --server naming the configured URL, userinfo aside, changes nothing."""
    server = f"{url}/mcp".replace("http://", f"http://{userinfo}")
    run = run_mail(wired, repo_a / "docs", "whoami", "--server", server)
    assert ok(run) == {
        "box_id": "claude_code",
        "current_repo": "repo-a",
        "repo_path": str(repo_a),
        "protocol": 2,
    }


def test_repo_dir_names_the_checkout(url, wired, repo_a, plain_dir):
    """POSTOFFICE_REPO_DIR stands in for a working directory outside the repo."""
    wired.env["POSTOFFICE_REPO_DIR"] = str(repo_a / "docs")
    run = run_mail(wired, plain_dir, "whoami")
    assert ok(run) == {
        "box_id": "claude_code",
        "current_repo": "repo-a",
        "repo_path": str(repo_a),
        "protocol": 2,
    }


def test_relative_repo_dir_gives_no_repo(url, wired, repo_a):
    """A relative POSTOFFICE_REPO_DIR is no repo, even run from the checkout."""
    wired.env["POSTOFFICE_REPO_DIR"] = "docs"
    run = run_mail(wired, repo_a, "whoami")
    assert ok(run) == {
        "box_id": "claude_code",
        "current_repo": None,
        "repo_path": None,
        "protocol": 2,
    }


@pytest.mark.anyio
async def test_check_and_its_options(url, repo_a, wired, plain_dir):
    tagged = await send_as(url, "troy", to="claude_code@repo-a", summary="tagged")
    untagged = await send_as(url, "troy", summary="untagged")

    def ids(result: dict[str, Any]) -> list[str]:
        return [message["message_id"] for message in result["messages"]]

    assert ids(ok(run_mail(wired, plain_dir, "check"))) == [untagged]
    assert ids(ok(run_mail(wired, plain_dir, "check", "--repo", "repo-a"))) == [
        untagged,
        tagged,
    ]
    assert ids(ok(run_mail(wired, plain_dir, "check", "--repo", "*"))) == [
        untagged,
        tagged,
    ]
    limited = run_mail(wired, plain_dir, "check", "--repo", "*", "--limit", "1")
    assert ids(ok(limited)) == [untagged]
    ok(run_mail(wired, plain_dir, "read", untagged))
    assert ids(ok(run_mail(wired, plain_dir, "check"))) == []
    included = run_mail(wired, plain_dir, "check", "--include-read")
    assert ids(ok(included)) == [untagged]
    assert BODY not in included.stdout


@pytest.mark.anyio
async def test_check_owed_and_ack_reply_owed(url, wired, plain_dir):
    asked = await send_as(url, "troy", summary="answer me", response_expected=True)
    await send_as(url, "troy", summary="fyi")
    acked = run_mail(wired, plain_dir, "ack", asked)
    assert ok(acked) == {"ok": True, "reply_owed": True}
    assert acked.stdout.count("\n") == 1
    owed = ok(run_mail(wired, plain_dir, "check", "--owed"))
    assert [message["message_id"] for message in owed["messages"]] == [asked]
    await send_as(url, "claude_code", to="troy", summary="done", in_reply_to=asked)
    assert ok(run_mail(wired, plain_dir, "check", "--owed")) == {"messages": []}
    assert ok(run_mail(wired, plain_dir, "ack", asked)) == {"ok": True}


@pytest.mark.anyio
async def test_read_matches_the_server(url, wired, plain_dir):
    message_id = await send_as(url, "troy", parts=[{"text": BODY}])
    envelope = ok(run_mail(wired, plain_dir, "read", message_id))
    assert envelope["message_id"] == message_id
    assert envelope["sender_box"] == "troy"
    assert envelope["parts"] == [{"text": BODY}]
    assert envelope == await tool(
        url, "claude_code", "read", {"message_id": message_id}
    )


@pytest.mark.anyio
async def test_control_characters_print_as_json_escapes(url, wired, plain_dir):
    message_id = await send_as(url, "troy", parts=[{"text": "\x1b[31mred\x07"}])
    run = run_mail(wired, plain_dir, "read", message_id)
    assert ok(run)["parts"] == [{"text": "\x1b[31mred\x07"}]
    assert "\x1b" not in run.stdout and "\x07" not in run.stdout
    assert "\\u001b[31mred\\u0007" in run.stdout


@pytest.mark.anyio
async def test_ack_with_a_note(url, wired, plain_dir):
    first = await send_as(url, "troy")
    second = await send_as(url, "troy")
    assert ok(run_mail(wired, plain_dir, "ack", first)) == {"ok": True}
    noted = run_mail(wired, plain_dir, "ack", second, "--note", "handled by test")
    assert ok(noted) == {"ok": True}
    acks = [row for row in audit_rows() if row[1] == "ack"]
    assert [row[2] for row in acks] == [None, "handled by test"]
    assert ok(run_mail(wired, plain_dir, "check", "--include-read")) == {"messages": []}


@pytest.mark.anyio
async def test_send_from_stdin_to_two_boxes(url, wired, plain_dir):
    run = run_mail(
        wired,
        plain_dir,
        "send",
        "--to",
        "troy",
        "--to",
        "claude_desktop",
        "--summary",
        "two boxes",
        "--file",
        "-",
        stdin=BODY,
    )
    message_id = ok(run)["message_id"]
    for box in ("troy", "claude_desktop"):
        envelope = await tool(url, box, "read", {"message_id": message_id})
        assert envelope["sender_box"] == "claude_code"
        assert envelope["summary"] == "two boxes"
        assert envelope["parts"] == [{"text": BODY}]


@pytest.mark.anyio
async def test_send_from_a_file_with_every_option(url, repo_a, wired, plain_dir):
    first = await send_as(url, "troy", summary="question")
    body = plain_dir / "body.md"
    body.write_text(BODY)
    question = await tool(url, "claude_code", "read", {"message_id": first})
    thread_id = question["thread_id"]
    run = run_mail(
        wired,
        plain_dir,
        "send",
        "--to",
        "troy",
        "--summary",
        "answer",
        "--file",
        str(body),
        "--kind",
        "task",
        "--repo",
        "repo-a",
        "--thread",
        thread_id,
        "--in-reply-to",
        first,
        "--response-expected",
    )
    message_id = ok(run)["message_id"]
    envelope = await tool(url, "troy", "read", {"message_id": message_id})
    assert envelope["parts"] == [{"text": BODY}]
    assert envelope["kind"] == "task"
    assert envelope["repo_id"] == "repo-a"
    assert envelope["thread_id"] == thread_id
    assert envelope["in_reply_to"] == first
    assert envelope["response_expected"] is True


def test_send_help_takes_no_body_text(shim, plain_dir):
    finished = subprocess.run(
        [POSTOFFICE, "mail", "send", "--help"],
        capture_output=True,
        text=True,
        check=False,
    )
    usage = finished.stdout.split("\n\n")[0].split()
    assert usage[:4] == ["usage:", "postoffice", "mail", "send"]
    options = [word for word in usage[4:] if word.lstrip("[").startswith("-")]
    assert [option.strip("[]") for option in options] == [
        "-h",
        "--server",
        "--to",
        "--summary",
        "--file",
        "--kind",
        "--repo",
        "--thread",
        "--in-reply-to",
        "--response-expected",
    ]
    assert "--file PATH" in finished.stdout
    assert "task or admin" in " ".join(finished.stdout.split())
    # No positional: a trailing word is an error, not a body.
    extra = run_mail(
        shim, plain_dir, "send", "--to", "troy", "--summary", "s", "--file", "-", "hi"
    )
    assert extra.code == 2 and "unrecognized arguments: hi" in extra.stderr


@pytest.mark.parametrize("content", [None, b"\xff\xfe not utf-8"])
def test_send_body_refused_locally(url, wired, plain_dir, content):
    path = plain_dir / "body.bin"
    if content is not None:
        path.write_bytes(content)
    run = run_mail(
        wired, plain_dir, "send", "--to", "troy", "--summary", "s", "--file", str(path)
    )
    error = refused(run)["error"]
    assert str(path) in error
    assert ("UTF-8" in error) == (content is not None)
    assert not [row for row in audit_rows() if row[1] == "send"]


def test_send_repo_required(url, repo_a, wired, plain_dir):
    run = run_mail(
        wired,
        plain_dir,
        "send",
        "--to",
        "claude_code",
        "--kind",
        "task",
        "--summary",
        "needs a repo",
        "--file",
        "-",
        stdin="x",
    )
    detail = refused(run)
    assert detail["error"] == "repo_required"
    assert detail["repos"] == ["repo-a", "repo-b"]


@pytest.mark.anyio
async def test_send_admin_kind(url, repo_a, wired, plain_dir):
    args = ["send", "--to", "troy", "--kind", "admin", "--summary", "s", "--file", "-"]
    message_id = ok(run_mail(wired, plain_dir, *args, stdin="disk?"))["message_id"]
    envelope = await tool(url, "troy", "read", {"message_id": message_id})
    assert (envelope["kind"], envelope["repo_id"]) == ("admin", None)

    before = [row for row in audit_rows() if row[1] == "send"]
    run = run_mail(wired, plain_dir, *args, "--repo", "repo-a", stdin="disk?")
    # The MCP SDK prefixes every tool error it raises; the server's text follows.
    assert refused(run) == {
        "error": "Error executing tool send:"
        " admin mail is not about a repo; leave repo empty"
    }
    assert [row for row in audit_rows() if row[1] == "send"] == before


def test_read_unknown_id(url, wired, plain_dir):
    detail = refused(run_mail(wired, plain_dir, "read", "no-such-message"))
    assert list(detail) == ["error"]
    assert "message not found" in detail["error"]


@pytest.mark.anyio
async def test_grok_box_from_the_keychain(url, shim, plain_dir):
    assert cli.main(["admin", "add-box", "grok", "--name", "GrokBot"]) == 0
    shim.fake_security(FAKE_SECURITY)
    shim.env["FAKE_KEYCHAIN_TOKEN"] = shim.token("grok")
    shim.env["EXPECT_BOX"] = "grok"
    shim.env["POSTOFFICE_BOX"] = "grok"
    shim.env["POSTOFFICE_URL"] = f"{url}/mcp"
    assert ok(run_mail(shim, plain_dir, "whoami"))["box_id"] == "grok"
    run = run_mail(
        shim, plain_dir, "send", "--to", "troy", "--summary", "hi", "--file", "-"
    )
    message_id = ok(run)["message_id"]
    envelope = await tool(url, "troy", "read", {"message_id": message_id})
    assert envelope["sender_box"] == "grok"


@pytest.mark.anyio
async def test_boxes_as_grok(url, shim, plain_dir):
    """`boxes` prints the server's own `list_boxes` result as one JSON line."""
    assert cli.main(["admin", "add-box", "grok", "--name", "GrokBot"]) == 0
    shim.fake_security(FAKE_SECURITY)
    shim.env["FAKE_KEYCHAIN_TOKEN"] = shim.token("grok")
    shim.env["EXPECT_BOX"] = "grok"
    shim.env["POSTOFFICE_BOX"] = "grok"
    shim.env["POSTOFFICE_URL"] = f"{url}/mcp"
    listed = ok(run_mail(shim, plain_dir, "boxes"))
    assert listed == await tool(url, "grok", "list_boxes")
    ids = [box["box_id"] for box in listed["boxes"]]
    assert {"claude_code", "grok", "troy"} <= set(ids)


@pytest.mark.anyio
async def test_repos_matches_the_server(url, repo_a, wired, plain_dir):
    """`repos` prints the server's own `list_repos` result as one JSON line."""
    listed = ok(run_mail(wired, plain_dir, "repos"))
    assert listed == await tool(url, "claude_code", "list_repos")
    assert [repo["repo_id"] for repo in listed["repos"]] == ["repo-a", "repo-b"]


@pytest.mark.anyio
async def test_thread_and_its_last_option(url, wired, plain_dir):
    """`thread` calls get_thread; `last_n` is sent only when --last is given."""
    first = await send_as(url, "troy", summary="one")
    async with mcp_session(url, issue("troy")) as (session, _):
        sent = await call(
            session,
            "send",
            {
                "to": "claude_code",
                "summary": "two",
                "parts": [{"text": BODY}],
                "in_reply_to": first,
            },
        )
        thread_id: str = sent["thread_id"]
        third = await call(
            session,
            "send",
            {
                "to": "claude_code",
                "summary": "three",
                "parts": [{"text": "hi"}],
                "thread_id": thread_id,
            },
        )

    def ids(result: dict[str, Any]) -> list[str]:
        return [message["message_id"] for message in result["messages"]]

    default = ok(run_mail(wired, plain_dir, "thread", thread_id))
    assert default == await tool(
        url, "claude_code", "get_thread", {"thread_id": thread_id}
    )
    assert ids(default) == [sent["message_id"], third["message_id"]]
    every = ok(run_mail(wired, plain_dir, "thread", thread_id, "--last", "3"))
    assert ids(every) == [first, sent["message_id"], third["message_id"]]
    assert every["messages"][1]["parts"] == [{"text": BODY}]
    last = ok(run_mail(wired, plain_dir, "thread", thread_id, "--last", "1"))
    assert ids(last) == [third["message_id"]]


@pytest.mark.anyio
async def test_thread_not_sent_or_received_is_not_found(url, wired, plain_dir):
    """A thread the box neither sent nor received is `message not found`, exit 1."""
    other = await send_as(url, "troy", to="claude_desktop", summary="not yours")
    for thread_id in (other, "no-such-thread"):
        detail = refused(run_mail(wired, plain_dir, "thread", thread_id))
        assert list(detail) == ["error"]
        assert "message not found" in detail["error"]


def test_thread_last_below_one_is_a_tool_error(url, wired, plain_dir):
    detail = refused(run_mail(wired, plain_dir, "thread", "t", "--last", "0"))
    assert "last_n must be at least 1" in detail["error"]


@pytest.mark.anyio
async def test_get_file_inline_and_over_the_limit(url, repo_a, wired):
    line = "0123456789abcdef" * 4 + "\n"
    edge = (line * (INLINE_LIMIT // len(line) + 1))[:INLINE_LIMIT]
    big = edge + "x"
    edge_id = await deliver_file(url, edge)
    big_id = await deliver_file(url, big)
    envelope = ok(run_mail(wired, repo_a, "get-file", edge_id))
    assert envelope["content"] == edge
    assert envelope == await tool(url, "claude_code", "get_file", {"blob_id": edge_id})
    run = run_mail(wired, repo_a, "get-file", big_id)
    error = refused(run)["error"]
    assert "--save-to" in error
    assert str(INLINE_LIMIT + 1) in error and str(INLINE_LIMIT) in error
    assert line not in run.stdout


@pytest.mark.anyio
async def test_get_file_save_to(url, repo_a, wired):
    content = "# Received\n\nCafé notes.\n" * 5000
    blob_id = await deliver_file(url, content)
    run = run_mail(wired, repo_a, "get-file", blob_id, "--save-to", "docs/x.txt")
    size = len(content.encode())
    assert ok(run) == {"saved_to": "docs/x.txt", "size_bytes": size}
    assert (repo_a / "docs" / "x.txt").read_bytes() == content.encode()
    # The path is relative to the repo top level, not the working directory.
    again = run_mail(
        wired, repo_a / "docs", "get-file", blob_id, "--save-to", "docs/x.txt"
    )
    assert "overwrite" in refused(again)["error"]
    replaced = run_mail(
        wired, repo_a, "get-file", blob_id, "--save-to", "docs/x.txt", "--overwrite"
    )
    assert ok(replaced) == {"saved_to": "docs/x.txt", "size_bytes": size}


def snapshot(root: Path) -> dict[str, bytes | None]:
    """Map every path under `root` to its bytes (None for a directory)."""
    return {
        str(path): path.read_bytes() if path.is_file() else None
        for path in sorted(root.rglob("*"))
    }


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("save_to", "words"),
    [
        ("../out", "outside the repo"),
        (".git/x", "inside .git"),
        ("CLAUDE.md", "protected"),
        (".claude/settings.json", "protected"),
        ("docs/existing.md", "overwrite"),
    ],
)
async def test_get_file_save_to_refused(url, repo_a, wired, save_to, words):
    (repo_a / ".claude").mkdir()
    (repo_a / "docs" / "existing.md").write_text("old\n")
    blob_id = await deliver_file(url, "new content\n")
    before = snapshot(repo_a.parent)
    run = run_mail(wired, repo_a, "get-file", blob_id, "--save-to", save_to)
    assert words in refused(run)["error"]
    assert snapshot(repo_a.parent) == before


@pytest.mark.anyio
@pytest.mark.parametrize("overwrite", [False, True])
@pytest.mark.parametrize(
    "save_to",
    [
        "data/postal-rules.md",
        "data/postoffice.db",
        "data/window.pid",
        "store/postal-rules.md",
        "STORE/postal-rules.md",
        "docs/link/postal-rules.md",
    ],
)
async def test_get_file_save_to_the_data_home_is_refused(
    url, repo_a, wired, save_to, overwrite
):
    for home in (repo_a / "data", repo_a / "store"):
        home.mkdir()
        for name in ("postal-rules.md", "postoffice.db", "window.pid"):
            (home / name).write_text("live\n")
    (repo_a / "docs" / "link").symlink_to(repo_a / "store")
    wired.env["POSTOFFICE_HOME"] = str(repo_a / "store")
    blob_id = await deliver_file(url, "mailed rules\n")
    before = snapshot(repo_a.parent)
    flags = ["--overwrite"] if overwrite else []
    run = run_mail(wired, repo_a, "get-file", blob_id, "--save-to", save_to, *flags)
    assert "data home is protected" in refused(run)["error"]
    assert snapshot(repo_a.parent) == before


def test_get_file_save_to_outside_a_repo(url, wired, plain_dir):
    run = run_mail(wired, plain_dir, "get-file", "0" * 64, "--save-to", "x.txt")
    assert "git repo" in refused(run)["error"]
    assert os.listdir(plain_dir) == []
    assert not [row for row in audit_rows() if row[1] == "get_file"]


@pytest.mark.parametrize("command", ["whoami", "boxes"])
def test_no_token(shim, plain_dir, command):
    """No token: the fixed line, and the listening server is never connected to."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(16)
        sock.setblocking(False)
        shim.env["POSTOFFICE_URL"] = f"http://127.0.0.1:{sock.getsockname()[1]}/mcp"
        line = failed(run_mail(shim, plain_dir, command))
        with pytest.raises(BlockingIOError):
            sock.accept()
    assert line == (
        "postoffice mail: no token (set POSTOFFICE_TOKEN, or run: set POSTOFFICE_BOX)"
    )


def test_no_token_names_the_box(shim, plain_dir):
    shim.env["POSTOFFICE_BOX"] = "grok"
    shim.env["POSTOFFICE_URL"] = f"http://127.0.0.1:{free_port()}/mcp"
    line = failed(run_mail(shim, plain_dir, "whoami"))
    assert "issue-token grok --keychain" in line


@pytest.mark.parametrize("which", ["revoked", "unknown"])
def test_refused_token(url, shim, plain_dir, which):
    value = shim.token()
    if which == "revoked":
        assert cli.main(["admin", "revoke", auth.hash_token(value)[:8]]) == 0
    else:
        value = "made-up-token-0123456789abcdef0123456789abcdef"
        shim.secrets.append(value)
    shim.env["POSTOFFICE_TOKEN"] = value
    shim.env["POSTOFFICE_URL"] = f"{url}/mcp"
    line = failed(run_mail(shim, plain_dir, "whoami"))
    assert line == "postoffice mail: token refused"


def test_server_down(shim, plain_dir):
    shim.env["POSTOFFICE_TOKEN"] = shim.token()
    shim.env["POSTOFFICE_URL"] = f"http://127.0.0.1:{free_port()}/mcp"
    line = failed(run_mail(shim, plain_dir, "check"))
    assert line == "postoffice mail: server not reachable"


@pytest.fixture
def silent_url() -> Iterator[str]:
    """A socket that accepts connections (in its backlog) and never answers."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(16)
        yield f"http://127.0.0.1:{sock.getsockname()[1]}/mcp"


def test_server_never_answers(shim, plain_dir, silent_url):
    assert client.DEADLINE_SECONDS == 10.0
    shim.env["POSTOFFICE_TOKEN"] = shim.token()
    shim.env["POSTOFFICE_URL"] = silent_url
    line = failed(run_mail(shim, plain_dir, "whoami"))
    assert line == "postoffice mail: server did not answer in time"


def test_server_userinfo_stays_out_of_stderr(shim, plain_dir):
    shim.env["POSTOFFICE_TOKEN"] = shim.token()
    shim.env["POSTOFFICE_URL"] = f"http://user:pw@127.0.0.1:{free_port()}/mcp"
    run = run_mail(shim, plain_dir, "whoami")
    assert failed(run) == "postoffice mail: server not reachable"
    assert "user" not in run.stderr and "pw" not in run.stderr


@pytest.mark.parametrize("where", ["--server", "POSTOFFICE_URL"])
@pytest.mark.parametrize(
    "host", ["127.1", "0x7f000001", "attacker.example", "localhost.attacker.example"]
)
def test_server_off_this_machine_is_refused(shim, plain_dir, where, host):
    """A non-loopback host is refused before the Keychain read or any connection.

    `127.1` and `0x7f000001` resolve to 127.0.0.1, so without the check the
    listening socket would see the connection.
    """
    marker = plain_dir.parent / "keychain-read"
    shim.fake_security(f"#!/bin/sh\ntouch {marker}\nexit 44\n")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(16)
        sock.setblocking(False)
        server = f"http://{host}:{sock.getsockname()[1]}/mcp"
        shim.env["POSTOFFICE_URL"] = server
        args = ["whoami"]
        if where == "--server":
            args += ["--server", server]
        line = failed(run_mail(shim, plain_dir, *args))
        with pytest.raises(BlockingIOError):
            sock.accept()
    assert line == (
        "postoffice mail: refusing to send the token to a server off this machine"
    )
    assert not marker.exists()


SERVER_REFUSED = (
    "postoffice mail: refusing --server: it is not the configured server URL"
)


@pytest.mark.parametrize(
    "args",
    [
        ["whoami"],
        ["boxes"],
        ["repos"],
        ["check"],
        ["read", "some-message"],
        ["ack", "some-message"],
        ["thread", "some-thread", "--last", "3"],
        ["send", "--to", "troy", "--summary", "s", "--file", "-"],
        ["get-file", "0" * 64],
    ],
    ids=lambda args: args[0],
)
def test_server_other_than_configured_is_refused(url, shim, plain_dir, args):
    """--server at another loopback port: refused before the Keychain or a connection.

    POSTOFFICE_URL names the running server; the second listener never sees a
    connection and the store gets no audit row.
    """
    marker = plain_dir.parent / "keychain-read"
    shim.fake_security(f"#!/bin/sh\ntouch {marker}\nexit 44\n")
    shim.env["POSTOFFICE_URL"] = f"{url}/mcp"
    before = audit_rows()
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(16)
        sock.setblocking(False)
        server = f"http://127.0.0.1:{sock.getsockname()[1]}/mcp"
        line = failed(run_mail(shim, plain_dir, *args, "--server", server, stdin=BODY))
        with pytest.raises(BlockingIOError):
            sock.accept()
    assert line == SERVER_REFUSED
    assert not marker.exists()
    assert audit_rows() == before


@pytest.mark.parametrize(
    "server",
    [
        "http://127.0.0.1:{other}/mcp",
        "http://localhost:{port}/mcp",
        "https://127.0.0.1:{port}/mcp",
        "http://127.0.0.1:{port}/other",
        None,
    ],
    ids=["port", "host", "scheme", "path", "default"],
)
def test_server_compared_exactly(shim, plain_dir, server):
    """Any difference from the configured URL, or from the default, is refused."""
    port = free_port()
    other = port - 1
    if server is None:
        assert shim_module.DEFAULT_URL == "http://127.0.0.1:7311/mcp"
        server = "http://127.0.0.1:{other}/mcp"
    else:
        shim.env["POSTOFFICE_URL"] = f"http://127.0.0.1:{port}/mcp"
    args = ["whoami", "--server", server.format(port=port, other=other)]
    assert failed(run_mail(shim, plain_dir, *args)) == SERVER_REFUSED


def test_loopback_hosts():
    for url in (
        "http://127.0.0.1:7311/mcp",
        "http://[::1]:7311/mcp",
        "http://localhost:7311/mcp",
        "http://user:pw@LOCALHOST/mcp",
    ):
        assert client.loopback(url), url
    for url in ("http://[::1/mcp", "mcp", "http://127.0.0.2/mcp", "file:///mcp"):
        assert not client.loopback(url), url


def test_loopback_has_one_home():
    assert client.LOOPBACK_HOSTS is shim_module.LOOPBACK_HOSTS
    assert client.loopback is shim_module.loopback


TROY_REFUSED = (
    "postoffice mail: refusing the troy box: only the post office window sends as troy"
)


@pytest.mark.parametrize(
    "args",
    [
        ["whoami"],
        ["boxes"],
        ["repos"],
        ["check"],
        ["read", "some-message"],
        ["ack", "some-message"],
        ["thread", "some-thread", "--last", "3"],
        ["send", "--to", "claude_code", "--summary", "s", "--file", "missing.md"],
        ["get-file", "0" * 64, "--save-to", "x.txt"],
    ],
    ids=lambda args: args[0],
)
def test_troy_box_is_refused(shim, repo_a, args):
    """The troy box: refused before the Keychain read, body, save_to or connection.

    A missing `--file` would otherwise exit 1, and `--save-to` is checked
    against the repo before the call.
    """
    marker = repo_a.parent / "keychain-read"
    shim.fake_security(f"#!/bin/sh\ntouch {marker}\nexit 44\n")
    shim.env["POSTOFFICE_BOX"] = "troy"
    before = snapshot(repo_a.parent)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(16)
        sock.setblocking(False)
        shim.env["POSTOFFICE_URL"] = f"http://127.0.0.1:{sock.getsockname()[1]}/mcp"
        line = failed(run_mail(shim, repo_a, *args))
        with pytest.raises(BlockingIOError):
            sock.accept()
    assert line == TROY_REFUSED
    assert not marker.exists()
    assert snapshot(repo_a.parent) == before


def test_troy_box_is_refused_with_a_token(shim, plain_dir):
    """A troy token in POSTOFFICE_TOKEN changes nothing: the box name is refused."""
    shim.env["POSTOFFICE_BOX"] = "troy"
    shim.env["POSTOFFICE_TOKEN"] = shim.token("troy")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(16)
        sock.setblocking(False)
        shim.env["POSTOFFICE_URL"] = f"http://127.0.0.1:{sock.getsockname()[1]}/mcp"
        line = failed(run_mail(shim, plain_dir, "whoami"))
        with pytest.raises(BlockingIOError):
            sock.accept()
    assert line == TROY_REFUSED


UNNAMED = "postoffice mail: refusing the server: it did not name the token's box"


async def troy_mail(url: str) -> tuple[str, str]:
    """Send troy a letter with a file, as claude_code; return its message and blob ids."""
    async with mcp_session(url, issue("claude_code")) as (session, _):
        stored = await call(
            session,
            "put_file",
            {"filename": "n.md", "media_type": "text/markdown", "content": "file"},
        )
        sent = await call(
            session,
            "send",
            {
                "to": "troy",
                "summary": "for troy",
                "parts": [{"url": f"blob:sha256:{stored['blob_id']}"}],
            },
        )
    return sent["message_id"], stored["blob_id"]


def message_count() -> int:
    conn = db.connect()
    try:
        count: int = conn.execute("SELECT count(*) FROM messages").fetchone()[0]
        return count
    finally:
        conn.close()


@pytest.mark.anyio
@pytest.mark.parametrize("box", [None, "claude_code"])
@pytest.mark.parametrize(
    "args",
    [
        ["whoami"],
        ["boxes"],
        ["repos"],
        ["check"],
        ["read", "{message}"],
        ["ack", "{message}"],
        ["thread", "{message}"],
        ["send", "--to", "claude_code", "--summary", "s", "--file", "-"],
        ["get-file", "{blob}", "--save-to", "saved.txt"],
    ],
    ids=lambda args: args[0],
)
async def test_troy_token_is_refused(url, repo_a, shim, args, box):
    """A troy token, whatever POSTOFFICE_BOX says: refused once the server names troy."""
    message_id, blob_id = await troy_mail(url)
    shim.env["POSTOFFICE_TOKEN"] = shim.token("troy")
    shim.env["POSTOFFICE_URL"] = f"{url}/mcp"
    if box is not None:
        shim.env["POSTOFFICE_BOX"] = box
    argv = [arg.format(message=message_id, blob=blob_id) for arg in args]
    run = run_mail(shim, repo_a, *argv, stdin="body")
    assert (run.code, run.stdout, run.stderr) == (2, "", f"{TROY_REFUSED}\n")
    assert [row for row in audit_rows() if row[0] == "troy"] == []
    assert message_count() == 1
    assert not (repo_a / "saved.txt").exists()


def test_troy_token_from_the_keychain_is_refused(url, shim, plain_dir):
    shim.fake_security(FAKE_SECURITY)
    shim.env["FAKE_KEYCHAIN_TOKEN"] = shim.token("troy")
    shim.env["EXPECT_BOX"] = "claude_code"
    shim.env["POSTOFFICE_BOX"] = "claude_code"
    shim.env["POSTOFFICE_URL"] = f"{url}/mcp"
    run = run_mail(shim, plain_dir, "whoami")
    assert (run.code, run.stdout, run.stderr) == (2, "", f"{TROY_REFUSED}\n")
    assert [row for row in audit_rows() if row[0] == "troy"] == []


def test_unnamed_box_is_refused(unnamed_url, shim, plain_dir):
    shim.env["POSTOFFICE_TOKEN"] = shim.token()
    shim.env["POSTOFFICE_URL"] = f"{unnamed_url}/mcp"
    run = run_mail(shim, plain_dir, "whoami")
    assert (run.code, run.stdout, run.stderr) == (2, "", f"{UNNAMED}\n")
    assert [row for row in audit_rows() if row[1] == "whoami"] == []


@pytest.mark.parametrize("box", [None, "claude_desktop"])
def test_other_token_works_whatever_the_box(url, shim, plain_dir, box):
    shim.env["POSTOFFICE_TOKEN"] = shim.token()
    shim.env["POSTOFFICE_URL"] = f"{url}/mcp"
    if box is not None:
        shim.env["POSTOFFICE_BOX"] = box
    assert ok(run_mail(shim, plain_dir, "whoami"))["box_id"] == "claude_code"
