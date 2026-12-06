"""Alerts to the owner outside the window, through the alert command.

`raise_alert` writes one `postmaster_alert` audit row in the caller's
transaction and hands the alert to the process's running `Alerter`, which
`server.create_app` runs in its lifespan. The alerter runs
`$POSTOFFICE_ALERT_COMMAND` (an absolute path, no shell, no arguments) in a
worker thread with one JSON line of headers on stdin, never the summary, the
body, files or the model's reason. It sends at most one alert per
`WINDOW_SECONDS`: alerts handed in while a window is open are held, and when
the window ends the latest held one is sent with the number held as `count`.
A command that fails writes one `postmaster_alert_failed` row with a fixed
detail; its output is discarded and nothing retries. Nothing here logs or
prints, and nothing here reads `.env`.
"""

import contextlib
import json
import os
import sqlite3
import subprocess
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass
from pathlib import Path

import anyio

from postoffice import audit, db

EVENTS = ("flagged", "certified", "pin_lockout")
COMMAND_VAR = "POSTOFFICE_ALERT_COMMAND"
WINDOW_SECONDS = 300
COMMAND_TIMEOUT_SECONDS = 10
DISPATCH_INTERVAL_SECONDS = 0.5


@dataclass(frozen=True)
class Alert:
    """One alert's headers. `event` is one of `EVENTS`."""

    event: str
    message_id: str | None
    sender: str | None
    recipients: list[str]
    kind: str | None
    repo: str | None
    rules: list[str]

    def __post_init__(self) -> None:
        if self.event not in EVENTS:
            raise ValueError(f"unknown alert event: {self.event!r}")


def letter_event(
    conn: sqlite3.Connection, event: str, message_id: str, rules: list[str]
) -> Alert:
    """Return the alert for a stored letter. Raises ValueError for an unknown id.

    Reads only the letter's headers: never its summary, parts or files.
    """
    row = conn.execute(
        "SELECT sender_box, kind, repo_id FROM messages WHERE message_id = ?",
        (message_id,),
    ).fetchone()
    if row is None:
        raise ValueError("message not found")
    sender, kind, repo = row
    recipients = sorted(
        box if box_repo is None else f"{box}@{box_repo}"
        for box, box_repo in conn.execute(
            "SELECT recipient_box, recipient_repo FROM deliveries WHERE message_id = ?",
            (message_id,),
        ).fetchall()
    )
    return Alert(event, message_id, sender, recipients, kind, repo, list(rules))


def raise_alert(conn: sqlite3.Connection, alert: Alert) -> None:
    """Write the `postmaster_alert` row and hand the alert to the running alerter.

    Joins the caller's transaction and doesn't commit. Never runs the command.
    With no running alerter, or `$POSTOFFICE_ALERT_COMMAND` unset or empty,
    only the audit row is written.
    """
    rules = ",".join(alert.rules)
    detail = (
        f"rules={rules}"
        if alert.event == "flagged"
        else f"event={alert.event} rules={rules}"
    )
    audit.record(conn, None, "postmaster_alert", alert.message_id, detail)
    if not os.environ.get(COMMAND_VAR):
        return
    with _registry_lock:
        alerter = _running[-1] if _running else None
    if alerter is not None:
        alerter.hand_in(alert)


# The alerters whose `run` is running in this process; the latest gets alerts.
_running: list["Alerter"] = []
_registry_lock = threading.Lock()


class Alerter:
    """One server's alert sender. Its state lives in memory and is thread-safe."""

    def __init__(self, home: Path, clock: Callable[[], float] = time.monotonic):
        self.home = home
        self.clock = clock
        self.lock = threading.Lock()
        # Alerts to send at the next dispatch, each with its count.
        self.due: list[tuple[Alert, int]] = []
        # When the open window ends, or None with no window open.
        self.window_end: float | None = None
        self.held: Alert | None = None
        self.held_count = 0

    def hand_in(self, alert: Alert) -> None:
        """Mark the alert to send at once, or hold it while a window is open."""
        with self.lock:
            now = self.clock()
            self._roll(now)
            if self.window_end is None:
                self.due.append((alert, 1))
                self.window_end = now + WINDOW_SECONDS
            else:
                self.held = alert
                self.held_count += 1

    def _roll(self, now: float) -> None:
        """Close an ended window, queueing its summary. Call with the lock held."""
        if self.window_end is None or now < self.window_end:
            return
        if self.held is None:
            self.window_end = None
            return
        self.due.append((self.held, self.held_count))
        self.held = None
        self.held_count = 0
        self.window_end = now + WINDOW_SECONDS

    def dispatch(self) -> None:
        """Run the command for every due alert. Blocking; never raises."""
        with self.lock:
            self._roll(self.clock())
            due, self.due = self.due, []
        for alert, count in due:
            with contextlib.suppress(Exception):
                self._send(alert, count)

    def _send(self, alert: Alert, count: int) -> None:
        command = os.environ.get(COMMAND_VAR, "")
        if not command:
            return
        if not os.path.isabs(command):
            self._failed(alert, "not an absolute path")
            return
        line = json.dumps({**asdict(alert), "count": count}, ensure_ascii=True) + "\n"
        try:
            result = subprocess.run(
                [command],
                input=line.encode("ascii"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=COMMAND_TIMEOUT_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            self._failed(alert, "timed out")
        except OSError:
            self._failed(alert, "could not start")
        else:
            if result.returncode != 0:
                self._failed(alert, f"exit={result.returncode}")

    def _failed(self, alert: Alert, detail: str) -> None:
        conn = db.connect(self.home)
        try:
            with conn:
                audit.record(
                    conn, None, "postmaster_alert_failed", alert.message_id, detail
                )
        finally:
            conn.close()

    @contextlib.contextmanager
    def registered(self) -> Iterator[None]:
        """Make this the process's running alerter until the block exits."""
        with _registry_lock:
            _running.append(self)
        try:
            yield
        finally:
            with _registry_lock:
                _running.remove(self)

    async def run(self) -> None:
        """Dispatch due alerts in a worker thread, until cancelled.

        A running command is abandoned on cancel; pending and held alerts are
        dropped.
        """
        with self.registered():
            while True:
                await anyio.to_thread.run_sync(self.dispatch, abandon_on_cancel=True)
                await anyio.sleep(DISPATCH_INTERVAL_SECONDS)
