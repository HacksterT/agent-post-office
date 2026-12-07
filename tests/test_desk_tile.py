"""The desk tile's Swift build and tests (apps/desk-tile), on macOS with swift."""

import platform
import shutil
import subprocess
from pathlib import Path

import pytest

PACKAGE = Path(__file__).resolve().parent.parent / "apps" / "desk-tile"
TIMEOUT_SECONDS = 600

pytestmark = pytest.mark.skipif(
    platform.system() != "Darwin" or shutil.which("swift") is None,
    reason="the desk tile needs macOS and swift",
)


def run_swift(*args: str) -> None:
    result = subprocess.run(
        ["swift", *args],
        check=False,
        cwd=PACKAGE,
        capture_output=True,
        text=True,
        timeout=TIMEOUT_SECONDS,
    )
    tail = "\n".join((result.stdout + result.stderr).splitlines()[-40:])
    assert result.returncode == 0, f"swift {' '.join(args)} failed:\n{tail}"


def macro_plugin_flags() -> list[str]:
    """Name the toolchain's Swift Testing macro folder to the compiler.

    The default build system sometimes leaves it out on an incremental build
    with the Command Line Tools (`plugin for module 'TestingMacros' not
    found`); naming it makes every build find it.
    """
    found = subprocess.run(
        ["xcrun", "--find", "swift"],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )
    if found.returncode != 0:
        return []
    plugins = (
        Path(found.stdout.strip()).parent.parent
        / "lib"
        / "swift"
        / "host"
        / "plugins"
        / "testing"
    )
    if not plugins.is_dir():
        return []
    return ["-Xswiftc", "-plugin-path", "-Xswiftc", str(plugins)]


def test_release_build():
    run_swift("build", "-c", "release")
    assert (PACKAGE / ".build" / "release" / "desk-tile").is_file()


def test_swift_tests():
    run_swift("test", *macro_plugin_flags())
