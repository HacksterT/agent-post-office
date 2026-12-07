"""`postoffice serve --public-host`: the tunnel's host name past the MCP SDK's Host guard."""

from pathlib import Path

import httpx
import pytest

from postoffice import cli, server
from tests.helpers import issue, serve

PUBLIC = "post.example.com"
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-11-25",
        "capabilities": {},
        "clientInfo": {"name": "test", "version": "0"},
    },
}
MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}


def tunnel_box() -> str:
    assert cli.main(["admin", "add-box", "duet", "--name", "Duet"]) == 0
    assert cli.main(["admin", "set-door", "duet", "tunnel"]) == 0
    return issue("duet")


def initialize(url: str, token: str, host: str | None) -> httpx.Response:
    headers = {"Authorization": f"Bearer {token}", **MCP_HEADERS}
    if host is not None:
        headers["Host"] = host
    return httpx.post(f"{url}/mcp", headers=headers, json=INITIALIZE, timeout=10)


def test_tunnel_listener_accepts_its_public_host(postoffice_home: Path):
    token = tunnel_box()
    app = server.create_app(postoffice_home, door="tunnel", public_host=PUBLIC)
    with serve(app) as url:
        response = initialize(url, token, PUBLIC)
        assert response.status_code == 200
        assert response.headers["x-postoffice-box"] == "duet"
        # The loopback hosts still work.
        assert initialize(url, token, None).status_code == 200


@pytest.mark.parametrize(
    "host", ["other.example.com", f"{PUBLIC}.evil.test", f"evil.{PUBLIC}"]
)
def test_tunnel_listener_refuses_any_other_host(postoffice_home: Path, host):
    token = tunnel_box()
    app = server.create_app(postoffice_home, door="tunnel", public_host=PUBLIC)
    with serve(app) as url:
        assert initialize(url, token, host).status_code == 421


def test_without_public_host_only_loopback_hosts_pass(postoffice_home: Path):
    token = tunnel_box()
    app = server.create_app(postoffice_home, door="tunnel")
    with serve(app) as url:
        assert initialize(url, token, PUBLIC).status_code == 421
        assert initialize(url, token, None).status_code == 200


def test_public_host_is_refused_on_the_internal_door(postoffice_home: Path):
    with pytest.raises(ValueError, match="only for the tunnel door"):
        server.create_app(postoffice_home, public_host=PUBLIC)


def test_serve_passes_the_public_host(monkeypatch, postoffice_home: Path):
    created = []

    def fake_create_app(home, **kwargs):
        created.append((home, kwargs))
        return "app"

    monkeypatch.setattr("postoffice.cli.server.create_app", fake_create_app)
    monkeypatch.setattr("postoffice.cli.uvicorn.run", lambda *args, **kwargs: None)
    argv = ["serve", "--door", "tunnel", "--public-host", "Post.Example.COM"]
    assert cli.main(argv) == 0
    assert created == [(postoffice_home, {"door": "tunnel", "public_host": PUBLIC})]


def test_serve_refuses_public_host_without_the_tunnel_door(
    monkeypatch, capsys, postoffice_home: Path
):
    monkeypatch.setattr(
        "postoffice.cli.server.create_app",
        lambda *args, **kwargs: pytest.fail("create_app ran"),
    )
    assert cli.main(["serve", "--public-host", PUBLIC]) == 1
    assert capsys.readouterr().err == (
        "postoffice: --public-host is only for --door tunnel\n"
    )


@pytest.mark.parametrize(
    "name",
    [
        "https://post.example.com",
        "post.example.com:443",
        "post.example.com/mcp",
        "*.example.com",
        "localhost",
        "203.0.113.7",
        "post-.example.com",
        "post..example.com",
        "",
    ],
)
def test_serve_refuses_a_malformed_public_host(capsys, name):
    with pytest.raises(SystemExit) as exited:
        cli.main(["serve", "--door", "tunnel", "--public-host", name])
    assert exited.value.code == 2
    assert "must be a host name" in capsys.readouterr().err
