"""`postoffice setup claude-code` prints the wiring and writes nothing."""

import json
import os
import subprocess

from tests.helpers import POSTOFFICE

TOKEN_COMMAND = (
    "postoffice admin issue-token claude_code --keychain --env-file <checkout>/.env"
)
MCP_COMMAND = "claude mcp add --scope user postoffice -- postoffice shim"
HOOK_SETTINGS = {
    "hooks": {
        "SessionStart": [
            {"hooks": [{"type": "command", "command": "postoffice hook session-start"}]}
        ]
    }
}
ALIAS = (
    "alias claude-po='claude --dangerously-load-development-channels server:postoffice'"
)


def run(tmp_path, *args: str) -> subprocess.CompletedProcess[str]:
    home = tmp_path / "home"
    home.mkdir()
    env = {**os.environ, "HOME": str(home), "POSTOFFICE_HOME": str(tmp_path / "po")}
    finished = subprocess.run(
        [POSTOFFICE, *args],
        cwd=home,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert list(home.iterdir()) == []
    assert not (tmp_path / "po").exists()
    return finished


def settings_block(lines: list[str]) -> tuple[int, object]:
    """Return the index and parsed value of the block from `{` to `}`."""
    start = lines.index("{")
    end = lines.index("}", start)
    return start, json.loads("\n".join(lines[start : end + 1]))


def test_prints_the_four_items_in_order(tmp_path):
    finished = run(tmp_path, "setup", "claude-code")
    assert finished.returncode == 0
    assert finished.stderr == ""
    lines = finished.stdout.splitlines()
    token_at = lines.index(TOKEN_COMMAND)
    mcp_at = lines.index(MCP_COMMAND)
    settings_at, settings = settings_block(lines)
    alias_at = lines.index(ALIAS)
    assert token_at < mcp_at < settings_at < alias_at
    assert settings == HOOK_SETTINGS
    for at in (token_at, mcp_at, settings_at, alias_at):
        assert lines[at - 1] == ""
        assert lines[at - 2].strip()


def test_help_lists_hook_and_setup(tmp_path):
    finished = run(tmp_path, "--help")
    assert finished.returncode == 0
    assert (
        "{admin,serve,window,glance,home,shim,hook,setup,mail,postmaster,relay}"
        in finished.stdout
    )
    assert "hook " in finished.stdout and "setup " in finished.stdout
