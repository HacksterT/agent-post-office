"""The open counter: counter.py's open, close and expiry, and its admin commands.

Module tests inject the clock; the CLI tests use the real one, a patched
`getpass.getpass` and a patched terminal check, so no test reads the real
terminal. The server's side is in test_certified and test_doors, apart from
one held send with an unreadable counter value.
"""

import getpass
import re
import sqlite3
import warnings
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from postoffice import admin, cli, counter, db, pin
from tests.helpers import audit_entries, call, execute, issue, mcp_session
from tests.test_certified import alert_rows, certified_rows, listed_to, screening
from tests.test_doors import doors
from tests.test_pin import Prompts

# The fixture used here, from its own module.
__all__ = ["doors"]

T0 = datetime(2026, 12, 6, 14, 0, tzinfo=UTC)
T0_PLUS_60 = "2026-12-06T15:00:00.000Z"
T0_PLUS_70 = "2026-12-06T15:10:00.000Z"
RIGHT = "4826"
WRONG = "7391"
STAMP = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z"
# Values `open_until` can't compare with now: not a time, and no UTC offset.
MALFORMED = ["not a time", "", "2026-12-06T15:00:00.000"]


def at(delta: timedelta = timedelta()) -> Callable[[], datetime]:
    return lambda: T0 + delta


def stored() -> str | None:
    conn = db.connect()
    try:
        row = conn.execute(
            "SELECT value FROM settings WHERE key = ?", (counter.COUNTER_KEY,)
        ).fetchone()
        return None if row is None else str(row[0])
    finally:
        conn.close()


def rows(action: str) -> list[Any]:
    return [row for row in audit_entries() if row[1] == action]


def store_pin(conn: sqlite3.Connection) -> None:
    with conn:
        pin.set_pin(conn, RIGHT)


def open_at(conn: sqlite3.Connection, delta: timedelta = timedelta()) -> str:
    return counter.open_counter(conn, RIGHT, clock=at(delta))


def store_value(value: str) -> None:
    execute(
        "INSERT INTO settings (key, value) VALUES (?, ?)", (counter.COUNTER_KEY, value)
    )


# --- the module ---------------------------------------------------------------


def test_constants():
    assert counter.COUNTER_KEY == "counter_open_until"
    assert counter.OPEN_MINUTES == 60


def test_open_without_a_pin_is_refused_and_writes_nothing(conn):
    before = audit_entries()
    with pytest.raises(admin.Refused) as refused:
        open_at(conn)
    assert type(refused.value) is admin.Refused
    assert str(refused.value) == pin.NOT_SET
    assert stored() is None
    assert audit_entries() == before


def test_a_wrong_pin_counts_and_opens_nothing(conn):
    store_pin(conn)
    with pytest.raises(admin.WrongPin, match="^wrong PIN$"):
        counter.open_counter(conn, WRONG, clock=at())
    assert [row[3] for row in rows("pin_fail")] == ["failures=1"]
    assert stored() is None
    assert rows("counter_open") == []


def test_the_fifth_wrong_pin_locks_and_the_right_one_then_fails(conn):
    store_pin(conn)
    for _ in range(4):
        with pytest.raises(admin.WrongPin):
            counter.open_counter(conn, WRONG, clock=at())
    with pytest.raises(admin.PinLocked) as locked:
        counter.open_counter(conn, WRONG, clock=at())
    assert locked.value.until == "2026-12-06T14:15:00.000Z"
    before = audit_entries()
    with pytest.raises(admin.PinLocked):
        counter.open_counter(conn, RIGHT, clock=at(timedelta(minutes=1)))
    assert audit_entries() == before
    assert stored() is None
    assert rows("counter_open") == []


def test_open_with_the_right_pin(conn):
    store_pin(conn)
    before = len(audit_entries())
    assert open_at(conn) == T0_PLUS_60
    assert not conn.in_transaction
    assert stored() == T0_PLUS_60
    new = audit_entries()[before:]
    assert new == [(None, "counter_open", None, f"until={T0_PLUS_60}")]


def test_open_with_via(conn):
    store_pin(conn)
    counter.open_counter(conn, RIGHT, via="window", clock=at())
    assert [row[3] for row in rows("counter_open")] == [
        f"until={T0_PLUS_60} via=window"
    ]


def test_open_needs_a_connection_with_no_transaction(conn):
    store_pin(conn)
    conn.execute("BEGIN")
    try:
        with pytest.raises(RuntimeError):
            open_at(conn)
    finally:
        conn.rollback()
    assert stored() is None


def test_reopening_moves_the_end(conn):
    store_pin(conn)
    open_at(conn)
    assert open_at(conn, timedelta(minutes=10)) == T0_PLUS_70
    assert stored() == T0_PLUS_70
    assert [row[3] for row in rows("counter_open")] == [
        f"until={T0_PLUS_60}",
        f"until={T0_PLUS_70}",
    ]


@pytest.mark.parametrize(
    ("delta", "expected"),
    [
        (timedelta(), T0_PLUS_60),
        (timedelta(minutes=59, seconds=59, milliseconds=999), T0_PLUS_60),
        (timedelta(minutes=60), None),
        (timedelta(minutes=61), None),
    ],
)
def test_open_until_expires(conn, delta, expected):
    store_pin(conn)
    open_at(conn)
    assert counter.open_until(conn, clock=at(delta)) == expected
    # Nothing runs at expiry: the row stays.
    assert stored() == T0_PLUS_60


def test_open_until_with_no_row(conn):
    assert counter.open_until(conn, clock=at()) is None
    assert counter.open_until(conn) is None


@pytest.mark.parametrize("value", MALFORMED)
def test_an_unreadable_value_reads_as_closed(conn, value):
    store_value(value)
    before = audit_entries()
    assert counter.open_until(conn, clock=at()) is None
    assert counter.open_until(conn) is None
    # Nothing repairs the row.
    assert stored() == value
    assert audit_entries() == before


@pytest.mark.anyio
@pytest.mark.parametrize("value", MALFORMED)
async def test_an_unreadable_value_holds_tunnel_mail(doors, value):
    store_value(value)
    async with mcp_session(doors.internal, issue("claude_code")) as (session, _):
        sent = await call(
            session, "send", {"to": "duet", "summary": "s", "parts": [{"text": "x"}]}
        )
    message_id = sent["message_id"]
    assert sent["certified"] is True
    assert screening(message_id) == ("certified", [], "postmaster off", None)
    assert certified_rows(message_id) == ["cause=unscreened rules="]
    assert alert_rows(message_id) == ["event=certified rules="]
    assert not listed_to(message_id, "duet")
    assert stored() == value


@pytest.mark.parametrize(("via", "detail"), [(None, ""), ("window", "via=window")])
def test_close_an_open_counter(conn, via, detail):
    store_pin(conn)
    counter.open_counter(conn, RIGHT)
    before = len(audit_entries())
    with conn:
        assert counter.close_counter(conn, via=via) is True
    assert stored() is None
    assert audit_entries()[before:] == [(None, "counter_close", None, detail)]
    assert counter.open_until(conn) is None


def test_close_a_never_opened_counter_writes_nothing(conn):
    before = audit_entries()
    with conn:
        assert counter.close_counter(conn) is False
    assert audit_entries() == before


def test_close_an_expired_counter_writes_nothing(conn):
    store_pin(conn)
    past = datetime.now(UTC) - timedelta(hours=2)
    until = counter.open_counter(conn, RIGHT, clock=lambda: past)
    before = audit_entries()
    with conn:
        assert counter.close_counter(conn) is False
    assert audit_entries() == before
    # An expired row is harmless and stays until the next open or close.
    assert stored() == until


def test_close_joins_the_callers_transaction(conn):
    store_pin(conn)
    counter.open_counter(conn, RIGHT)
    before = audit_entries()
    with pytest.raises(ZeroDivisionError), conn:
        counter.close_counter(conn)
        raise ZeroDivisionError
    assert stored() is not None
    assert audit_entries() == before


# --- the admin commands -------------------------------------------------------


NO_TERMINAL = (
    "postoffice: open-counter needs a terminal: run postoffice admin open-counter"
    " yourself in a terminal\n"
)


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = cli.main(["admin", *argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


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


def test_cli_open_counter(capsys, conn, typed):
    store_pin(conn)
    prompts = typed(RIGHT)
    code, out, err = run(capsys, "open-counter")
    assert (code, err) == (0, "")
    assert prompts.prompts == ["PIN: "]
    match = re.fullmatch(f"counter open until ({STAMP})\n", out)
    assert match is not None
    assert stored() == match[1]
    assert [row[3] for row in rows("counter_open")] == [f"until={match[1]}"]


def test_cli_open_counter_needs_a_terminal(capsys, conn, monkeypatch):
    store_pin(conn)
    monkeypatch.setattr(cli, "has_terminal", lambda: False)
    never = Prompts()
    monkeypatch.setattr(getpass, "getpass", never)
    assert run(capsys, "open-counter") == (1, "", NO_TERMINAL)
    assert never.prompts == []
    assert stored() is None


def test_cli_open_counter_without_a_pin(capsys, monkeypatch):
    # No PIN comes before the terminal check.
    monkeypatch.setattr(cli, "has_terminal", lambda: False)
    assert run(capsys, "open-counter") == (
        1,
        "",
        "postoffice: Set a release PIN first: postoffice admin set-pin\n",
    )
    assert stored() is None


@pytest.mark.parametrize("answer", ["", None])
def test_cli_open_counter_no_pin_entered(capsys, conn, monkeypatch, terminal, answer):
    store_pin(conn)
    if answer is None:

        def ends(prompt: str = "", stream: Any = None) -> str:
            raise EOFError

        monkeypatch.setattr(getpass, "getpass", ends)
    else:
        monkeypatch.setattr(getpass, "getpass", Prompts(answer))
    assert run(capsys, "open-counter") == (1, "", "postoffice: no PIN entered\n")
    assert rows("pin_fail") == []
    assert stored() is None


def test_cli_open_counter_stdin_fallback_is_refused(
    capsys, conn, monkeypatch, terminal
):
    store_pin(conn)

    def falls_back(prompt: str = "", stream: Any = None) -> str:
        warnings.warn("fallback", getpass.GetPassWarning, stacklevel=1)
        return RIGHT

    monkeypatch.setattr(getpass, "getpass", falls_back)
    assert run(capsys, "open-counter") == (1, "", "postoffice: no PIN entered\n")
    assert stored() is None


def test_cli_open_counter_wrong_pin_commits_its_count(capsys, conn, typed):
    store_pin(conn)
    typed(WRONG)
    assert run(capsys, "open-counter") == (1, "", "postoffice: wrong PIN\n")
    assert [row[3] for row in rows("pin_fail")] == ["failures=1"]
    assert stored() is None


def test_cli_open_counter_lockout_text(capsys, conn, typed):
    store_pin(conn)
    typed(*[WRONG] * 5)
    for _ in range(4):
        assert run(capsys, "open-counter")[2] == "postoffice: wrong PIN\n"
    code, out, err = run(capsys, "open-counter")
    assert (code, out) == (1, "")
    assert re.fullmatch(f"postoffice: PIN entry is locked until {STAMP}\n", err)
    never = typed()
    assert run(capsys, "open-counter") == (1, "", err)
    assert never.prompts == []
    assert stored() is None


def test_cli_close_counter(capsys, conn):
    store_pin(conn)
    counter.open_counter(conn, RIGHT)
    assert run(capsys, "close-counter") == (0, "counter closed\n", "")
    assert stored() is None
    assert [row[3] for row in rows("counter_close")] == [""]
    before = audit_entries()
    assert run(capsys, "close-counter") == (0, "counter was not open\n", "")
    assert audit_entries() == before


def test_cli_counter_status(capsys, conn):
    assert run(capsys, "counter-status") == (0, "closed\n", "")
    store_pin(conn)
    until = counter.open_counter(conn, RIGHT)
    before = audit_entries()
    assert run(capsys, "counter-status") == (0, f"open until {until}\n", "")
    assert audit_entries() == before
    past = datetime.now(UTC) - timedelta(hours=2)
    counter.open_counter(conn, RIGHT, clock=lambda: past)
    before = audit_entries()
    assert run(capsys, "counter-status") == (0, "closed\n", "")
    assert audit_entries() == before


@pytest.mark.parametrize("value", MALFORMED)
def test_cli_counter_status_with_an_unreadable_value(capsys, value):
    store_value(value)
    before = audit_entries()
    assert run(capsys, "counter-status") == (0, "closed\n", "")
    assert audit_entries() == before


@pytest.mark.parametrize("value", MALFORMED)
def test_cli_close_counter_with_an_unreadable_value(capsys, value):
    store_value(value)
    before = audit_entries()
    assert run(capsys, "close-counter") == (0, "counter was not open\n", "")
    assert audit_entries() == before
    assert stored() == value
