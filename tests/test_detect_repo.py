import os
import subprocess
import time
from pathlib import Path

import pytest

from postoffice import db, mail, shim
from postoffice.shim import REPO_PATH_HEADER, REPO_REMOTE_HEADER
from tests.helpers import git_init


def checkout(tmp_path: Path, origin: str | None) -> Path:
    path = git_init(tmp_path / "checkout")
    if origin is not None:
        subprocess.run(
            ["git", "-C", str(path), "remote", "add", "origin", origin], check=True
        )
    return path


def remote_header(tmp_path: Path, origin: str) -> str:
    top, headers = shim.detect_repo(str(checkout(tmp_path, origin)))
    assert top is not None
    return headers[REPO_REMOTE_HEADER]


def test_credentialed_https_remote_is_stripped(tmp_path):
    header = remote_header(tmp_path, "https://user:secret@example.invalid/o/r.git")
    assert header == "https://example.invalid/o/r.git"
    assert "user" not in header
    assert "secret" not in header


def test_user_only_https_remote_is_stripped(tmp_path):
    header = remote_header(tmp_path, "https://tok3n@example.invalid/o/r.git")
    assert header == "https://example.invalid/o/r.git"


def test_ssh_url_user_is_stripped(tmp_path):
    header = remote_header(tmp_path, "ssh://git@example.invalid:2222/o/r.git")
    assert header == "ssh://example.invalid:2222/o/r.git"


@pytest.mark.parametrize(
    "origin", ["https://example.invalid/o/r.git", "git@example.invalid:o/r.git"]
)
def test_remote_without_userinfo_is_sent_unchanged(tmp_path, origin):
    assert remote_header(tmp_path, origin) == origin


def test_checkout_without_origin_has_only_path_header(tmp_path):
    path = checkout(tmp_path, None)
    top, headers = shim.detect_repo(str(path))
    assert top is not None
    assert headers == {REPO_PATH_HEADER: top}


def test_directory_outside_git_has_no_headers(tmp_path):
    plain = tmp_path / "plain"
    plain.mkdir()
    assert shim.detect_repo(str(plain)) == (None, {})


@pytest.mark.parametrize(
    ("remote", "stripped"),
    [
        (
            "https://user:secret@example.invalid:8443/o/r.git",
            "https://example.invalid:8443/o/r.git",
        ),
        ("https://user:secret@[::1]:8443/o/r", "https://[::1]:8443/o/r"),
        ("https://tok@[2001:db8::1]/o/r", "https://[2001:db8::1]/o/r"),
        (
            "https://user:secret@example.invalid/o/r?ref=a@b#frag@x",
            "https://example.invalid/o/r?ref=a@b#frag@x",
        ),
        ("https://u:p@ss@example.invalid/o/r", "https://example.invalid/o/r"),
        ("https://u:p%40ss@example.invalid/o/r", "https://example.invalid/o/r"),
        ("git://u@example.invalid", "git://example.invalid"),
        ("http://u:p@example.invalid?q=1", "http://example.invalid?q=1"),
    ],
)
def test_strip_userinfo_keeps_the_rest(remote, stripped):
    assert shim.strip_userinfo(remote) == stripped


@pytest.mark.parametrize(
    "remote",
    [
        "https://Example.invalid/o/r.git/",
        "https://example.invalid/o/r?q=a@b",
        "https://example.invalid/o@r",
        "git@example.invalid:o/r.git",
        "/srv/git/r.git",
        "file:///srv/git/r.git",
    ],
)
def test_strip_userinfo_leaves_other_remotes_unchanged(remote):
    assert shim.strip_userinfo(remote) == remote


@pytest.fixture
def conn(tmp_path):
    conn = db.connect(tmp_path / "home")
    yield conn
    conn.close()


def add(conn, repo_id: str, remote: str) -> None:
    conn.execute(
        "INSERT INTO repos (repo_id, path, remote) VALUES (?, ?, ?)",
        (repo_id, f"/nowhere/{repo_id}", remote),
    )


def test_stripped_remote_resolves_to_registered_repo(conn, tmp_path):
    add(conn, "plain", "https://example.invalid/o/r.git")
    header = remote_header(tmp_path, "https://user:secret@example.invalid/o/r.git")
    assert mail.resolve_repo(conn, None, header) == "plain"


def test_scp_remote_resolves_to_registered_repo(conn, tmp_path):
    add(conn, "scp", "git@example.invalid:o/r.git")
    header = remote_header(tmp_path, "git@example.invalid:o/r.git")
    assert mail.resolve_repo(conn, None, header) == "scp"


def test_sleeping_git_gives_none_in_time(monkeypatch, tmp_path):
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    fake = fake_bin / "git"
    fake.write_text("#!/bin/sh\nexec sleep 10\n")
    fake.chmod(0o755)
    plain = tmp_path / "plain"
    plain.mkdir()
    monkeypatch.setenv("PATH", f"{fake_bin}{os.pathsep}{os.environ['PATH']}")
    start = time.monotonic()
    assert shim.git("rev-parse", "--show-toplevel", cwd=str(plain)) is None
    assert time.monotonic() - start < 2.0
    assert shim.detect_repo(str(plain)) == (None, {})


def test_repo_dir_names_the_checkout_from_another_directory(monkeypatch, tmp_path):
    path = checkout(tmp_path, "https://example.invalid/o/r.git")
    (path / "sub").mkdir()
    plain = tmp_path / "plain"
    plain.mkdir()
    monkeypatch.chdir(plain)
    assert shim.detect_process_repo() == (None, {})
    monkeypatch.setenv(shim.REPO_DIR_ENV, str(path / "sub"))
    top, headers = shim.detect_process_repo()
    assert top == shim.git("rev-parse", "--show-toplevel", cwd=str(path))
    assert headers == {
        REPO_PATH_HEADER: top,
        REPO_REMOTE_HEADER: "https://example.invalid/o/r.git",
    }


def test_empty_repo_dir_uses_the_working_directory(monkeypatch, tmp_path):
    path = checkout(tmp_path, None)
    monkeypatch.chdir(path)
    monkeypatch.setenv(shim.REPO_DIR_ENV, "")
    assert shim.detect_process_repo() == shim.detect_repo(str(path))
    assert shim.detect_process_repo()[0] is not None


@pytest.mark.parametrize("pinned", ["checkout", "./checkout", "missing", "/nowhere"])
def test_relative_or_missing_repo_dir_gives_no_repo(monkeypatch, tmp_path, pinned):
    """A relative path gives no repo even when it would name a checkout from
    the working directory, and the working directory is never used instead."""
    path = checkout(tmp_path, "https://example.invalid/o/r.git")
    monkeypatch.chdir(tmp_path)
    if pinned == "missing":
        pinned = str(tmp_path / "missing")
    monkeypatch.setenv(shim.REPO_DIR_ENV, pinned)
    assert shim.detect_process_repo() == (None, {})
    monkeypatch.chdir(path)
    assert shim.detect_process_repo() == (None, {})


def test_repo_dir_that_is_a_file_gives_no_repo(monkeypatch, tmp_path):
    path = checkout(tmp_path, None)
    (path / "file").write_text("x")
    monkeypatch.chdir(path)
    monkeypatch.setenv(shim.REPO_DIR_ENV, str(path / "file"))
    assert shim.detect_process_repo() == (None, {})
