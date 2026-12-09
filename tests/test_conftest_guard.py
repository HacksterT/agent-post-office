"""The session guard in conftest.py: no test opens a store outside pytest's temp folder."""

from pathlib import Path

import pytest

from postoffice import config, db

OUTSIDE = Path("/nonexistent-postoffice-guard")


def assert_refused(home: Path) -> None:
    with pytest.raises(pytest.fail.Exception) as failure:
        db.connect()
    assert str(home.resolve()) in str(failure.value)
    assert "tests must use a temporary data home" in str(failure.value)
    assert not OUTSIDE.exists()


def test_explicit_home_outside_fails():
    home = OUTSIDE / "home"
    with pytest.raises(pytest.fail.Exception) as failure:
        db.connect(home)
    assert str(home.resolve()) in str(failure.value)
    assert not OUTSIDE.exists()


def test_postoffice_home_outside_fails(monkeypatch):
    home = OUTSIDE / "home"
    monkeypatch.setenv("POSTOFFICE_HOME", str(home))
    assert_refused(home)


def test_home_fallback_outside_fails(monkeypatch):
    monkeypatch.delenv("POSTOFFICE_HOME")
    monkeypatch.setattr(config, "checkout_root", lambda package_dir: None)
    monkeypatch.setenv("HOME", str(OUTSIDE / "user"))
    assert_refused(OUTSIDE / "user" / "PostOffice")


def test_checkout_data_outside_fails(monkeypatch):
    monkeypatch.delenv("POSTOFFICE_HOME")
    monkeypatch.setattr(config, "checkout_root", lambda package_dir: OUTSIDE)
    assert_refused(OUTSIDE / "data")


def test_this_checkouts_data_fails(monkeypatch):
    monkeypatch.delenv("POSTOFFICE_HOME")
    data = Path(__file__).resolve().parent.parent / "data"
    existed = data.exists()
    assert_refused(data)
    assert data.exists() == existed


def test_guard_survives_monkeypatch_undo(monkeypatch):
    guard = db.connect
    monkeypatch.undo()
    assert db.connect is guard
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("POSTOFFICE_HOME", str(OUTSIDE / "home"))
        assert_refused(OUTSIDE / "home")


def test_homes_inside_the_temp_folder_open(postoffice_home, tmp_path_factory):
    db.connect().close()
    assert (postoffice_home / "postoffice.db").is_file()
    other = tmp_path_factory.mktemp("other")
    db.connect(other).close()
    assert (other / "postoffice.db").is_file()
