"""`postoffice mail` deadlines: `send` outlasts a held send's screening.

The client runs in-process through `cli.main`, so the deadlines can be
patched small. Held sends go from `claude_code` to the tunnel box `duet`
through the `test_doors` internal listener, with the stub model and rules
file from `test_postmaster` answering after a delay.
"""

import json
import logging
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from postoffice import cli, client, postmaster
from tests import test_doors, test_mail_cli, test_postmaster
from tests.helpers import issue
from tests.test_postmaster import verdict

# The listeners, the stub model, the rules file and the silent socket, as
# fixtures here too.
doors = test_doors.doors
model = test_postmaster.model
rules = test_postmaster.rules
silent_url = test_mail_cli.silent_url

SHORT_DEADLINE = 0.5
SEND_DEADLINE = 3.0
TIMED_OUT = "postoffice mail: server did not answer in time\n"


@pytest.fixture
def short(monkeypatch: pytest.MonkeyPatch, plain_dir: Path) -> Iterator[Path]:
    """Patch the deadlines small and run from a plain folder; restore logging."""
    monkeypatch.setattr(client, "DEADLINE_SECONDS", SHORT_DEADLINE)
    monkeypatch.setattr(client, "SEND_DEADLINE_SECONDS", SEND_DEADLINE)
    monkeypatch.delenv("POSTOFFICE_BOX", raising=False)
    monkeypatch.chdir(plain_dir)
    (plain_dir / "body.md").write_text("Held body.\n")
    yield plain_dir
    logging.disable(logging.NOTSET)


def wire(monkeypatch: pytest.MonkeyPatch, url: str, token: str) -> None:
    monkeypatch.setenv("POSTOFFICE_TOKEN", token)
    monkeypatch.setenv("POSTOFFICE_URL", url)


def mail(*args: str) -> int:
    return cli.main(["mail", *args])


def send() -> int:
    return mail("send", "--to", "duet", "--summary", "held", "--file", "body.md")


def printed(capsys: pytest.CaptureFixture[str]) -> dict[str, Any]:
    out, err = capsys.readouterr()
    assert err == ""
    [line] = out.splitlines()
    parsed: dict[str, Any] = json.loads(line)
    return parsed


def test_the_real_deadlines():
    assert client.DEADLINE_SECONDS == 10.0
    assert client.SEND_DEADLINE_SECONDS == 75.0
    assert client.SEND_DEADLINE_SECONDS > postmaster.DEADLINE_SECONDS


def test_held_send_outlasts_the_short_deadline_and_comes_back_certified(
    monkeypatch, capsys, short, doors, model, rules
):
    model.answer(verdict("flag", ["R1"], "Asks for credentials."))
    model.delay = SHORT_DEADLINE * 2
    wire(monkeypatch, f"{doors.internal}/mcp", issue("claude_code"))
    capsys.readouterr()  # the doors fixture's admin output
    assert send() == 0
    result = printed(capsys)
    assert result["certified"] is True
    assert result["message_id"]
    assert len(model.requests) == 1


def test_clear_held_send_outlasts_the_short_deadline(
    monkeypatch, capsys, short, doors, model, rules
):
    model.answer(verdict("clear"))
    model.delay = SHORT_DEADLINE * 2
    wire(monkeypatch, f"{doors.internal}/mcp", issue("claude_code"))
    capsys.readouterr()  # the doors fixture's admin output
    assert send() == 0
    result = printed(capsys)
    assert result["message_id"]
    assert "certified" not in result
    assert len(model.requests) == 1


def test_send_to_a_silent_server_ends_at_the_send_deadline(
    monkeypatch, capsys, short, silent_url
):
    wire(monkeypatch, silent_url, "made-up-token")
    started = time.monotonic()
    assert send() == 2
    elapsed = time.monotonic() - started
    assert capsys.readouterr() == ("", TIMED_OUT)
    assert SEND_DEADLINE <= elapsed < SEND_DEADLINE + 1.5


@pytest.mark.parametrize(
    "args",
    [["whoami"], ["check"], ["repos"], ["thread", "some-thread", "--last", "3"]],
    ids=lambda args: args[0],
)
def test_other_commands_keep_the_short_deadline(
    monkeypatch, capsys, short, silent_url, args
):
    wire(monkeypatch, silent_url, "made-up-token")
    started = time.monotonic()
    assert mail(*args) == 2
    elapsed = time.monotonic() - started
    assert capsys.readouterr() == ("", TIMED_OUT)
    assert SHORT_DEADLINE <= elapsed < SEND_DEADLINE / 2
