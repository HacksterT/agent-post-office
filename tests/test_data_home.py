"""The checkout's data home: `postoffice home`, the stranded-store refusal, the
ignore and deny rules, and the window scripts that ask `postoffice home`."""

import json
import shutil
import subprocess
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


def test_agents_are_denied_the_data_folder():
    settings = json.loads((REPO / ".claude" / "settings.json").read_text())
    deny = settings["permissions"]["deny"]
    for rule in ("Read(**/data/**)", "Edit(**/data/**)", "Write(**/data/**)"):
        assert rule in deny
    for rule in ("Read(**/.env)", "Edit(**/.env)", "Write(**/.env)"):
        assert rule in deny


# The window scripts ask `postoffice home` for the data home.

STUB = """#!/bin/sh
[ "$1" = home ] && [ $# -eq 1 ] || exit 3
[ -n "$STUB_FAIL" ] && exit 1
printf '%s\\n' "$STUB_HOME"
"""


@pytest.fixture
def stub_env(tmp_path, user_home):
    """An environment whose PATH starts with a stub `postoffice`."""
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    stub = stubs / "postoffice"
    stub.write_text(STUB)
    stub.chmod(0o755)
    return {
        "HOME": str(user_home),
        "PATH": f"{stubs}:/usr/bin:/bin:/usr/sbin:/sbin",
        "POSTOFFICE_WINDOW_PORT": str(free_port()),
    }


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
