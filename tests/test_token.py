"""load_token: the env var, the Keychain through a stubbed `security`, the file."""

import logging
import os
import stat
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from postoffice import token

SECRET = "made-up-token-0123456789abcdef"
KEYCHAIN = ["security", "find-generic-password", "-s", "postoffice"]


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.delenv("POSTOFFICE_TOKEN", raising=False)
    monkeypatch.setenv("POSTOFFICE_BOX", "claude_code")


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


def test_keychain_needs_postoffice_box(monkeypatch, capsys):
    monkeypatch.delenv("POSTOFFICE_BOX", raising=False)
    calls = stub_security(monkeypatch, stdout=SECRET.encode() + b"\n")
    assert token.load_token() is None
    assert calls == []
    assert SECRET not in "".join(capsys.readouterr())


def test_keychain_for_the_named_box(monkeypatch, capsys):
    monkeypatch.setenv("POSTOFFICE_BOX", "claude_code")
    calls = stub_security(monkeypatch, stdout=SECRET.encode() + b"\n")
    assert token.load_token() == SECRET
    assert calls == [[*KEYCHAIN, "-a", "claude_code", "-w"]]
    assert SECRET not in "".join(capsys.readouterr())


@pytest.mark.parametrize("empty", ["POSTOFFICE_TOKEN", "POSTOFFICE_BOX"])
def test_empty_env_vars_count_as_unset(monkeypatch, empty):
    monkeypatch.setenv(empty, "")
    if empty == "POSTOFFICE_TOKEN":
        monkeypatch.setenv("POSTOFFICE_BOX", "claude_code")
        calls = stub_security(monkeypatch, stdout=SECRET.encode() + b"\n")
        assert token.load_token() == SECRET
        assert calls == [[*KEYCHAIN, "-a", "claude_code", "-w"]]
    else:
        monkeypatch.delenv("POSTOFFICE_BOX", raising=False)
        calls = stub_security(monkeypatch, stdout=SECRET.encode() + b"\n")
        assert token.load_token() is None
        assert calls == []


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


# --- token file ---------------------------------------------------------------


@pytest.fixture
def folder(user_home: Path) -> Path:
    return user_home / ".config" / "postoffice"


@pytest.fixture(autouse=True)
def quiet(capsys, caplog, user_home: Path) -> Iterator[None]:
    """After each test: no made-up token or token path on stdout, stderr or logs."""
    caplog.set_level(logging.DEBUG)
    yield
    captured = capsys.readouterr()
    for text in (captured.out, captured.err, caplog.text):
        assert SECRET not in text
        assert str(user_home) not in text


def write_token_file(
    folder: Path,
    box: str = "claude_code",
    content: bytes = SECRET.encode() + b"\n",
    folder_mode: int = 0o700,
    file_mode: int = 0o600,
) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(folder_mode)
    path = folder / f"{box}.token"
    path.write_bytes(content)
    path.chmod(file_mode)
    return path


def fail_keychain(monkeypatch) -> list[list[str]]:
    return stub_security(monkeypatch, returncode=44)


def test_home_is_a_temporary_directory(user_home, tmp_path_factory):
    assert Path.home() == user_home
    assert user_home.is_relative_to(tmp_path_factory.getbasetemp())
    assert os.listdir(user_home) == []


def test_token_dir_is_under_home(folder):
    assert token.token_dir() == folder


def test_file_is_read_when_the_keychain_has_nothing(monkeypatch, folder):
    calls = fail_keychain(monkeypatch)
    write_token_file(folder)
    assert token.load_token() == SECRET
    assert calls == [[*KEYCHAIN, "-a", "claude_code", "-w"]]


def test_file_follows_postoffice_box(monkeypatch, folder):
    monkeypatch.setenv("POSTOFFICE_BOX", "grok")
    calls = fail_keychain(monkeypatch)
    write_token_file(folder, content=b"claude-code-token\n")
    write_token_file(folder, box="grok")
    assert token.load_token() == SECRET
    assert calls == [[*KEYCHAIN, "-a", "grok", "-w"]]


def test_keychain_wins_over_the_file(monkeypatch, folder):
    stub_security(monkeypatch, stdout=SECRET.encode() + b"\n")
    write_token_file(folder, content=b"file-token\n")
    assert token.load_token() == SECRET


def test_env_var_wins_over_the_file(monkeypatch, folder):
    monkeypatch.setenv("POSTOFFICE_TOKEN", SECRET)
    calls = fail_keychain(monkeypatch)
    write_token_file(folder, content=b"file-token\n")
    assert token.load_token() == SECRET
    assert calls == []


def test_file_is_not_opened_when_the_env_var_or_keychain_answers(monkeypatch, folder):
    write_token_file(folder, content=b"file-token\n")
    opened: list[object] = []
    real_open = os.open

    def spy(path: Any, *args: Any, **kwargs: Any) -> int:
        opened.append(path)
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", spy)
    stub_security(monkeypatch, stdout=SECRET.encode() + b"\n")
    assert token.load_token() == SECRET
    monkeypatch.setenv("POSTOFFICE_TOKEN", SECRET)
    assert token.load_token() == SECRET
    assert opened == []


@pytest.mark.parametrize("box", ["../x", "X", "a/b", ".x", "x" * 65])
def test_invalid_box_opens_nothing(monkeypatch, folder, box):
    monkeypatch.setenv("POSTOFFICE_BOX", box)
    fail_keychain(monkeypatch)
    write_token_file(folder)
    (folder.parent / "x.token").write_bytes(SECRET.encode() + b"\n")
    (folder.parent / "x.token").chmod(0o600)
    opened: list[object] = []
    monkeypatch.setattr(os, "open", lambda *args, **kwargs: opened.append(args))
    assert token.load_token() is None
    assert token.load_file_token(box) is None
    assert opened == []


def test_no_folder_gives_none(monkeypatch, folder):
    fail_keychain(monkeypatch)
    assert token.load_token() is None


def test_no_file_gives_none(monkeypatch, folder):
    fail_keychain(monkeypatch)
    write_token_file(folder, box="other")
    assert token.load_token() is None


def test_symlinked_file_gives_none(monkeypatch, folder):
    fail_keychain(monkeypatch)
    target = write_token_file(folder, box="real")
    (folder / "claude_code.token").symlink_to(target)
    assert token.load_file_token("real") == SECRET
    assert token.load_token() is None


def test_symlinked_folder_gives_none(monkeypatch, folder):
    fail_keychain(monkeypatch)
    real = folder.parent / "real"
    write_token_file(real)
    folder.symlink_to(real)
    assert token.load_token() is None


def test_fifo_gives_none_without_blocking(monkeypatch, folder):
    fail_keychain(monkeypatch)
    write_token_file(folder, box="other")
    os.mkfifo(folder / "claude_code.token", 0o600)
    start = time.monotonic()
    assert token.load_token() is None
    assert time.monotonic() - start < 2.0


def test_file_that_is_not_regular_gives_none(monkeypatch, folder):
    """A readable special file with a token in it: fstat says FIFO, so no token."""
    fail_keychain(monkeypatch)
    write_token_file(folder)
    real_fstat = os.fstat

    def fstat(fd: int) -> os.stat_result:
        info = real_fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return info
        fields = list(info)
        fields[stat.ST_MODE] = stat.S_IFIFO | 0o600
        return os.stat_result(fields)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fstat", fstat)
        assert token.load_token() is None


@pytest.mark.parametrize("mode", [0o640, 0o604, 0o620, 0o602, 0o610, 0o601])
def test_file_with_group_or_other_bits_gives_none(monkeypatch, folder, mode):
    fail_keychain(monkeypatch)
    write_token_file(folder, file_mode=mode)
    assert token.load_token() is None


@pytest.mark.parametrize("mode", [0o720, 0o702, 0o770, 0o777])
def test_group_or_other_writable_folder_gives_none(monkeypatch, folder, mode):
    fail_keychain(monkeypatch)
    write_token_file(folder, folder_mode=mode)
    assert token.load_token() is None


@pytest.mark.parametrize("mode", [0o750, 0o755, 0o711])
def test_folder_readable_by_others_is_accepted(monkeypatch, folder, mode):
    fail_keychain(monkeypatch)
    write_token_file(folder, folder_mode=mode)
    assert token.load_token() == SECRET


def test_folder_owned_by_another_user_gives_none(monkeypatch, folder):
    fail_keychain(monkeypatch)
    write_token_file(folder)
    uid = os.getuid()
    monkeypatch.setattr(os, "getuid", lambda: uid + 1)
    assert token.load_token() is None


def test_file_owned_by_another_user_gives_none(monkeypatch, folder):
    """The folder is the user's; fstat reports another owner for the file only."""
    fail_keychain(monkeypatch)
    write_token_file(folder)
    real_fstat = os.fstat

    def fstat(fd: int) -> os.stat_result:
        info = real_fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return info
        fields = list(info)
        fields[stat.ST_UID] = os.getuid() + 1
        return os.stat_result(fields)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fstat", fstat)
        assert token.load_token() is None


@pytest.mark.parametrize(
    "content",
    [b"", b"\n", b"\r\n", b"\nsecond\n", b"\xff" + SECRET.encode() + b"\n"],
    ids=["empty", "newline-only", "crlf-only", "first-line-empty", "not-utf8"],
)
def test_no_token_in_the_file_gives_none(monkeypatch, folder, content):
    fail_keychain(monkeypatch)
    write_token_file(folder, content=content)
    assert token.load_token() is None


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (b"tok\r\nsecond\n", "tok"),
        (SECRET.encode(), SECRET),
        (SECRET.encode() + b"\nsecond", SECRET),
    ],
    ids=["crlf", "no-newline", "two-lines"],
)
def test_token_is_the_first_line(monkeypatch, folder, content, expected):
    fail_keychain(monkeypatch)
    write_token_file(folder, content=content)
    assert token.load_token() == expected


def spy_read(monkeypatch) -> list[int]:
    """Spy on os.read; return the list of byte counts it is asked for."""
    asked: list[int] = []
    real_read = os.read

    def read(fd: int, n: int) -> bytes:
        asked.append(n)
        return real_read(fd, n)

    monkeypatch.setattr(os, "read", read)
    return asked


def test_file_over_the_cap_gives_none_unread(monkeypatch, folder):
    fail_keychain(monkeypatch)
    line = SECRET.encode() + b"\n"
    content = line + b"x" * (token.TOKEN_FILE_MAX_BYTES + 1 - len(line))
    assert len(content) == token.TOKEN_FILE_MAX_BYTES + 1
    write_token_file(folder, content=content)
    asked = spy_read(monkeypatch)
    assert token.load_token() is None
    assert asked == []


def test_file_of_exactly_the_cap_gives_the_token(monkeypatch, folder):
    fail_keychain(monkeypatch)
    line = SECRET.encode() + b"\n"
    content = line + b"x" * (token.TOKEN_FILE_MAX_BYTES - len(line))
    assert len(content) == token.TOKEN_FILE_MAX_BYTES
    write_token_file(folder, content=content)
    assert token.load_token() == SECRET


def test_token_with_trailing_lines_under_the_cap(monkeypatch, folder):
    fail_keychain(monkeypatch)
    write_token_file(folder, content=SECRET.encode() + b"\nsecond\nthird\n")
    assert token.load_token() == SECRET


def test_file_that_grew_after_fstat_is_read_only_to_the_cap(monkeypatch, folder):
    """fstat reports a small size; the content is twice the cap."""
    fail_keychain(monkeypatch)
    content = SECRET.encode() + b"\n" + b"x" * (2 * token.TOKEN_FILE_MAX_BYTES)
    write_token_file(folder, content=content)
    real_fstat = os.fstat

    def fstat(fd: int) -> os.stat_result:
        info = real_fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            return info
        fields = list(info)
        fields[stat.ST_SIZE] = len(SECRET) + 1
        return os.stat_result(fields)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fstat", fstat)
        asked = spy_read(patch)
        assert token.load_token() == SECRET
    assert asked
    assert sum(asked) <= token.TOKEN_FILE_MAX_BYTES


def raise_oserror(*args: Any, **kwargs: Any) -> Any:
    raise PermissionError(13, "Permission denied", SECRET)


@pytest.mark.parametrize("name", ["open", "fstat", "read"])
def test_os_errors_give_none(monkeypatch, folder, name):
    fail_keychain(monkeypatch)
    write_token_file(folder)
    with monkeypatch.context() as patch:
        patch.setattr(os, name, raise_oserror)
        assert token.load_token() is None


def test_unknown_home_gives_none(monkeypatch, folder):
    fail_keychain(monkeypatch)
    write_token_file(folder)

    def home() -> Path:
        raise RuntimeError("Could not determine home directory.")

    monkeypatch.setattr(Path, "home", home)
    assert token.load_token() is None


@pytest.mark.parametrize(
    "case",
    [
        "valid",
        "file-mode",
        "folder-mode",
        "fifo",
        "not-utf8",
        "read-error",
        "over-cap",
    ],
)
def test_every_descriptor_is_closed(monkeypatch, folder, case):
    fail_keychain(monkeypatch)
    if case == "fifo":
        folder.mkdir(parents=True, mode=0o700)
        os.mkfifo(folder / "claude_code.token", 0o600)
    else:
        write_token_file(
            folder,
            content=b"\xff\n"
            if case == "not-utf8"
            else b"x" * (token.TOKEN_FILE_MAX_BYTES + 1)
            if case == "over-cap"
            else SECRET.encode(),
            folder_mode=0o720 if case == "folder-mode" else 0o700,
            file_mode=0o640 if case == "file-mode" else 0o600,
        )
    if case == "read-error":
        monkeypatch.setattr(os, "read", raise_oserror)
    opened: list[int] = []
    closed: list[int] = []
    real_open, real_close = os.open, os.close

    def spy_open(*args: Any, **kwargs: Any) -> int:
        fd = real_open(*args, **kwargs)
        opened.append(fd)
        return fd

    def spy_close(fd: int) -> None:
        closed.append(fd)
        real_close(fd)

    monkeypatch.setattr(os, "open", spy_open)
    monkeypatch.setattr(os, "close", spy_close)
    token.load_token()
    assert opened
    assert sorted(closed) == sorted(opened)


def test_keychain_token_never_reads_the_file(monkeypatch, folder):
    fail_keychain(monkeypatch)
    write_token_file(folder, box="troy")
    assert token.load_keychain_token("troy") is None
    assert token.load_file_token("troy") == SECRET


def test_window_reads_only_the_keychain():
    source = Path(token.__file__).with_name("window.py").read_text()
    assert "load_token" not in source
    assert "load_file_token" not in source
    assert "load_keychain_token" in source
