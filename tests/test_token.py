"""load_token: the env var first, then the Keychain through a stubbed `security`."""

import os
import subprocess
import time
from typing import Any

import pytest

from postoffice import token

SECRET = "made-up-token-0123456789abcdef"
KEYCHAIN = ["security", "find-generic-password", "-s", "postoffice"]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.delenv("POSTOFFICE_TOKEN", raising=False)
    monkeypatch.delenv("POSTOFFICE_BOX", raising=False)


def stub_security(
    monkeypatch, returncode: int = 0, stdout: bytes = b"", stderr: bytes = b""
) -> list[list[str]]:
    """Replace subprocess.run in token; return the list of argv it is called with."""
    calls: list[list[str]] = []

    def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        calls.append(argv)
        assert kwargs == {
            "capture_output": True,
            "check": False,
            "timeout": token.KEYCHAIN_TIMEOUT_SECONDS,
        }
        return subprocess.CompletedProcess(argv, returncode, stdout, stderr)

    monkeypatch.setattr(subprocess, "run", run)
    return calls


def test_env_var_comes_first(monkeypatch, capsys):
    monkeypatch.setenv("POSTOFFICE_TOKEN", SECRET)
    calls = stub_security(monkeypatch, stdout=b"keychain-token\n")
    assert token.load_token() == SECRET
    assert calls == []
    assert SECRET not in "".join(capsys.readouterr())


def test_keychain_for_the_default_box(monkeypatch, capsys):
    calls = stub_security(monkeypatch, stdout=SECRET.encode() + b"\n")
    assert token.load_token() == SECRET
    assert calls == [[*KEYCHAIN, "-a", "claude_code", "-w"]]
    assert SECRET not in "".join(capsys.readouterr())


@pytest.mark.parametrize("empty", ["POSTOFFICE_TOKEN", "POSTOFFICE_BOX"])
def test_empty_env_vars_count_as_unset(monkeypatch, empty):
    monkeypatch.setenv(empty, "")
    calls = stub_security(monkeypatch, stdout=SECRET.encode() + b"\n")
    assert token.load_token() == SECRET
    assert calls == [[*KEYCHAIN, "-a", "claude_code", "-w"]]


def test_keychain_account_is_postoffice_box(monkeypatch):
    monkeypatch.setenv("POSTOFFICE_BOX", "troy")
    calls = stub_security(monkeypatch, stdout=SECRET.encode() + b"\n")
    assert token.load_token() == SECRET
    assert calls == [[*KEYCHAIN, "-a", "troy", "-w"]]
    assert token.box_id() == "troy"


def test_only_the_trailing_newline_is_stripped(monkeypatch):
    stub_security(monkeypatch, stdout=SECRET.encode() + b"\n\n")
    assert token.load_token() == SECRET + "\n"


@pytest.mark.parametrize(
    ("returncode", "stdout"),
    [
        (44, SECRET.encode() + b"\n"),
        (0, b""),
        (0, b"\n"),
        (0, b"\xff" + SECRET.encode()),
    ],
    ids=["non-zero", "empty", "newline-only", "not-utf8"],
)
def test_no_token(monkeypatch, capsys, returncode, stdout):
    stub_security(
        monkeypatch, returncode, stdout, stderr=b"security: " + SECRET.encode()
    )
    assert token.load_token() is None
    assert SECRET not in "".join(capsys.readouterr())


def test_security_that_cannot_run_gives_none(monkeypatch):
    def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        raise FileNotFoundError(2, "No such file or directory", "security")

    monkeypatch.setattr(subprocess, "run", run)
    assert token.load_token() is None


def test_keychain_token_names_its_box_and_ignores_the_env(monkeypatch, capsys):
    monkeypatch.setenv("POSTOFFICE_TOKEN", "env-token")
    monkeypatch.setenv("POSTOFFICE_BOX", "claude_code")
    calls = stub_security(monkeypatch, stdout=SECRET.encode() + b"\n")
    assert token.load_keychain_token("troy") == SECRET
    assert calls == [[*KEYCHAIN, "-a", "troy", "-w"]]
    assert SECRET not in "".join(capsys.readouterr())


@pytest.mark.parametrize(
    ("returncode", "stdout"),
    [
        (44, SECRET.encode() + b"\n"),
        (0, b""),
        (0, b"\xff" + SECRET.encode()),
    ],
    ids=["non-zero", "empty", "not-utf8"],
)
def test_keychain_token_none(monkeypatch, capsys, returncode, stdout):
    monkeypatch.setenv("POSTOFFICE_TOKEN", "env-token")
    stub_security(
        monkeypatch, returncode, stdout, stderr=b"security: " + SECRET.encode()
    )
    assert token.load_keychain_token("troy") is None
    assert SECRET not in "".join(capsys.readouterr())


def test_keychain_timeout_gives_none(monkeypatch, capsys):
    """A TimeoutExpired carries the output, the token included; it never leaks."""

    def run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        raise subprocess.TimeoutExpired(
            argv, kwargs["timeout"], output=SECRET.encode(), stderr=SECRET.encode()
        )

    monkeypatch.setattr(subprocess, "run", run)
    assert token.load_keychain_token("troy") is None
    assert token.load_token() is None
    assert SECRET not in "".join(capsys.readouterr())


def test_sleeping_security_gives_none_in_time(monkeypatch, tmp_path):
    fake = tmp_path / "security"
    fake.write_text("#!/bin/sh\nexec sleep 10\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}:{os.environ['PATH']}")
    start = time.monotonic()
    assert token.load_keychain_token("troy") is None
    assert time.monotonic() - start < 2.0
