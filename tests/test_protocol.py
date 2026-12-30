"""The protocol version `whoami` reports, on both doors and through `postoffice mail`."""

from pathlib import Path

import pytest

from postoffice import cli, server
from tests.helpers import call, issue, mcp_session, serve

WHOAMI_KEYS = ["box_id", "current_repo", "repo_path", "protocol"]


def test_the_protocol_version_is_pinned():
    """Pins the tool surface's version, which agents' skills compare with.

    Changing the tool surface (a tool added or removed, a tool argument or
    result key added, removed or changed in meaning, or a refusal text agents
    match on) means raising server.PROTOCOL_VERSION by one and updating this
    test, so the bump can't be forgotten silently.
    """
    assert server.PROTOCOL_VERSION == 1
    assert type(server.PROTOCOL_VERSION) is int
    assert list(server.WhoAmI.__annotations__) == WHOAMI_KEYS


@pytest.mark.anyio
async def test_whoami_reports_the_protocol_on_both_doors(postoffice_home: Path):
    assert cli.main(["admin", "add-box", "duet", "--name", "Duet"]) == 0
    assert cli.main(["admin", "set-door", "duet", "tunnel"]) == 0
    with (
        serve(server.create_app(postoffice_home)) as internal,
        serve(server.create_app(postoffice_home, door="tunnel")) as tunnel,
    ):
        for url, box in ((internal, "claude_code"), (tunnel, "duet")):
            async with mcp_session(url, issue(box)) as (session, _):
                found = await call(session, "whoami")
            assert list(found) == WHOAMI_KEYS
            assert found == {
                "box_id": box,
                "current_repo": None,
                "repo_path": None,
                "protocol": server.PROTOCOL_VERSION,
            }
