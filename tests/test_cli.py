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


def refused_server(host: str) -> str:
    return (
        f"postoffice: refusing to send through {host}:"
        " the window sends only to a post office server on this machine"
        " (127.0.0.1, ::1 or localhost)\n"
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


@pytest.mark.raw_seed
def test_window_refuses_the_same_hosts_as_serve(capsys, tmp_path):
    assert cli.main(["serve", "--host", "0.0.0.0"]) == 1
    serve = capsys.readouterr()
    assert cli.main(["window", "--host", "0.0.0.0"]) == 1
    window = capsys.readouterr()
    assert serve.err == window.err == REFUSAL
    assert serve.out == window.out == ""
    assert not (tmp_path / "postoffice.db").exists()


@pytest.mark.raw_seed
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
        assert kwargs == {"host": "127.0.0.1", "port": 7312, "access_log": False}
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


@pytest.mark.parametrize(
    ("argv", "env", "expected"),
    [
        (
            ["--server", "http://127.0.0.1:9001/mcp"],
            "http://127.0.0.1:9002/mcp",
            "http://127.0.0.1:9001/mcp",
        ),
        ([], "http://127.0.0.1:9002/mcp", "http://127.0.0.1:9002/mcp"),
        ([], None, "http://127.0.0.1:7311/mcp"),
    ],
    ids=["flag", "env", "default"],
)
def test_window_server_url(capsys, monkeypatch, argv, env, expected):
    db.connect().close()
    if env is None:
        monkeypatch.delenv("POSTOFFICE_URL", raising=False)
    else:
        monkeypatch.setenv("POSTOFFICE_URL", env)
    built = []

    def fake_build(*args, **kwargs):
        built.append((args, kwargs))
        return "app"

    monkeypatch.setattr("postoffice.cli.window.build_window_app", fake_build)
    monkeypatch.setattr("postoffice.cli.uvicorn.run", lambda *args, **kwargs: None)
    assert cli.main(["window", *argv]) == 0
    capsys.readouterr()
    [(args, kwargs)] = built
    assert len(args) == 3
    assert kwargs == {"server_url": expected}


def test_window_help_names_the_server(capsys):
    with pytest.raises(SystemExit):
        cli.main(["window", "--help"])
    out = capsys.readouterr().out
    assert "--server URL" in out
    assert "$POSTOFFICE_URL" in out


def record_window_start(monkeypatch) -> list[str]:
    started = []

    def fake_build(*args, **kwargs):
        started.append(kwargs["server_url"])
        return "app"

    def fake_run(*args, **kwargs):
        started.append("run")

    monkeypatch.setattr("postoffice.cli.window.build_window_app", fake_build)
    monkeypatch.setattr("postoffice.cli.uvicorn.run", fake_run)
    return started


@pytest.mark.parametrize(
    ("argv", "env"),
    [
        (["--server", "http://192.0.2.10:7311/mcp"], "http://127.0.0.1:7311/mcp"),
        ([], "http://192.0.2.10:7311/mcp"),
    ],
    ids=["flag", "env"],
)
def test_window_refuses_a_remote_server(capsys, monkeypatch, argv, env):
    db.connect().close()
    monkeypatch.setenv("POSTOFFICE_URL", env)
    started = record_window_start(monkeypatch)
    assert cli.main(["window", *argv]) == 1
    captured = capsys.readouterr()
    assert captured.err == refused_server("192.0.2.10")
    assert captured.out == ""
    assert started == []
    assert audit_entries() == []


@pytest.mark.parametrize(
    ("url", "host"),
    [
        ("http://localhost@192.0.2.10/mcp", "192.0.2.10"),
        ("http://127.0.0.1:x@192.0.2.10:7311/mcp", "192.0.2.10"),
        ("http://127.0.0.1.example.com/mcp", "127.0.0.1.example.com"),
        ("http://localhost.example.com:7311/mcp", "localhost.example.com"),
        ("http://[::2]:7311/mcp", "::2"),
        ("127.0.0.1:7311/mcp", "<no host>"),
        ("http:///mcp", "<no host>"),
        ("http://[::1", "<no host>"),
    ],
    ids=[
        "userinfo",
        "userinfo-with-password",
        "suffix-domain",
        "localhost-suffix",
        "other-ipv6",
        "no-scheme",
        "empty-host",
        "unparsable",
    ],
)
def test_window_refuses_a_non_loopback_server_host(capsys, monkeypatch, url, host):
    db.connect().close()
    monkeypatch.delenv("POSTOFFICE_URL", raising=False)
    started = record_window_start(monkeypatch)
    assert cli.main(["window", "--server", url]) == 1
    captured = capsys.readouterr()
    assert captured.err == refused_server(host)
    assert captured.out == ""
    assert started == []
    assert audit_entries() == []


def test_window_refused_server_leaves_no_store(capsys, tmp_path, monkeypatch):
    home = tmp_path / "empty"
    home.mkdir()
    monkeypatch.setenv("POSTOFFICE_HOME", str(home))
    started = record_window_start(monkeypatch)
    assert cli.main(["window", "--server", "http://192.0.2.10:7311/mcp"]) == 1
    captured = capsys.readouterr()
    assert captured.err == refused_server("192.0.2.10")
    assert captured.out == ""
    assert list(home.iterdir()) == []

    missing = tmp_path / "does-not-exist"
    monkeypatch.setenv("POSTOFFICE_HOME", str(missing))
    monkeypatch.setenv("POSTOFFICE_URL", "http://192.0.2.10:7311/mcp")
    assert cli.main(["window"]) == 1
    captured = capsys.readouterr()
    assert captured.err == refused_server("192.0.2.10")
    assert captured.out == ""
    assert not missing.exists()
    assert started == []


@pytest.mark.parametrize(
    ("argv", "env", "expected"),
    [
        (["--server", "http://127.0.0.1:9001/mcp"], None, "http://127.0.0.1:9001/mcp"),
        (["--server", "http://localhost:9001/mcp"], None, "http://localhost:9001/mcp"),
        (["--server", "http://[::1]:9001/mcp"], None, "http://[::1]:9001/mcp"),
        (["--server", "https://LOCALHOST/mcp"], None, "https://LOCALHOST/mcp"),
        ([], "http://[::1]:9002/mcp", "http://[::1]:9002/mcp"),
    ],
    ids=["ipv4", "localhost", "ipv6", "https-uppercase", "env"],
)
def test_window_accepts_a_loopback_server(capsys, monkeypatch, argv, env, expected):
    db.connect().close()
    if env is None:
        monkeypatch.delenv("POSTOFFICE_URL", raising=False)
    else:
        monkeypatch.setenv("POSTOFFICE_URL", env)
    started = record_window_start(monkeypatch)
    assert cli.main(["window", *argv]) == 0
    captured = capsys.readouterr()
    assert captured.err == ""
    assert LINK.fullmatch(captured.out)
    assert started == [expected, "run"]
    assert audit_entries() == [(None, "window_open", None, "port=7312")]


def test_serve_door_option():
    parser = cli.build_parser()
    assert parser.parse_args(["serve", "--door", "tunnel"]).door == "tunnel"
    assert parser.parse_args(["serve"]).door == "internal"


def test_serve_refuses_an_unknown_door(capsys):
    with pytest.raises(SystemExit) as exited:
        cli.main(["serve", "--door", "other"])
    assert exited.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("argv", "door"), [([], "internal"), (["--door", "tunnel"], "tunnel")]
)
def test_serve_passes_the_door_to_create_app(monkeypatch, postoffice_home, argv, door):
    created = []
    ran = []

    def fake_create_app(home, **kwargs):
        created.append((home, kwargs))
        return "app"

    monkeypatch.setattr("postoffice.cli.server.create_app", fake_create_app)
    monkeypatch.setattr(
        "postoffice.cli.uvicorn.run", lambda *args, **kwargs: ran.append((args, kwargs))
    )
    assert cli.main(["serve", "--port", "6101", *argv]) == 0
    assert created == [(postoffice_home, {"door": door, "public_host": None})]
    assert ran == [(("app",), {"host": "127.0.0.1", "port": 6101})]
