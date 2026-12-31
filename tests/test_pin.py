"""The release PIN: pin.py's hash, verify and lockout, and set-pin and pin-status.

Every test uses the temporary home, an injected clock where time matters, a
patched `getpass.getpass` and a patched terminal check, so no test reads the
real terminal. No PIN used here occurs in the test clock's timestamps.
"""

import getpass
import hashlib
import os
import re
import sqlite3
import threading
import warnings
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from postoffice import alerts, cli, db, pin
from tests.helpers import audit_entries
from tests.test_alerts import Command

T0 = datetime(2026, 12, 5, 9, 30, tzinfo=UTC)
UNTIL = "2026-12-05T09:45:00.000Z"
RIGHT = "4826"
WRONG = "7391"
HASH_PATTERN = re.compile(r"^scrypt\$16384\$8\$1\$[0-9a-f]{32}\$[0-9a-f]{64}$")
NO_TERMINAL = (
    "postoffice: set-pin needs a terminal: run postoffice admin set-pin yourself"
    " in a terminal\n"
)
LOCKOUT_LINE: dict[str, Any] = {
    "event": "pin_lockout",
    "message_id": None,
    "sender": None,
    "recipients": [],
    "kind": None,
    "repo": None,
    "rules": [],
    "count": 1,
}


def at(delta: timedelta = timedelta()) -> Callable[[], datetime]:
    return lambda: T0 + delta


def settings() -> dict[str, str]:
    conn = db.connect()
    try:
        return dict(conn.execute("SELECT key, value FROM settings").fetchall())
    finally:
        conn.close()


def rows(action: str) -> list[Any]:
    return [row for row in audit_entries() if row[1] == action]


def details(action: str) -> list[str]:
    return [row[3] for row in rows(action)]


def store_pin(conn: sqlite3.Connection, value: str = RIGHT) -> None:
    with conn:
        pin.set_pin(conn, value)


class Prompts:
    """Stands in for getpass.getpass: answers in order and records each prompt."""

    def __init__(self, *answers: str) -> None:
        self.answers = list(answers)
        self.prompts: list[str] = []

    def __call__(self, prompt: str = "Password: ", stream: Any = None) -> str:
        self.prompts.append(prompt)
        return self.answers.pop(0)


@pytest.fixture
def terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(cli, "has_terminal", lambda: True)


@pytest.fixture
def typed(monkeypatch: pytest.MonkeyPatch, terminal: None) -> Callable[..., Prompts]:
    def make(*answers: str) -> Prompts:
        prompts = Prompts(*answers)
        monkeypatch.setattr(getpass, "getpass", prompts)
        return prompts

    return make


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = cli.main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def set_pin(capsys: pytest.CaptureFixture[str]) -> tuple[int, str, str]:
    return run(capsys, "admin", "set-pin")


def after_commit(conn: sqlite3.Connection) -> tuple[bool, int, int]:
    """Return `conn.in_transaction` and the lockout and alert rows others see."""
    other = db.connect()
    try:
        counts = [
            other.execute(
                "SELECT COUNT(*) FROM audit_log WHERE action = ?", (action,)
            ).fetchone()[0]
            for action in ("pin_lockout", "postmaster_alert")
        ]
    finally:
        other.close()
    return conn.in_transaction, counts[0], counts[1]


@pytest.fixture
def stub(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., Command]:
    """Return a maker of stub alert commands, each set as the alert command."""

    def make(tail: str = "") -> Command:
        command = Command(tmp_path, tail)
        monkeypatch.setenv(alerts.COMMAND_VAR, str(command.path))
        return command

    return make


# --- pin.py ---------------------------------------------------------------


def test_not_set_text():
    assert pin.NOT_SET == "Set a release PIN first: postoffice admin set-pin"
    assert pin.MAX_FAILURES == 5
    assert pin.LOCK_MINUTES == 15


@pytest.mark.parametrize(
    ("text", "valid"),
    [
        ("4826", True),
        ("0000", True),
        ("123", False),
        ("12345", False),
        ("12a4", False),
        ("١٢٣٤", False),
        ("1234\n", False),
        ("", False),
    ],
)
def test_valid_pin(text, valid):
    assert pin.valid_pin(text) is valid


def test_hash_pin_format_and_fresh_salt():
    first, second = pin.hash_pin(RIGHT), pin.hash_pin(RIGHT)
    assert HASH_PATTERN.match(first)
    assert HASH_PATTERN.match(second)
    assert first.split("$")[4] != second.split("$")[4]
    with pytest.raises(ValueError) as refused:
        pin.hash_pin("12345")
    assert "12345" not in str(refused.value)


def test_verify_accepts_the_right_pin(conn):
    store_pin(conn)
    assert pin.verify(conn, RIGHT, clock=at()) is True
    assert not conn.in_transaction
    assert rows("pin_fail") == []
    assert "pin_failures" not in settings()


def test_verify_counts_a_wrong_pin_and_a_right_one_resets(conn):
    store_pin(conn)
    assert pin.verify(conn, WRONG, clock=at()) is False
    assert settings()["pin_failures"] == "1"
    assert rows("pin_fail") == [(None, "pin_fail", None, "failures=1")]
    assert pin.verify(conn, RIGHT, clock=at()) is True
    assert "pin_failures" not in settings()
    assert len(rows("pin_fail")) == 1


def test_verify_with_no_pin_writes_nothing(conn):
    before = audit_entries()
    assert pin.verify(conn, RIGHT, clock=at()) is False
    assert pin.verify(conn, "12", clock=at()) is False
    assert settings() == {}
    assert audit_entries() == before


@pytest.mark.parametrize("entry", ["123", "12a4", "١٢٣٤", ""])
def test_verify_counts_a_malformed_entry(conn, entry):
    store_pin(conn)
    assert pin.verify(conn, entry, clock=at()) is False
    assert details("pin_fail") == ["failures=1"]


@pytest.mark.parametrize(
    "stored", ["garbage", "scrypt$16384$8$1$zz$00", "scrypt$3$8$1$00$00", "bcrypt$x"]
)
def test_verify_counts_a_malformed_stored_hash(conn, stored):
    with conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES ('pin_hash', ?)", (stored,)
        )
    assert pin.verify(conn, RIGHT, clock=at()) is False
    assert details("pin_fail") == ["failures=1"]


def test_five_wrong_pins_lock_for_fifteen_minutes(conn, monkeypatch):
    store_pin(conn)
    for n in range(4):
        assert pin.verify(conn, WRONG, clock=at(timedelta(seconds=n))) is False
    assert pin.verify(conn, WRONG, clock=at()) is False
    assert details("pin_fail") == [f"failures={n}" for n in range(1, 6)]
    assert details("pin_lockout") == [f"until={UNTIL}"]
    assert settings()["pin_locked_until"] == UNTIL
    assert "pin_failures" not in settings()
    assert pin.status(conn, clock=at()) == pin.Status(True, UNTIL)

    def no_hashing(*args: object, **kwargs: object) -> bytes:
        raise AssertionError("scrypt ran during the lock")

    before = audit_entries()
    held = at(timedelta(minutes=14, seconds=59))
    with monkeypatch.context() as patch:
        patch.setattr(hashlib, "scrypt", no_hashing)
        assert pin.verify(conn, RIGHT, clock=held) is False
        assert pin.verify(conn, WRONG, clock=held) is False
    assert audit_entries() == before
    assert settings()["pin_locked_until"] == UNTIL

    later = at(timedelta(minutes=15, seconds=1))
    assert pin.status(conn, clock=later) == pin.Status(True, None)
    assert pin.verify(conn, RIGHT, clock=later) is True
    assert set(settings()) == {"pin_hash"}


def test_a_wrong_pin_after_the_lock_counts_from_one(conn):
    store_pin(conn)
    for _ in range(5):
        pin.verify(conn, WRONG, clock=at())
    assert pin.verify(conn, WRONG, clock=at(timedelta(minutes=16))) is False
    assert details("pin_fail")[-1] == "failures=1"
    assert settings()["pin_failures"] == "1"
    assert "pin_locked_until" not in settings()


def test_a_lockout_raises_one_alert(conn, tmp_path, monkeypatch, postoffice_home):
    stub = Command(tmp_path)
    monkeypatch.setenv(alerts.COMMAND_VAR, str(stub.path))
    alerter = alerts.Alerter(postoffice_home)
    handed: list[alerts.Alert] = []
    seen: list[tuple[bool, int, int]] = []
    hand_in = alerter.hand_in

    def spy(alert: alerts.Alert) -> None:
        handed.append(alert)
        seen.append(after_commit(conn))
        hand_in(alert)

    monkeypatch.setattr(alerter, "hand_in", spy)
    store_pin(conn)
    with alerter.registered():
        for _ in range(5):
            pin.verify(conn, WRONG, clock=at())
        for _ in range(3):
            pin.verify(conn, WRONG, clock=at(timedelta(minutes=1)))
        assert stub.runs() == []
        alerter.dispatch()
    lockout = alerts.Alert("pin_lockout", None, None, [], None, None, [])
    assert handed == [lockout]
    assert seen == [(False, 1, 1)]
    assert rows("postmaster_alert") == [
        (None, "postmaster_alert", None, "event=pin_lockout rules=")
    ]
    assert [line["event"] for line in stub.lines()] == ["pin_lockout"]
    assert rows("postmaster_alert_failed") == []


def test_a_cli_lockout_runs_the_command_once(capsys, typed, stub):
    command = stub()
    typed(RIGHT, RIGHT)
    set_pin(capsys)
    stored = settings()["pin_hash"]
    for n in range(5):
        prompts = typed(WRONG)
        assert set_pin(capsys) == (1, "", "postoffice: the current PIN is wrong\n")
        assert prompts.prompts == ["Current PIN: "]
        assert len(command.runs()) == (1 if n == 4 else 0)
    assert [run["argv"] for run in command.runs()] == [[str(command.path)]]
    assert command.lines() == [LOCKOUT_LINE]
    assert rows("postmaster_alert") == [
        (None, "postmaster_alert", None, "event=pin_lockout rules=")
    ]
    assert len(rows("pin_lockout")) == 1
    assert rows("postmaster_alert_failed") == []

    until = settings()["pin_locked_until"]
    prompts = typed(WRONG)
    assert set_pin(capsys) == (
        1,
        "",
        f"postoffice: PIN entry is locked until {until}\n",
    )
    assert prompts.prompts == []
    assert len(command.runs()) == 1

    salt, digest = stored.split("$")[4:]
    for run in command.runs():
        for text in [run["stdin"], *run["argv"]]:
            assert salt not in text
            assert digest not in text
            assert RIGHT not in text
            assert WRONG not in text


def test_a_direct_lockout_runs_the_command_once(conn, stub):
    command = stub()
    store_pin(conn)
    for _ in range(5):
        assert pin.verify(conn, WRONG, clock=at()) is False
    assert command.lines() == [LOCKOUT_LINE]
    assert len(rows("postmaster_alert")) == 1
    for _ in range(3):
        assert pin.verify(conn, WRONG, clock=at(timedelta(minutes=1))) is False
    assert len(command.runs()) == 1
    assert len(rows("postmaster_alert")) == 1


def test_the_lockout_is_delivered_after_the_commit(conn, stub, monkeypatch):
    command = stub()
    deliver = alerts.deliver
    seen: list[tuple[bool, int, int]] = []

    def spy(alert: alerts.Alert, home: Any) -> None:
        seen.append(after_commit(conn))
        deliver(alert, home)

    monkeypatch.setattr(alerts, "deliver", spy)
    store_pin(conn)
    for _ in range(5):
        pin.verify(conn, WRONG, clock=at())
    assert seen == [(False, 1, 1)]
    assert len(command.runs()) == 1


def test_a_failed_lockout_transaction_sends_nothing(conn, stub, monkeypatch):
    command = stub()
    store_pin(conn)
    for _ in range(4):
        pin.verify(conn, WRONG, clock=at())

    def broken(conn: sqlite3.Connection, alert: alerts.Alert) -> None:
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(alerts, "record_alert", broken)
    with pytest.raises(sqlite3.OperationalError):
        pin.verify(conn, WRONG, clock=at())
    assert not conn.in_transaction
    assert command.runs() == []
    assert rows("pin_lockout") == []
    assert rows("postmaster_alert") == []
    assert settings()["pin_failures"] == "4"
    assert "pin_locked_until" not in settings()


def test_a_failing_command_leaves_the_lock_and_the_output(capsys, typed, stub):
    command = stub("sys.exit(3)\n")
    typed(RIGHT, RIGHT)
    set_pin(capsys)
    for _ in range(5):
        typed(WRONG)
        assert set_pin(capsys) == (1, "", "postoffice: the current PIN is wrong\n")
    assert len(command.runs()) == 1
    assert rows("postmaster_alert_failed") == [
        (None, "postmaster_alert_failed", None, "exit=3")
    ]
    until = settings()["pin_locked_until"]
    assert run(capsys, "admin", "pin-status") == (
        0,
        f"set\nlocked until {until}\n",
        "",
    )


@pytest.mark.raw_seed
def test_the_failure_row_goes_to_the_checked_store(tmp_path, stub):
    command = stub("sys.exit(3)\n")
    other = db.connect(tmp_path / "other")
    try:
        store_pin(other)
        for _ in range(5):
            pin.verify(other, WRONG, clock=at())
        failed = other.execute(
            "SELECT detail FROM audit_log WHERE action = 'postmaster_alert_failed'"
        ).fetchall()
    finally:
        other.close()
    assert failed == [("exit=3",)]
    assert len(command.runs()) == 1
    assert not (tmp_path / "postoffice.db").exists()


def test_a_delivery_error_is_swallowed(capsys, conn, stub, monkeypatch):
    stub()

    def broken(alert: alerts.Alert, home: Any) -> None:
        raise RuntimeError("delivery broke")

    monkeypatch.setattr(alerts, "deliver", broken)
    store_pin(conn)
    for _ in range(4):
        pin.verify(conn, WRONG, clock=at())
    assert pin.verify(conn, WRONG, clock=at()) is False
    assert settings()["pin_locked_until"] == UNTIL
    assert len(rows("postmaster_alert")) == 1
    assert capsys.readouterr() == ("", "")


def test_no_command_runs_nothing(conn, tmp_path):
    command = Command(tmp_path)
    assert alerts.COMMAND_VAR not in os.environ
    store_pin(conn)
    for _ in range(5):
        pin.verify(conn, WRONG, clock=at())
    assert command.runs() == []
    assert len(rows("postmaster_alert")) == 1
    assert rows("postmaster_alert_failed") == []


def test_counts_survive_the_callers_rollback(conn):
    store_pin(conn)
    assert pin.verify(conn, WRONG, clock=at()) is False
    conn.execute("INSERT INTO repos (repo_id, path) VALUES ('later', '/srv/later')")
    assert conn.in_transaction
    conn.rollback()
    assert settings()["pin_failures"] == "1"
    assert details("pin_fail") == ["failures=1"]
    conn.execute("BEGIN")
    with pytest.raises(RuntimeError):
        pin.verify(conn, WRONG, clock=at())
    conn.rollback()
    assert settings()["pin_failures"] == "1"


def test_concurrent_checks_lose_no_count(conn):
    store_pin(conn)
    barrier = threading.Barrier(4)

    def check() -> bool:
        own = db.connect()
        try:
            barrier.wait()
            return pin.verify(own, WRONG, clock=at())
        finally:
            own.close()

    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [pool.submit(check) for _ in range(4)]
        results = [future.result() for future in futures]
    assert results == [False] * 4
    assert settings()["pin_failures"] == "4"
    assert sorted(details("pin_fail")) == [f"failures={n}" for n in range(1, 5)]


def test_set_pin_clears_the_count_and_the_lock(conn):
    store_pin(conn)
    for _ in range(5):
        pin.verify(conn, WRONG, clock=at())
    with conn:
        conn.execute("DELETE FROM settings WHERE key = 'pin_hash'")
    assert pin.status(conn, clock=at()) == pin.Status(False, UNTIL)
    store_pin(conn, "5813")
    assert set(settings()) == {"pin_hash"}
    assert details("pin_set") == ["kind=new", "kind=new"]


# --- postoffice admin set-pin and pin-status ---------------------------------


def test_set_pin_without_a_terminal_is_refused(capsys, monkeypatch):
    def never(prompt: str = "", stream: Any = None) -> str:
        raise AssertionError("getpass was called")

    monkeypatch.setattr(cli, "has_terminal", lambda: False)
    monkeypatch.setattr(getpass, "getpass", never)
    db.connect().close()
    before = audit_entries()
    assert set_pin(capsys) == (1, "", NO_TERMINAL)
    assert settings() == {}
    assert audit_entries() == before


def test_has_terminal_opens_dev_tty(monkeypatch):
    opened: list[tuple[str, int]] = []

    def fake_open(path: str, flags: int) -> int:
        opened.append((path, flags))
        raise OSError("no terminal")

    monkeypatch.setattr(os, "open", fake_open)
    assert cli.has_terminal() is False
    assert opened == [("/dev/tty", os.O_RDWR | os.O_NOCTTY)]


def test_getpass_falling_back_to_stdin_is_refused(capsys, monkeypatch, terminal):
    prompts: list[str] = []

    def falls_back(prompt: str = "", stream: Any = None) -> str:
        prompts.append(prompt)
        warnings.warn("Can not control echo", getpass.GetPassWarning, stacklevel=2)
        return RIGHT

    monkeypatch.setattr(getpass, "getpass", falls_back)
    assert set_pin(capsys) == (1, "", "postoffice: no PIN entered\n")
    assert prompts == ["New PIN: "]
    assert settings() == {}
    assert rows("pin_set") == []


def test_an_end_of_input_is_refused(capsys, monkeypatch, terminal):
    def ends(prompt: str = "", stream: Any = None) -> str:
        raise EOFError

    monkeypatch.setattr(getpass, "getpass", ends)
    assert set_pin(capsys) == (1, "", "postoffice: no PIN entered\n")
    assert settings() == {}


@pytest.mark.parametrize("entry", ["123", "12345", "12a4", "١٢٣٤", "1234\n"])
def test_a_new_pin_that_is_not_4_digits_is_refused(capsys, typed, entry):
    prompts = typed(entry, entry)
    assert set_pin(capsys) == (
        1,
        "",
        "postoffice: the PIN must be exactly 4 digits\n",
    )
    assert prompts.prompts == ["New PIN: "]
    assert "pin_hash" not in settings()
    assert rows("pin_set") == []


def test_two_different_pins_are_refused(capsys, typed):
    typed(RIGHT, "4827")
    assert set_pin(capsys) == (1, "", "postoffice: the two PINs differ\n")
    assert "pin_hash" not in settings()
    assert rows("pin_set") == []


def test_first_set(capsys, typed, monkeypatch, tmp_path):
    prompts = typed(RIGHT, RIGHT)
    assert set_pin(capsys) == (0, "PIN set\n", "")
    assert prompts.prompts == ["New PIN: ", "New PIN again: "]
    stored = settings()["pin_hash"]
    assert HASH_PATTERN.match(stored)
    assert rows("pin_set") == [(None, "pin_set", None, "kind=new")]
    conn = db.connect()
    try:
        assert pin.verify(conn, RIGHT) is True
    finally:
        conn.close()

    monkeypatch.setenv("POSTOFFICE_HOME", str(tmp_path / "fresh"))
    typed(RIGHT, RIGHT)
    assert set_pin(capsys) == (0, "PIN set\n", "")
    other = settings()["pin_hash"]
    assert HASH_PATTERN.match(other)
    assert other.split("$")[4] != stored.split("$")[4]


def test_changing_needs_the_current_pin(capsys, typed):
    typed(RIGHT, RIGHT)
    set_pin(capsys)
    stored = settings()["pin_hash"]

    prompts = typed(WRONG, "5813", "5813")
    assert set_pin(capsys) == (1, "", "postoffice: the current PIN is wrong\n")
    assert prompts.prompts == ["Current PIN: "]
    assert settings()["pin_hash"] == stored
    assert details("pin_fail") == ["failures=1"]
    assert settings()["pin_failures"] == "1"

    prompts = typed(RIGHT, "5813", "5813")
    assert set_pin(capsys) == (0, "PIN set\n", "")
    assert prompts.prompts == ["Current PIN: ", "New PIN: ", "New PIN again: "]
    assert settings()["pin_hash"] != stored
    assert set(settings()) == {"pin_hash"}
    assert details("pin_set") == ["kind=new", "kind=changed"]
    conn = db.connect()
    try:
        assert pin.verify(conn, "5813") is True
    finally:
        conn.close()


def test_a_locked_pin_refuses_set_pin_without_prompting(capsys, typed):
    typed(RIGHT, RIGHT)
    set_pin(capsys)
    until = (datetime.now(UTC) + timedelta(minutes=10)).isoformat(
        timespec="milliseconds"
    )
    until = until.replace("+00:00", "Z")
    conn = db.connect()
    with conn:
        conn.execute(
            "INSERT INTO settings (key, value) VALUES ('pin_locked_until', ?)",
            (until,),
        )
    conn.close()
    prompts = typed(RIGHT, RIGHT, RIGHT)
    assert set_pin(capsys) == (
        1,
        "",
        f"postoffice: PIN entry is locked until {until}\n",
    )
    assert prompts.prompts == []
    assert rows("pin_fail") == []


def test_pin_status(capsys, typed, monkeypatch):
    assert run(capsys, "admin", "pin-status") == (0, "not set\n", "")
    typed(RIGHT, RIGHT)
    set_pin(capsys)
    assert run(capsys, "admin", "pin-status") == (0, "set\n", "")
    conn = db.connect()
    try:
        for _ in range(5):
            pin.verify(conn, WRONG, clock=at())
    finally:
        conn.close()
    monkeypatch.setattr(pin, "now", at(timedelta(minutes=1)))
    assert run(capsys, "admin", "pin-status") == (
        0,
        f"set\nlocked until {UNTIL}\n",
        "",
    )
    monkeypatch.setattr(pin, "now", at(timedelta(minutes=20)))
    assert run(capsys, "admin", "pin-status") == (0, "set\n", "")
    assert details("admin_pin_status") == [
        "set=no locked=no",
        "set=yes locked=no",
        "set=yes locked=yes",
        "set=yes locked=no",
    ]


def test_no_pin_hash_or_salt_leaks(capsys, typed):
    everything: list[str] = []
    pins = [RIGHT, "5813", WRONG, "1357", "2468"]
    hashes: list[str] = []

    def call(*argv: str) -> None:
        _, out, err = run(capsys, *argv)
        everything.extend([out, err])

    typed(RIGHT, RIGHT)
    call("admin", "set-pin")
    hashes.append(settings()["pin_hash"])
    typed(RIGHT, "5813", "5813")
    call("admin", "set-pin")
    hashes.append(settings()["pin_hash"])
    for guess in (WRONG, "1357", "2468", WRONG, "1357"):
        typed(guess)
        call("admin", "set-pin")
    assert len(rows("pin_lockout")) == 1
    typed("5813", RIGHT, RIGHT)
    call("admin", "set-pin")
    call("admin", "pin-status")
    assert everything[-2].startswith("set\nlocked until ")

    secrets = list(pins)
    for stored in hashes:
        salt, digest = stored.split("$")[4:]
        secrets.extend([stored, salt, digest])
    entries = audit_entries()
    assert {row[1] for row in entries} >= {
        "pin_set",
        "pin_fail",
        "pin_lockout",
        "postmaster_alert",
        "admin_pin_status",
    }
    texts = [str(field) for row in entries for field in (row[2], row[3])]
    texts.extend(everything)
    for secret in secrets:
        for text in texts:
            assert secret not in text


def test_pin_module_does_not_print(capsys, conn, typed):
    store_pin(conn)
    pin.verify(conn, WRONG, clock=at())
    pin.verify(conn, RIGHT, clock=at())
    pin.status(conn, clock=at())
    assert capsys.readouterr() == ("", "")
