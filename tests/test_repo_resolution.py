import os

import pytest

from postoffice import admin, db, mail


@pytest.fixture
def conn(tmp_path):
    conn = db.connect(tmp_path / "home")
    yield conn
    conn.close()


def add(conn, repo_id: str, path: str, remote: str | None = None) -> None:
    conn.execute(
        "INSERT INTO repos (repo_id, path, remote) VALUES (?, ?, ?)",
        (repo_id, os.path.normpath(path), remote),
    )


def test_path_matches_through_symlink(conn, tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real)
    add(conn, "via-link", str(link))
    assert mail.resolve_repo(conn, str(real), None) == "via-link"
    assert mail.resolve_repo(conn, str(link), None) == "via-link"


def test_path_matches_exactly(conn, tmp_path):
    add(conn, "demo", str(tmp_path / "demo"))
    assert mail.resolve_repo(conn, str(tmp_path / "demo"), None) == "demo"
    assert mail.resolve_repo(conn, str(tmp_path / "demo") + "/", None) == "demo"
    assert mail.resolve_repo(conn, str(tmp_path / "other"), None) is None


@pytest.mark.parametrize(
    "header",
    [
        "git@github.com:o/r.git",
        "git@github.com:o/r",
        "https://github.com/o/r",
        "https://github.com/o/r.git",
        "https://GitHub.com/o/r/",
        "  git@github.com:o/r.git  ",
    ],
)
@pytest.mark.parametrize("stored", ["https://github.com/o/r", "git@github.com:o/r.git"])
def test_ssh_https_and_dot_git_forms_match(conn, tmp_path, header, stored):
    add(conn, "demo", str(tmp_path / "demo"), stored)
    assert mail.resolve_repo(conn, None, header) == "demo"


def test_remote_owner_and_repo_must_match(conn, tmp_path):
    add(conn, "demo", str(tmp_path / "demo"), "https://github.com/o/r")
    assert mail.resolve_repo(conn, None, "git@github.com:o/other.git") is None
    assert mail.resolve_repo(conn, None, "git@gitlab.com:o/r.git") is None


def test_path_wins_over_remote(conn, tmp_path):
    add(conn, "by-path", str(tmp_path / "a"), "https://github.com/o/a")
    add(conn, "by-remote", str(tmp_path / "b"), "https://github.com/o/b")
    found = mail.resolve_repo(conn, str(tmp_path / "a"), "git@github.com:o/b.git")
    assert found == "by-path"


def test_remote_used_when_path_unmatched(conn, tmp_path):
    add(conn, "demo", str(tmp_path / "demo"), "https://github.com/o/r")
    found = mail.resolve_repo(conn, str(tmp_path / "elsewhere"), "git@github.com:o/r")
    assert found == "demo"


def test_ambiguous_remote_gives_none(conn, tmp_path):
    add(conn, "one", str(tmp_path / "one"), "https://github.com/o/r")
    add(conn, "two", str(tmp_path / "two"), "git@github.com:o/r.git")
    assert mail.resolve_repo(conn, None, "https://github.com/o/r") is None
    assert mail.resolve_repo(conn, str(tmp_path / "one"), None) == "one"


def test_no_match_gives_none(conn, tmp_path):
    add(conn, "demo", str(tmp_path / "demo"), "https://github.com/o/r")
    assert mail.resolve_repo(conn, None, None) is None
    assert mail.resolve_repo(conn, "", "") is None
    assert mail.resolve_repo(conn, str(tmp_path / "nope"), None) is None
    assert mail.resolve_repo(conn, None, "https://github.com/x/y") is None


def test_relative_or_invalid_path_never_matches(conn, tmp_path, monkeypatch):
    add(conn, "demo", str(tmp_path / "demo"))
    monkeypatch.chdir(tmp_path)
    assert mail.resolve_repo(conn, "demo", None) is None
    assert mail.resolve_repo(conn, str(tmp_path / "demo") + "\0", None) is None


def test_inactive_repo_never_resolves_until_reactivated(conn, tmp_path):
    path = str(tmp_path / "demo")
    add(conn, "demo", path, "https://github.com/o/r")
    admin.deactivate_repo(conn, "demo")
    assert mail.resolve_repo(conn, path, None) is None
    assert mail.resolve_repo(conn, None, "git@github.com:o/r.git") is None
    assert mail.resolve_repo(conn, path, "git@github.com:o/r.git") is None
    admin.reactivate_repo(conn, "demo")
    assert mail.resolve_repo(conn, path, None) == "demo"
    assert mail.resolve_repo(conn, None, "git@github.com:o/r.git") == "demo"


def test_inactive_repo_is_dropped_before_matching(conn, tmp_path):
    add(conn, "old", str(tmp_path / "a"), "https://github.com/o/a")
    add(conn, "new", str(tmp_path / "b"), "https://github.com/o/a")
    admin.deactivate_repo(conn, "old")
    assert mail.resolve_repo(conn, None, "https://github.com/o/a") == "new"
    found = mail.resolve_repo(conn, str(tmp_path / "a"), "https://github.com/o/a")
    assert found == "new"
