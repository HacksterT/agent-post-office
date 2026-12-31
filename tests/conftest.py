import os
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from postoffice import config, db, server
from tests.helpers import (
    PROXY_VARIABLES,
    ProxyListener,
    Shim,
    add_repo,
    git_init,
    proxy_listener,
    serve,
    without_box_header,
)

REPO_HEADER = "X-PostOffice-Repo-Path"


@pytest.fixture(scope="session", autouse=True)
def guard_store(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Fail any db.connect whose store resolves outside pytest's temp folder.

    It is installed for the whole session, so a test's monkeypatch.undo()
    leaves it in place. It fails before the real connect runs, so nothing
    outside the temp folder is created or opened.
    """
    base = tmp_path_factory.getbasetemp().resolve()
    original = db.connect

    def guarded(home: str | os.PathLike[str] | None = None) -> sqlite3.Connection:
        path = (Path(home) if home is not None else config.data_home()).resolve()
        if not path.is_relative_to(base):
            pytest.fail(
                f"db.connect would open {path}, outside the pytest temp folder "
                f"{base}; tests must use a temporary data home"
            )
        return original(home)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(db, "connect", guarded)
        yield


@pytest.fixture(autouse=True)
def postoffice_home(tmp_path, monkeypatch):
    """Point the data home at a temporary directory so no test touches the real one."""
    monkeypatch.setenv("POSTOFFICE_HOME", str(tmp_path))
    return tmp_path


@pytest.fixture(autouse=True)
def historical_test_boxes(request, postoffice_home):
    """Give most tests the local boxes they already address.

    A new store now seeds only `troy`. The suite still uses `claude_code` and
    `claude_desktop` as ordinary test boxes. Seed tests opt out with
    `raw_seed` so they see the real new-store contents.
    """
    if request.node.get_closest_marker("raw_seed"):
        return
    connection = db.connect()
    try:
        with connection:
            connection.execute(
                "INSERT OR IGNORE INTO boxes"
                " (box_id, display_name, notify_kind, active) VALUES"
                " ('claude_code', 'Claude Code', 'none', 1),"
                " ('claude_desktop', 'Claude Desktop', 'none', 1)"
            )
    finally:
        connection.close()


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


@pytest.fixture(autouse=True)
def no_repo_dir(monkeypatch):
    """Unset POSTOFFICE_REPO_DIR, so a shim or mail command a test runs detects
    the repo of its own working directory unless the test pins one."""
    monkeypatch.delenv("POSTOFFICE_REPO_DIR", raising=False)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def url(postoffice_home: Path) -> Iterator[str]:
    """Run create_app(home) with uvicorn on a free 127.0.0.1 port in a thread."""
    with serve(server.create_app(postoffice_home)) as base:
        yield base


@pytest.fixture
def unnamed_url(postoffice_home: Path) -> Iterator[str]:
    """Like `url`, but no response names the token's box (`X-Postoffice-Box`)."""
    with serve(without_box_header(server.create_app(postoffice_home))) as base:
        yield base


@pytest.fixture
def proxy(monkeypatch: pytest.MonkeyPatch) -> Iterator[ProxyListener]:
    """Point every proxy variable at a listener that counts connections.

    NO_PROXY and no_proxy are removed, so a client that trusts the
    environment sends its requests to the listener.
    """
    with proxy_listener() as listener:
        for name in PROXY_VARIABLES:
            monkeypatch.setenv(name, listener.url)
        for name in ("NO_PROXY", "no_proxy"):
            monkeypatch.delenv(name, raising=False)
        yield listener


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
