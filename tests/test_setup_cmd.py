"""`postoffice setup claude-code` refuses: Claude Code is retired."""

import os
import subprocess

from tests.helpers import POSTOFFICE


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


def test_setup_claude_code_is_retired(tmp_path):
    finished = run(tmp_path, "setup", "claude-code")
    assert finished.returncode == 1
    assert finished.stdout == ""
    assert "Claude Code is retired" in finished.stderr
    assert "claude mcp add" not in finished.stderr
    assert "issue-token claude_code" not in finished.stderr


def test_help_lists_hook_and_setup(tmp_path):
    finished = run(tmp_path, "--help")
    assert finished.returncode == 0
    assert (
        "{admin,serve,window,glance,home,shim,hook,setup,mail,postmaster,relay}"
        in finished.stdout
    )
    assert "hook " in finished.stdout and "setup " in finished.stdout
