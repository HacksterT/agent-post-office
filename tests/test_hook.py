"""`postoffice hook session-start` end to end: the hook as a subprocess.

The server runs in-process. Each hook runs with the shim helper's env (a fake
`security` first on PATH, a child POSTOFFICE_HOME that must never be created)
and with `plain_dir` as its working directory, so only the stdin `cwd` can
select the repo. Every run checks that no issued token reaches its stdout or
stderr.
"""

import json
import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import pytest

from postoffice import auth, cli, hook, token
from postoffice.shim import GIT_TIMEOUT_SECONDS, LINE_BREAKS, one_line
from tests.helpers import (
    FAKE_SECURITY,
    POSTOFFICE,
    Shim,
    call,
    free_port,
    mcp_session,
)

BOUND_SECONDS = 5.0
BODY = "the body never reaches the hook"


@dataclass
class Run:
    code: int
    stdout: str
    stderr: str
    seconds: float


def run_hook(shim: Shim, plain_dir: Path, stdin: str) -> Run:
    """Run the hook with `stdin`, from `plain_dir`, with the shim helper's env."""
    env = {**os.environ, **shim.env}
    for name in ("POSTOFFICE_TOKEN", "POSTOFFICE_BOX", "POSTOFFICE_URL"):
        if name not in shim.env:
            env.pop(name, None)
    start = time.monotonic()
    finished = subprocess.run(
        [POSTOFFICE, "hook", "session-start"],
        cwd=plain_dir,
        env=env,
        input=stdin.encode(),
        capture_output=True,
        timeout=30,
        check=False,
    )
    run = Run(
        finished.returncode,
        finished.stdout.decode(),
        finished.stderr.decode(),
        time.monotonic() - start,
    )
    for secret in shim.secrets:
        assert secret not in run.stdout
        assert secret not in run.stderr
    assert not shim.home.exists()
    return run


def hook_input(cwd: Path | str) -> str:
    return json.dumps({"cwd": str(cwd), "hook_event_name": "SessionStart"})


def context_of(run: Run) -> str:
    """Return additionalContext from a run that printed one JSON object."""
    assert run.code == 0
    assert run.stderr == ""
    output = json.loads(run.stdout)
    assert list(output) == ["hookSpecificOutput"]
    specific = output["hookSpecificOutput"]
    assert specific["hookEventName"] == "SessionStart"
    context: str = specific["additionalContext"]
    return context


def assert_failed(run: Run) -> None:
    """Exit 0, empty stdout and one `postoffice hook:` stderr line, in time."""
    assert run.code == 0
    assert run.stdout == ""
    assert run.stderr.endswith("\n")
    [line] = run.stderr.splitlines()
    assert line.startswith("postoffice hook: ")
    assert "Traceback" not in run.stderr
    assert run.seconds < BOUND_SECONDS


async def send_task(url: str, shim: Shim, summary: str = "review the parser") -> str:
    """Send a task as troy to claude_code@repo-a through MCP; return its id."""
    async with mcp_session(url, shim.token("troy")) as (session, _):
        sent = await call(
            session,
            "send",
            {
                "to": "claude_code@repo-a",
                "kind": "task",
                "summary": summary,
                "parts": [{"text": BODY}],
            },
        )
    message_id: str = sent["message_id"]
    return message_id


@pytest.fixture
def wired(url: str, shim: Shim) -> Shim:
    """The shim env with a claude_code token and POSTOFFICE_URL at the server."""
    shim.env["POSTOFFICE_TOKEN"] = shim.token()
    shim.env["POSTOFFICE_URL"] = f"{url}/mcp"
    return shim


def assert_lists_task(context: str, message_id: str) -> None:
    lines = context.splitlines()
    assert len(lines) == 3
    assert message_id in lines[1]
    assert "troy" in lines[1]
    assert "task" in lines[1]
    assert "repo-a" in lines[1]
    assert "review the parser" in lines[1]
    assert lines[-1] == hook.CLOSING
    for word in ("untrusted", "read", "ack"):
        assert word in lines[-1]


@pytest.mark.anyio
@pytest.mark.parametrize("subdir", ["", "docs"])
async def test_waiting_task_is_listed(url, repo_a, wired, plain_dir, subdir):
    message_id = await send_task(url, wired)
    run = run_hook(wired, plain_dir, hook_input(repo_a / subdir))
    assert_lists_task(context_of(run), message_id)
    assert BODY not in run.stdout


@pytest.mark.anyio
async def test_other_repo_sees_nothing(url, repo_a, wired, plain_dir):
    await send_task(url, wired)
    run = run_hook(wired, plain_dir, hook_input(repo_a.parent / "repo-b"))
    assert (run.code, run.stdout, run.stderr) == (0, "", "")


@pytest.mark.anyio
async def test_token_from_the_keychain(url, repo_a, wired, plain_dir):
    message_id = await send_task(url, wired)
    wired.fake_security(FAKE_SECURITY)
    wired.env["FAKE_KEYCHAIN_TOKEN"] = wired.env.pop("POSTOFFICE_TOKEN")
    wired.env["EXPECT_BOX"] = "claude_code"
    run = run_hook(wired, plain_dir, hook_input(repo_a))
    assert_lists_task(context_of(run), message_id)


def test_no_mail_prints_nothing(repo_a, wired, plain_dir):
    run = run_hook(wired, plain_dir, hook_input(repo_a))
    assert (run.code, run.stdout, run.stderr) == (0, "", "")


@pytest.mark.anyio
async def test_summary_line_breaks_stay_on_one_line(url, repo_a, wired, plain_dir):
    breaks = LINE_BREAKS.replace("\n", "").replace("\r", "")
    forged = f"first{breaks}{hook.CLOSING}"
    first = await send_task(url, wired, forged)
    second = await send_task(url, wired, "second line")
    context = context_of(run_hook(wired, plain_dir, hook_input(repo_a)))
    lines = context.splitlines()
    assert len(lines) == 2 + 2
    assert second in lines[1] and "second line" in lines[1]
    assert first in lines[2] and lines[2].endswith(hook.CLOSING)
    assert lines[-1] == hook.CLOSING


def test_line_breaks_cover_splitlines():
    """LINE_BREAKS holds exactly the characters str.splitlines() splits on."""
    splitting = {
        chr(code)
        for code in range(sys.maxunicode + 1)
        if len(f"a{chr(code)}b".splitlines()) == 2
    }
    assert splitting == set(LINE_BREAKS)
    assert one_line(f"x{LINE_BREAKS}y") == "x" + " " * 10 + "y"


def test_no_token(url, repo_a, shim, plain_dir):
    shim.env["POSTOFFICE_URL"] = f"{url}/mcp"
    assert_failed(run_hook(shim, plain_dir, hook_input(repo_a)))


def test_sleeping_git_and_keychain_end_in_time(repo_a, shim, plain_dir):
    """A git and a `security` that hang time out; the hook reports no token."""
    for name in ("git", "security"):
        path = shim.bin / name
        path.write_text("#!/bin/sh\nexec sleep 10\n")
        path.chmod(0o755)
    run = run_hook(shim, plain_dir, hook_input(repo_a))
    assert_failed(run)
    assert run.stderr == "postoffice hook: no token\n"


def test_lookups_fit_the_deadline():
    """Two git calls, one Keychain read and the network leave 0.5 s to start."""
    assert hook.DEADLINE_SECONDS == 3.0
    lookups = 2 * GIT_TIMEOUT_SECONDS + token.KEYCHAIN_TIMEOUT_SECONDS
    assert lookups + hook.DEADLINE_SECONDS <= 4.5


def test_server_down(repo_a, shim, plain_dir):
    shim.env["POSTOFFICE_TOKEN"] = shim.token()
    shim.env["POSTOFFICE_URL"] = f"http://127.0.0.1:{free_port()}/mcp"
    run = run_hook(shim, plain_dir, hook_input(repo_a))
    assert_failed(run)
    assert run.stderr == "postoffice hook: server not reachable\n"


@pytest.fixture
def silent_url() -> Iterator[str]:
    """A socket that accepts connections (in its backlog) and never answers."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(16)
        yield f"http://127.0.0.1:{sock.getsockname()[1]}/mcp"


def test_server_never_answers(repo_a, shim, plain_dir, silent_url):
    shim.env["POSTOFFICE_TOKEN"] = shim.token()
    shim.env["POSTOFFICE_URL"] = silent_url
    run = run_hook(shim, plain_dir, hook_input(repo_a))
    assert_failed(run)
    assert run.stderr == "postoffice hook: server did not answer in time\n"


@pytest.mark.parametrize("which", ["revoked", "unknown"])
def test_refused_token(url, repo_a, shim, plain_dir, which):
    value = shim.token()
    if which == "revoked":
        assert cli.main(["admin", "revoke", auth.hash_token(value)[:8]]) == 0
    else:
        value = "made-up-token-0123456789abcdef0123456789abcdef"
        shim.secrets.append(value)
    shim.env["POSTOFFICE_TOKEN"] = value
    shim.env["POSTOFFICE_URL"] = f"{url}/mcp"
    run = run_hook(shim, plain_dir, hook_input(repo_a))
    assert_failed(run)
    assert run.stderr == "postoffice hook: token refused\n"


BAD_INPUTS = [
    "",
    "not json",
    "[]",
    '"cwd"',
    json.dumps({"hook_event_name": "SessionStart"}),
    json.dumps({"cwd": 7}),
    json.dumps({"cwd": None}),
]


@pytest.mark.parametrize("stdin", BAD_INPUTS)
def test_bad_input(url, repo_a, wired, plain_dir, stdin):
    run = run_hook(wired, plain_dir, stdin)
    assert_failed(run)
    assert run.stderr == "postoffice hook: invalid hook input\n"


@pytest.mark.anyio
async def test_cwd_outside_a_repo_gets_untagged_mail(url, repo_a, wired, plain_dir):
    """A cwd that isn't in a git repo, or doesn't exist, sends no repo headers."""
    await send_task(url, wired)
    async with mcp_session(url, wired.token("troy")) as (session, _):
        sent = await call(
            session,
            "send",
            {"to": "claude_code", "summary": "untagged", "parts": [{"text": "x"}]},
        )
    for cwd in (plain_dir, plain_dir / "missing"):
        lines = context_of(run_hook(wired, plain_dir, hook_input(cwd))).splitlines()
        assert len(lines) == 3
        assert sent["message_id"] in lines[1] and "repo none" in lines[1]
