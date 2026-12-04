import re

import pytest

from postoffice import cli, db
from tests.helpers import audit_entries

REFUSAL = (
    "postoffice: refusing to serve on 0.0.0.0:"
    " exposure beyond localhost belongs to Phase 2\n"
)
LINK = re.compile(
    r"Post office window: http://127\.0\.0\.1:7312/\?key=([A-Za-z0-9_-]{43})\n"
)


def missing_store(home) -> str:
    return (
        f"No post office store at {home}. "
        "Run postoffice serve or postoffice admin first.\n"
    )


def test_main_prints_usage(capsys):
    assert cli.main([]) == 0
    assert "usage" in capsys.readouterr().out


def test_shim_help_names_the_channels_flag(capsys):
    with pytest.raises(SystemExit) as exited:
        cli.main(["shim", "--help"])
    assert exited.value.code == 0
    out = capsys.readouterr().out
    assert "--dangerously-load-development-channels server:postoffice" in out
    assert "ignored with -p" in out


def test_window_refuses_the_same_hosts_as_serve(capsys, tmp_path):
    assert cli.main(["serve", "--host", "0.0.0.0"]) == 1
    serve = capsys.readouterr()
    assert cli.main(["window", "--host", "0.0.0.0"]) == 1
    window = capsys.readouterr()
    assert serve.err == window.err == REFUSAL
    assert serve.out == window.out == ""
    assert not (tmp_path / "postoffice.db").exists()


@pytest.mark.parametrize("host", ["::1", "localhost", "127.0.0.1"])
def test_window_accepts_loopback_hosts(capsys, tmp_path, host):
    assert cli.main(["window", "--host", host]) == 1
    captured = capsys.readouterr()
    assert captured.err == missing_store(tmp_path)
    assert captured.out == ""
    assert list(tmp_path.iterdir()) == []


def test_window_missing_store_creates_nothing(capsys, tmp_path, monkeypatch):
    home = tmp_path / "empty"
    home.mkdir()
    monkeypatch.setenv("POSTOFFICE_HOME", str(home))
    assert cli.main(["window"]) == 1
    captured = capsys.readouterr()
    assert captured.err == missing_store(home)
    assert captured.out == ""
    assert list(home.iterdir()) == []

    missing = tmp_path / "does-not-exist"
    monkeypatch.setenv("POSTOFFICE_HOME", str(missing))
    assert cli.main(["window"]) == 1
    captured = capsys.readouterr()
    assert captured.err == missing_store(missing)
    assert captured.out == ""
    assert not missing.exists()


def test_window_help(capsys):
    with pytest.raises(SystemExit) as exited:
        cli.main(["window", "--help"])
    assert exited.value.code == 0
    out = capsys.readouterr().out
    assert "--host" in out
    assert "--port" in out
    assert "127.0.0.1" in out
    assert "7312" in out


def test_window_launch_prints_a_fresh_key_and_one_audit_row(capsys, monkeypatch):
    db.connect().close()
    calls = []

    def fake_run(*args, **kwargs):
        calls.append((args, kwargs))

    monkeypatch.setattr("postoffice.cli.uvicorn.run", fake_run)
    keys = []
    for _ in range(2):
        assert cli.main(["window"]) == 0
        captured = capsys.readouterr()
        assert captured.err == ""
        match = LINK.fullmatch(captured.out)
        assert match is not None
        keys.append(match.group(1))
    assert keys[0] != keys[1]
    assert len(calls) == 2
    for args, kwargs in calls:
        assert kwargs == {"host": "127.0.0.1", "port": 7312}
        assert len(args) == 1
    rows = audit_entries()
    assert rows == [
        (None, "window_open", None, "port=7312"),
        (None, "window_open", None, "port=7312"),
    ]
    for key in keys:
        for row in rows:
            assert key not in "".join("" if part is None else str(part) for part in row)


def test_window_brackets_an_ipv6_host(capsys, monkeypatch):
    db.connect().close()
    monkeypatch.setattr("postoffice.cli.uvicorn.run", lambda *args, **kwargs: None)
    assert cli.main(["window", "--host", "::1"]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert re.fullmatch(
        r"Post office window: http://\[::1\]:7312/\?key=[A-Za-z0-9_-]{43}\n",
        captured.out,
    )
