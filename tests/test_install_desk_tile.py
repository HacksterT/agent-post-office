"""scripts/install-desk-tile.sh: its syntax everywhere, and a stubbed install on macOS."""

import os
import platform
import plistlib
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "install-desk-tile.sh"
LABEL = "postoffice-desk-tile"

SWIFT_STUB = """#!/bin/sh
for arg in "$@"; do
    if [ "$arg" = --show-bin-path ]; then
        echo "$DESK_TILE_TEST_BIN"
        exit 0
    fi
done
exit 0
"""

LAUNCHCTL_STUB = """#!/bin/sh
echo "$*" >> "$DESK_TILE_TEST_CALLS"
[ "$1" = print ] && exit 113
exit 0
"""


def write_executable(path: Path, text: str) -> None:
    path.write_text(text)
    path.chmod(0o755)


def test_the_script_is_valid_shell():
    if shutil.which("shellcheck") is not None:
        command = ["shellcheck", str(SCRIPT)]
    else:
        command = ["bash", "-n", str(SCRIPT)]
    result = subprocess.run(command, check=False, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert os.access(SCRIPT, os.X_OK)


@pytest.mark.skipif(platform.system() != "Darwin", reason="the install needs macOS")
def test_installing_twice_gives_the_same_app_and_one_agent(tmp_path, user_home):
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    write_executable(stubs / "swift", SWIFT_STUB)
    write_executable(stubs / "launchctl", LAUNCHCTL_STUB)
    bin_folder = tmp_path / "bin"
    bin_folder.mkdir()
    write_executable(bin_folder / "desk-tile", "#!/bin/sh\nexit 0\n")
    calls = tmp_path / "calls"
    env = {
        "HOME": str(user_home),
        "PATH": f"{stubs}:/usr/bin:/bin:/usr/sbin:/sbin",
        "DESK_TILE_TEST_BIN": str(bin_folder),
        "DESK_TILE_TEST_CALLS": str(calls),
    }

    snapshots = []
    for _ in range(2):
        result = subprocess.run(
            [str(SCRIPT)],
            check=False,
            capture_output=True,
            text=True,
            env=env,
            cwd=tmp_path,
            timeout=60,
        )
        assert result.returncode == 0, result.stdout + result.stderr
        assert result.stdout.strip().splitlines() == [
            f"Desk tile installed: {user_home}/Applications/Desk Tile.app, loaded as {LABEL}"
        ]
        snapshots.append(
            sorted(
                (str(path.relative_to(user_home)), path.read_bytes())
                for path in user_home.rglob("*")
                if path.is_file()
            )
        )
    assert snapshots[0] == snapshots[1]

    app = user_home / "Applications" / "Desk Tile.app"
    executable = app / "Contents" / "MacOS" / "desk-tile"
    assert executable.read_bytes() == b"#!/bin/sh\nexit 0\n"
    assert os.access(executable, os.X_OK)
    info_path = app / "Contents" / "Info.plist"
    info = plistlib.loads(info_path.read_bytes())
    assert info == {
        "CFBundleExecutable": "desk-tile",
        "CFBundleIdentifier": "postoffice.desk-tile.app",
        "CFBundleName": "Desk Tile",
        "CFBundlePackageType": "APPL",
        "LSUIElement": True,
    }

    agent_path = user_home / "Library" / "LaunchAgents" / f"{LABEL}.plist"
    agent = plistlib.loads(agent_path.read_bytes())
    log = f"{user_home}/Library/Logs/{LABEL}.log"
    assert agent == {
        "Label": LABEL,
        "ProgramArguments": [str(executable)],
        "RunAtLoad": True,
        "KeepAlive": True,
        "StandardOutPath": log,
        "StandardErrorPath": log,
    }
    assert (user_home / "Library" / "Logs").is_dir()

    lint = subprocess.run(
        ["plutil", "-lint", str(info_path), str(agent_path)],
        check=False,
        capture_output=True,
        text=True,
    )
    assert lint.returncode == 0, lint.stdout + lint.stderr

    domain = f"gui/{os.getuid()}"
    recorded = calls.read_text().splitlines()
    loads = [call for call in recorded if call.split()[0] in ("bootout", "bootstrap")]
    one_install = [f"bootout {domain}/{LABEL}", f"bootstrap {domain} {agent_path}"]
    assert loads == one_install * 2
    assert {call.split()[0] for call in recorded} == {"bootout", "print", "bootstrap"}
