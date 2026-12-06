import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from postoffice import db, server
from tests.helpers import Shim, add_repo, git_init, serve

REPO_HEADER = "X-PostOffice-Repo-Path"


@pytest.fixture(autouse=True)
def postoffice_home(tmp_path, monkeypatch):
    """Point the data home at a temporary directory so no test touches the real one."""
    monkeypatch.setenv("POSTOFFICE_HOME", str(tmp_path))
    return tmp_path


@pytest.fixture(autouse=True)
def user_home(tmp_path_factory, monkeypatch):
    """Point HOME at an empty temporary directory, away from the real token files.

    It is outside tmp_path, which some tests require to stay empty. The shim
    and hook subprocesses inherit it.
    """
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("HOME", str(home))
    return home


@pytest.fixture(autouse=True)
def postmaster_off(monkeypatch):
    """Turn the postmaster off and unset the alert command.

    No server a test runs then calls a real model or the owner's alert command.
    """
    monkeypatch.delenv("POSTOFFICE_POSTMASTER_URL", raising=False)
    monkeypatch.delenv("POSTOFFICE_POSTMASTER_MODEL", raising=False)
    monkeypatch.delenv("POSTOFFICE_ALERT_COMMAND", raising=False)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def url(postoffice_home: Path) -> Iterator[str]:
    """Run create_app(home) with uvicorn on a free 127.0.0.1 port in a thread."""
    with serve(server.create_app(postoffice_home)) as base:
        yield base


@pytest.fixture
def conn() -> Iterator[sqlite3.Connection]:
    """Open the store with repo-a and repo-b registered, for direct `mail` tests."""
    connection = db.connect()
    with connection:
        for repo_id in ("repo-a", "repo-b"):
            connection.execute(
                "INSERT INTO repos (repo_id, path) VALUES (?, ?)",
                (repo_id, f"/checkouts/{repo_id}"),
            )
    try:
        yield connection
    finally:
        connection.close()


@pytest.fixture
def repos(tmp_path: Path) -> dict[str, dict[str, str]]:
    """Register repo-a and repo-b; return the session headers selecting each."""
    headers = {}
    for repo_id in ("repo-b", "repo-a"):
        checkout = tmp_path / "checkouts" / repo_id
        checkout.mkdir(parents=True)
        add_repo(repo_id, checkout)
        headers[repo_id] = {REPO_HEADER: str(checkout)}
    return headers


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make db.utc_now return a new, later (and sortable) time on every call."""
    ticks = iter(range(1, 100000))
    monkeypatch.setattr(
        db, "utc_now", lambda: f"2026-12-04T00:00:00.{next(ticks):06d}Z"
    )


@pytest.fixture
def shim(tmp_path: Path) -> Iterator[Shim]:
    with open(tmp_path / "shim-stderr.log", "w+") as log:
        runner = Shim(tmp_path, log)
        yield runner
        log.flush()
        log.seek(0)
        stderr = log.read()
    for secret in runner.secrets:
        assert secret not in stderr
    assert not runner.home.exists()


@pytest.fixture
def repo_a(tmp_path: Path) -> Path:
    """A git checkout registered as repo-a, with repo-b registered beside it."""
    checkout = git_init(tmp_path / "checkouts" / "repo-a")
    (checkout / "docs").mkdir()
    add_repo("repo-a", checkout)
    add_repo("repo-b", git_init(tmp_path / "checkouts" / "repo-b"))
    return checkout


@pytest.fixture
def plain_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "plain"
    directory.mkdir()
    return directory
