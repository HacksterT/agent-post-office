"""The server's postmaster worker: screen queued letters after delivery.

`server.create_app` runs one `Screener` in its lifespan. It screens every
`queued` screenings row in `message_id` order, one at a time, then waits until
`wake` is called after a send that queued a letter; its first pass, at
start, catches up on rows a stopped server left queued. Each screening runs
in a worker thread on its own store connection, abandoned on cancel so
shutdown never waits for the model. A `flagged` verdict also writes one
`postmaster_alert` audit row in the verdict's transaction with
`alerts.record_alert`, and the alert is handed to the alerter with
`alerts.hand_in` only after that transaction commits; a verdict whose commit
fails hands nothing in. The verdict is written only over a row still
`queued` (`WORKER_REPLACEABLE`), checked in the write itself, so a screening
that loses the race to another worker, a restarted server or `postoffice
postmaster check` writes nothing and hands in no alert; a thread abandoned
at shutdown can write only over a row still `queued`. While the postmaster
is off nothing is screened and queued rows stay queued. A row whose
screening raises is rolled back, then, if still `queued`, settled
`unscreened` with the fixed reason `SCREEN_FAILED` and one
`postmaster_screen` audit row in its own transaction; only when that settle
write fails is it skipped for the rest of the server run. Nothing here logs
or prints.
"""

import contextlib
import sqlite3
from pathlib import Path

import anyio

from postoffice import alerts, audit, db, postmaster

QUEUED_SQL = (
    "SELECT message_id FROM screenings WHERE status = 'queued' ORDER BY message_id"
)
# The fixed reason on a letter whose screening raised; never the error's text.
SCREEN_FAILED = "screening failed"
# The worker writes a verdict only over a row still in one of these.
WORKER_REPLACEABLE = ("queued",)
SETTLE_SQL = (
    "UPDATE screenings SET status = 'unscreened', rules = '[]', reason = ?,"
    " rules_sha256 = NULL, model = NULL, screened_at = ?"
    " WHERE message_id = ? AND status = 'queued'"
)


def settle_failed(conn: sqlite3.Connection, message_id: str) -> None:
    """Settle a still-queued letter whose screening raised as `unscreened`.

    Runs in its own transaction. A row no longer `queued` is left alone and
    gets no audit row.
    """
    with conn:
        changed = conn.execute(
            SETTLE_SQL, (SCREEN_FAILED, db.utc_now(), message_id)
        ).rowcount
        if changed:
            audit.record(
                conn,
                None,
                "postmaster_screen",
                message_id,
                "status=unscreened rules= latency_ms=0 rules_sha256=none",
            )


class Screener:
    """One server's screening worker. `run` and `wake` live on one event loop."""

    def __init__(self, home: Path) -> None:
        self.home = home
        # Message ids whose screening raised and whose settle write then
        # failed, skipped for the rest of this server run.
        self.skipped: set[str] = set()
        self.wakeup: anyio.Event | None = None

    def wake(self) -> None:
        """Ask for another pass. Never blocks; a no-op before `run` starts."""
        if self.wakeup is not None:
            self.wakeup.set()

    async def run(self) -> None:
        """Screen what is queued, then wait to be woken, until cancelled."""
        while True:
            self.wakeup = anyio.Event()
            # A store that cannot be opened ends this pass; the next wake
            # tries again.
            with contextlib.suppress(Exception):
                while await anyio.to_thread.run_sync(
                    self.screen_next, abandon_on_cancel=True
                ):
                    pass
            await self.wakeup.wait()

    def screen_next(self) -> bool:
        """Screen the oldest queued letter not skipped; False when there is none.

        Runs in a worker thread. Returns False, reading nothing, while the
        postmaster is off.
        """
        try:
            postmaster.settings()
        except postmaster.Refused:
            return False
        conn = db.connect(self.home)
        try:
            queued = [row[0] for row in conn.execute(QUEUED_SQL)]
            message_id = next((m for m in queued if m not in self.skipped), None)
            if message_id is None:
                return False
            alert: alerts.Alert | None = None
            try:
                with conn:
                    verdict = postmaster.screen(
                        conn, message_id, self.home, replaceable=WORKER_REPLACEABLE
                    )
                    if verdict.status == "flagged":
                        alert = alerts.letter_event(
                            conn, "flagged", message_id, verdict.rules
                        )
                        alerts.record_alert(conn, alert)
            except Exception:  # noqa: BLE001
                try:
                    settle_failed(conn, message_id)
                except Exception:  # noqa: BLE001
                    self.skipped.add(message_id)
            else:
                # Only a committed verdict's alert goes out; a failed hand-in
                # never undoes the verdict.
                if alert is not None:
                    with contextlib.suppress(Exception):
                        alerts.hand_in(alert)
            return True
        finally:
            conn.close()
