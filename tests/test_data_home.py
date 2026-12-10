"""The checkout's data home: `postoffice home`, the stranded-store refusal, the
ignore and deny rules, and the window scripts that ask `postoffice home`."""

import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest
import uvicorn

from postoffice import cli, config, db, server
from tests.helpers import free_port

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = REPO / "scripts"


def files_in(folder: Path) -> list[Path]:
    return sorted(folder.rglob("*")) if folder.exists() else []


@pytest.fixture
def checkout(tmp_path, monkeypatch):
    """A checkout root inside tmp_path, with POSTOFFICE_HOME unset."""
    root = tmp_path / "checkout"
    root.mkdir()
    monkeypatch.delenv("POSTOFFICE_HOME")
    monkeypatch.setattr(config, "checkout_root", lambda package_dir: root)
    return root


@pytest.fixture
def legacy(user_home):
    """`$HOME/PostOffice` holding a store."""
    folder = user_home / "PostOffice"
    folder.mkdir()
    (folder / "postoffice.db").write_bytes(b"")
    return folder


def stranded_text(legacy: Path, new: Path) -> str:
    return (
        f"postoffice: the store is still in {legacy}, but the data home is now"
        f" {new}: move it as docs/setup.md describes,"
        f" or set POSTOFFICE_HOME={legacy}\n"
    )


def test_home_prints_the_data_home(tmp_path, capsys):
    assert cli.main(["home"]) == 0
    assert capsys.readouterr() == (f"{tmp_path}\n", "")


def test_home_in_a_checkout_prints_its_data_folder_and_creates_nothing(
    checkout, capsys
):
    assert cli.main(["home"]) == 0
    assert capsys.readouterr() == (f"{checkout / 'data'}\n", "")
    assert files_in(checkout) == []


def test_home_outside_a_checkout_prints_home_postoffice(monkeypatch, capsys):
    monkeypatch.delenv("POSTOFFICE_HOME")
    monkeypatch.setattr(config, "checkout_root", lambda package_dir: None)
    assert cli.main(["home"]) == 0
    assert capsys.readouterr() == (f"{Path.home() / 'PostOffice'}\n", "")
    assert not (Path.home() / "PostOffice").exists()


def test_home_takes_no_arguments(capsys):
    with pytest.raises(SystemExit) as exited:
        cli.main(["home", "extra"])
    assert exited.value.code == 2


# The stranded store: POSTOFFICE_HOME unset, the checkout's data/ without a
# store, and the live store still in ~/PostOffice.


def refuse(*args, **kwargs):
    raise AssertionError("the stranded refusal must come first")


@pytest.mark.parametrize(
    "argv",
    [
        ["admin", "tokens"],
        ["glance"],
        ["window"],
        ["serve"],
        ["postmaster", "log"],
    ],
)
def test_a_stranded_store_is_refused_and_nothing_is_created(
    checkout, legacy, monkeypatch, capsys, argv
):
    monkeypatch.delenv("POSTOFFICE_URL", raising=False)
    monkeypatch.setattr(server, "create_app", refuse)
    monkeypatch.setattr(uvicorn, "run", refuse)
    assert cli.main(argv) == 1
    assert capsys.readouterr() == ("", stranded_text(legacy, checkout / "data"))
    assert files_in(checkout) == []
    assert files_in(legacy) == [legacy / "postoffice.db"]
    assert (legacy / "postoffice.db").read_bytes() == b""


def test_home_is_not_refused_for_a_stranded_store(checkout, legacy, capsys):
    assert cli.main(["home"]) == 0
    assert capsys.readouterr() == (f"{checkout / 'data'}\n", "")
    assert files_in(checkout) == []


def test_store_home_raises_for_a_stranded_store(checkout, legacy):
    with pytest.raises(config.StrandedStore):
        config.store_home()
    with pytest.raises(config.StrandedStore):
        db.connect()
    assert files_in(checkout) == []


def test_no_refusal_when_postoffice_home_is_set(
    checkout, legacy, tmp_path, monkeypatch, capsys
):
    home = tmp_path / "chosen"
    monkeypatch.setenv("POSTOFFICE_HOME", str(home))
    assert config.store_home() == home
    assert cli.main(["admin", "tokens"]) == 0
    assert (home / "postoffice.db").is_file()
    assert files_in(checkout) == []


def test_no_refusal_when_the_checkout_has_a_store(checkout, legacy, capsys):
    db.connect(checkout / "data").close()
    assert config.store_home() == checkout / "data"
    assert cli.main(["admin", "tokens"]) == 0
    assert capsys.readouterr().err == ""


def test_no_refusal_without_a_store_in_home_postoffice(checkout, user_home, capsys):
    (user_home / "PostOffice").mkdir()
    assert config.store_home() == checkout / "data"
    assert cli.main(["admin", "tokens"]) == 0
    assert (checkout / "data" / "postoffice.db").is_file()
    assert files_in(user_home / "PostOffice") == []


def test_no_refusal_outside_a_checkout(legacy, monkeypatch):
    monkeypatch.delenv("POSTOFFICE_HOME")
    monkeypatch.setattr(config, "checkout_root", lambda package_dir: None)
    assert config.store_home() == legacy


# Ignore and deny rules.


@pytest.mark.parametrize(
    "path", ["data/", "data/postoffice.db", "data/blobs/x", "data/postal-rules.md"]
)
def test_the_data_folder_is_git_ignored(path):
    result = subprocess.run(
        ["git", "check-ignore", "-q", path], cwd=REPO, check=False, timeout=30
    )
    assert result.returncode == 0


def test_nothing_in_the_data_folder_is_tracked():
    result = subprocess.run(
        ["git", "ls-files", "--", "data"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert result.stdout == ""


def test_agents_may_reach_the_data_folder_but_never_env():
    settings = json.loads((REPO / ".claude" / "settings.json").read_text())
    deny = settings["permissions"]["deny"]
    assert not [rule for rule in deny if "data/" in rule]
    for rule in ("Read(**/.env)", "Edit(**/.env)", "Write(**/.env)"):
        assert rule in deny


# The window scripts ask `postoffice home` for the data home.

STUB = """#!/bin/sh
printf '%s\\n' "$*" >> "$STUB_CALLS"
[ "$1" = home ] && [ $# -eq 1 ] || exit 3
[ -n "$STUB_FAIL" ] && exit 1
printf '%s\\n' "$STUB_HOME"
"""


# The stub `open` records its arguments and starts nothing.
OPEN_STUB = """#!/bin/sh
printf '%s\\n' "$*" >> "$OPEN_CALLS"
"""


@pytest.fixture
def stub_env(tmp_path, user_home):
    """An environment whose PATH starts with a stub `postoffice` and `open`,
    each recording its arguments outside the data home and `HOME`."""
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for name, text in (("postoffice", STUB), ("open", OPEN_STUB)):
        stub = stubs / name
        stub.write_text(text)
        stub.chmod(0o755)
    return {
        "HOME": str(user_home),
        "PATH": f"{stubs}:/usr/bin:/bin:/usr/sbin:/sbin",
        "POSTOFFICE_WINDOW_PORT": str(free_port()),
        "POSTOFFICE_URL": f"http://127.0.0.1:{free_port()}/mcp",
        "STUB_CALLS": str(stubs / "postoffice.calls"),
        "OPEN_CALLS": str(stubs / "open.calls"),
    }


def calls(path: str) -> list[str]:
    calls_file = Path(path)
    return calls_file.read_text().splitlines() if calls_file.exists() else []


def tile_path(user_home: Path) -> Path:
    return (
        user_home
        / "Applications"
        / "Desk Tile.app"
        / "Contents"
        / "MacOS"
        / "desk-tile"
    )


def install_tile(user_home: Path, text: str) -> Path:
    """Puts an executable script at the installed tile's path."""
    tile = tile_path(user_home)
    tile.parent.mkdir(parents=True)
    tile.write_text(text)
    tile.chmod(0o755)
    return tile


def start_stand_in(tile: Path, ready: Path) -> subprocess.Popen[bytes]:
    """Runs the stand-in tile and waits until its traps are set."""
    process = subprocess.Popen([str(tile)])
    deadline = time.monotonic() + 10
    while not ready.exists():
        assert process.poll() is None
        assert time.monotonic() < deadline
        time.sleep(0.05)
    return process


def wait_for(path: Path) -> bool:
    deadline = time.monotonic() + 10
    while not path.exists():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.05)
    return True


def store_home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    (home / "postoffice.db").write_bytes(b"")
    return home


def run_script(name: str, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(SCRIPTS / name)],
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


@pytest.mark.parametrize(
    "name", ["window-start.sh", "window-stop.sh", "postoffice-home.sh"]
)
def test_the_scripts_are_valid_shell(name):
    if shutil.which("shellcheck") is not None:
        command = ["shellcheck", "-x", str(SCRIPTS / name)]
    else:
        command = ["bash", "-n", str(SCRIPTS / name)]
    result = subprocess.run(
        command, cwd=REPO, check=False, capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("name", ["window-start.sh", "window-stop.sh"])
def test_the_scripts_name_no_fixed_data_home(name):
    text = (SCRIPTS / name).read_text()
    assert "PostOffice" not in text
    assert "postoffice-home.sh" in text
    assert 'DATA_HOME="$("${PO[@]}" home' in text


def test_window_start_names_the_empty_data_home(tmp_path, user_home, stub_env):
    home = tmp_path / "empty home"
    home.mkdir()
    result = run_script("window-start.sh", {**stub_env, "STUB_HOME": str(home)})
    assert result.returncode == 1
    assert f"No post office store at {home}." in result.stdout
    assert files_in(home) == []
    assert files_in(user_home) == []


def test_window_stop_stops_the_window_in_the_data_home(tmp_path, stub_env):
    home = tmp_path / "home"
    home.mkdir()
    window = subprocess.Popen(["sleep", "30"])
    try:
        (home / "window.pid").write_text(f"{window.pid}\n")
        result = run_script("window-stop.sh", {**stub_env, "STUB_HOME": str(home)})
        assert result.returncode == 0, result.stdout + result.stderr
        assert window.wait(timeout=10) != 0
        assert not (home / "window.pid").exists()
        assert "Post office window stopped." in result.stdout
    finally:
        window.kill()
        window.wait()


@pytest.mark.parametrize("name", ["window-start.sh", "window-stop.sh"])
def test_the_scripts_stop_when_postoffice_home_fails(user_home, stub_env, name):
    result = run_script(name, {**stub_env, "STUB_FAIL": "1"})
    assert result.returncode == 1
    assert result.stdout.count("\n") == 1
    assert "Cannot find the data home" in result.stdout
    assert files_in(user_home) == []


def test_window_start_refuses_without_the_desk_tile(tmp_path, user_home, stub_env):
    home = store_home(tmp_path)
    result = run_script("window-start.sh", {**stub_env, "STUB_HOME": str(home)})
    assert result.returncode == 1
    app = user_home / "Applications" / "Desk Tile.app"
    refusal = (
        f"❌ Desk Tile is not installed at {app}. "
        "Run scripts/install-desk-tile.sh first."
    )
    assert result.stdout.splitlines() == [refusal]
    assert calls(stub_env["OPEN_CALLS"]) == []
    assert calls(stub_env["STUB_CALLS"]) == ["home"]
    assert files_in(home) == [home / "postoffice.db"]
    assert files_in(user_home) == []


def test_window_start_launches_the_desk_tile_to_open_the_window(
    tmp_path, user_home, stub_env
):
    home = store_home(tmp_path)
    install_tile(user_home, "#!/bin/sh\nexit 0\n")
    result = run_script("window-start.sh", {**stub_env, "STUB_HOME": str(home)})
    assert result.returncode == 0, result.stdout + result.stderr
    app = user_home / "Applications" / "Desk Tile.app"
    assert calls(stub_env["OPEN_CALLS"]) == [f"{app} --args --open-window"]
    assert set(calls(stub_env["STUB_CALLS"])) == {"home"}
    assert files_in(home) == [home / "postoffice.db"]
    assert (
        "✅ Desk tile started: it opens the window in your browser once it is serving."
        in result.stdout
    )
    assert result.stdout.splitlines()[-1] == "   Stop it with scripts/window-stop.sh."


def test_window_start_asks_a_running_desk_tile_to_open_the_window(
    tmp_path, user_home, stub_env
):
    home = store_home(tmp_path)
    ready = tmp_path / "ready"
    usr1 = tmp_path / "usr1"
    tile = install_tile(
        user_home,
        f"""#!/bin/sh
trap 'echo usr1 >> "{usr1}"' USR1
trap 'exit 0' TERM
: > "{ready}"
while :; do sleep 0.1; done
""",
    )
    process = start_stand_in(tile, ready)
    try:
        result = run_script("window-start.sh", {**stub_env, "STUB_HOME": str(home)})
        assert result.returncode == 0, result.stdout + result.stderr
        assert wait_for(usr1)
        assert process.poll() is None
        assert calls(stub_env["OPEN_CALLS"]) == []
        assert (
            "✅ Desk tile is running: it opens the window in your browser."
            in result.stdout
        )
        assert files_in(home) == [home / "postoffice.db"]
    finally:
        process.kill()
        process.wait()


def test_window_stop_quits_a_running_desk_tile(tmp_path, user_home, stub_env):
    home = tmp_path / "home"
    home.mkdir()
    ready = tmp_path / "ready"
    tile = install_tile(
        user_home,
        f"""#!/bin/sh
trap 'exit 0' TERM
: > "{ready}"
while :; do sleep 0.1; done
""",
    )
    process = start_stand_in(tile, ready)
    try:
        result = run_script("window-stop.sh", {**stub_env, "STUB_HOME": str(home)})
        assert result.returncode == 0, result.stdout + result.stderr
        assert process.wait(timeout=10) == 0
        assert "✅ Desk tile and its window stopped." in result.stdout
    finally:
        process.kill()
        process.wait()


def test_the_window_scripts_find_the_tile_only_by_its_installed_path():
    for name in ("window-start.sh", "window-stop.sh"):
        text = (SCRIPTS / name).read_text()
        assert '"$HOME/Applications/Desk Tile.app' in text
        assert "/Contents/MacOS/desk-tile" in text
        assert "pgrep" not in text
        assert "pkill" not in text
        assert "killall" not in text


def test_window_start_runs_no_window_of_its_own():
    text = (SCRIPTS / "window-start.sh").read_text()
    for gone in ("postoffice window", "window.pid", "mktemp", "?key"):
        assert gone not in text
    assert "--open-window" in text
    assert "USR1" in text


LISTENER = """import os, socket, sys, time
server = socket.socket()
server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
server.bind(("127.0.0.1", int(os.environ["POSTOFFICE_WINDOW_PORT"])))
server.listen()
open(sys.argv[2], "w").close()
time.sleep(60)
"""


def start_listener(
    tmp_path: Path, env: dict[str, str], name: str
) -> subprocess.Popen[bytes]:
    """Listens on the window port from a process whose command line is
    `python3 <tmp>/<name> window <ready>`."""
    script = tmp_path / name
    script.write_text(LISTENER)
    ready = tmp_path / "listening"
    process = subprocess.Popen(
        [shutil.which("python3") or "python3", str(script), "window", str(ready)],
        env=env,
    )
    deadline = time.monotonic() + 10
    while not ready.exists():
        assert process.poll() is None
        assert time.monotonic() < deadline
        time.sleep(0.05)
    return process


def test_window_stop_stops_a_window_listening_on_the_port(tmp_path, stub_env):
    home = tmp_path / "home"
    home.mkdir()
    window = start_listener(tmp_path, stub_env, "postoffice")
    try:
        result = run_script("window-stop.sh", {**stub_env, "STUB_HOME": str(home)})
        assert result.returncode == 0, result.stdout + result.stderr
        assert window.wait(timeout=10) != 0
        assert "✅ Post office window stopped." in result.stdout
    finally:
        window.kill()
        window.wait()


def test_window_stop_leaves_another_listener_and_says_so(tmp_path, stub_env):
    home = tmp_path / "home"
    home.mkdir()
    other = start_listener(tmp_path, stub_env, "something-else")
    try:
        result = run_script("window-stop.sh", {**stub_env, "STUB_HOME": str(home)})
        assert result.returncode == 1
        port = stub_env["POSTOFFICE_WINDOW_PORT"]
        assert f"Something else is still listening on port {port}:" in result.stdout
        assert other.poll() is None
    finally:
        other.kill()
        other.wait()


def test_window_stop_never_lets_lsof_scan_every_process():
    text = (SCRIPTS / "window-stop.sh").read_text()
    calls = [line for line in text.splitlines() if "lsof " in line and "#" not in line]
    assert calls
    for line in calls:
        assert "lsof -b -w -n -P -a -p " in line
    assert "lsof" not in (SCRIPTS / "window-start.sh").read_text()
