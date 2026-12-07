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
write fails is it skipped for the rest of the server run.

A held send (`held`: from or to a tunnel box, never from troy, and none
while the counter is open) is screened before delivery instead. Its send's transaction writes a `certified` hold
row (`hold`), which hides the letter from its recipients through
`mail.NOT_HELD`; an over-limit letter is Certified there and then. The
server then runs `screen_held` before `send` returns, in a worker thread
from the app's own limiter of `HELD_SCREENING_THREADS`; further held sends
wait for a slot, still hidden behind their hold rows. A `clear` verdict
lets the letter through, and anything else leaves it Certified, with one
`postmaster_certified` audit row and one certified alert row (`certify`) for
each letter that becomes Certified. The server awaits it through
`screen_held_async`: a send cancelled while it waits for a slot or during the
model call is Certified there with reason SCREEN_FAILED, in a shielded
cleanup, before the cancellation goes on. A held verdict is written only over
a `certified` row with no reason, so a screening that finishes after that
cleanup writes nothing. Nothing here logs or prints.
"""

import contextlib
import sqlite3
from functools import partial
from pathlib import Path

import anyio

from postoffice import alerts, audit, auth, counter, db, mail, postmaster

QUEUED_SQL = (
    "SELECT message_id FROM screenings WHERE status = 'queued' ORDER BY message_id"
)
# The fixed reason on a letter whose screening raised; never the error's text.
SCREEN_FAILED = "screening failed"
# The worker writes a verdict only over a row still in one of these.
WORKER_REPLACEABLE = ("queued",)
# The sender whose letters are never held, even to a tunnel box.
OWNER = "troy"
# The fixed reasons on a held letter Certified without a model verdict.
OVER_LIMIT = "over the tunnel volume limit"
POSTMASTER_OFF = "postmaster off"
# The most held sends one server app screens at once.
HELD_SCREENING_THREADS = 4
# A held letter's verdict is written only over its own hold row, and only
# while that row has no reason (`postmaster.screen`'s `without_reason`).
HELD_REPLACEABLE = ("certified",)
HOLD_SQL = (
    "INSERT INTO screenings (message_id, status, rules, reason)"
    " VALUES (?, 'certified', '[]', ?)"
)
# A reason goes only on a hold row no verdict or decision has touched.
HOLD_REASON_SQL = (
    "UPDATE screenings SET reason = ?"
    " WHERE message_id = ? AND status = 'certified' AND reason IS NULL"
)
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


def held(conn: sqlite3.Connection, message_id: str) -> bool:
    """Return whether a just-sent letter is held for screening before delivery.

    It is when its sender's door or any recipient's door is `tunnel`, read
    in the caller's transaction, except that OWNER's letters are never held
    and nothing is held while the counter is open (`counter.open_until`).
    """
    if counter.open_until(conn) is not None:
        return False
    (sender,) = conn.execute(
        "SELECT sender_box FROM messages WHERE message_id = ?", (message_id,)
    ).fetchone()
    if sender == OWNER:
        return False
    boxes = [sender] + [
        row[0]
        for row in conn.execute(
            "SELECT recipient_box FROM deliveries WHERE message_id = ?", (message_id,)
        )
    ]
    return any(auth.box_door(conn, box) == "tunnel" for box in boxes)


def certify(
    conn: sqlite3.Connection, message_id: str, cause: str, rules: list[str]
) -> alerts.Alert:
    """Record that a letter became Certified; return its alert for `hand_in`.

    Writes one `postmaster_certified` audit row (no box, never the reason or
    content) and the certified `postmaster_alert` row in the caller's
    transaction. `cause` is `flagged`, `unscreened` or `over_limit`.
    """
    audit.record(
        conn,
        None,
        "postmaster_certified",
        message_id,
        f"cause={cause} rules={','.join(rules)}",
    )
    alert = alerts.letter_event(conn, "certified", message_id, rules)
    alerts.record_alert(conn, alert)
    return alert


def hold(
    conn: sqlite3.Connection, message_id: str, over_limit: bool
) -> alerts.Alert | None:
    """Write a held letter's `certified` hold row in its send's transaction.

    An over-limit letter is Certified now, with reason OVER_LIMIT and its
    alert returned for `hand_in` after the commit; any other gets no reason
    and is screened by `screen_held`.
    """
    conn.execute(HOLD_SQL, (message_id, OVER_LIMIT if over_limit else None))
    if over_limit:
        return certify(conn, message_id, "over_limit", [])
    return None


def certify_unscreened(home: Path, message_id: str, reason: str) -> None:
    """Give a hold row still without a reason `reason`, and certify it.

    Runs in its own transaction; the alert is handed in after the commit. A
    row already screened or decided is left alone.
    """
    conn = db.connect(home)
    try:
        alert: alerts.Alert | None = None
        with conn:
            changed = conn.execute(HOLD_REASON_SQL, (reason, message_id)).rowcount
            if changed:
                alert = certify(conn, message_id, "unscreened", [])
    finally:
        conn.close()
    if alert is not None:
        with contextlib.suppress(Exception):
            alerts.hand_in(alert)


def screen_held(home: Path, message_id: str) -> list[mail.DeliveryEvent] | None:
    """Screen a held letter before delivery; its events when clear, else None.

    Runs in a worker thread, on its own store connection. A `clear` verdict
    commits and the letter becomes visible; the caller publishes the events
    returned. A `flagged` or `unscreened` verdict puts the row back to
    `certified` in the verdict's transaction and certifies it. With the
    postmaster off (or its configuration refused) the letter is certified
    with reason POSTMASTER_OFF and no request. A screening Troy settled
    during the call, or one whose row got a reason meanwhile (the cleanup of
    a cancelled send), writes nothing more. Any other failure rolls back, then
    certifies the letter with reason SCREEN_FAILED; if that fails too, the
    letter stays held with no reason. Only None means it is not delivered.
    """
    try:
        postmaster.settings()
    except postmaster.Refused:
        with contextlib.suppress(Exception):
            certify_unscreened(home, message_id, POSTMASTER_OFF)
        return None
    alert: alerts.Alert | None = None
    events: list[mail.DeliveryEvent] | None = None
    try:
        conn = db.connect(home)
        try:
            with conn:
                verdict = postmaster.screen(
                    conn,
                    message_id,
                    home,
                    replaceable=HELD_REPLACEABLE,
                    without_reason=True,
                )
                if verdict.status == "clear":
                    events = mail.message_events(conn, message_id)
                else:
                    conn.execute(
                        "UPDATE screenings SET status = 'certified'"
                        " WHERE message_id = ?",
                        (message_id,),
                    )
                    cause = "flagged" if verdict.status == "flagged" else "unscreened"
                    alert = certify(conn, message_id, cause, verdict.rules)
        finally:
            conn.close()
    except postmaster.Refused as refused:
        if str(refused) != postmaster.SETTLED:
            with contextlib.suppress(Exception):
                certify_unscreened(home, message_id, SCREEN_FAILED)
        return None
    except Exception:  # noqa: BLE001
        with contextlib.suppress(Exception):
            certify_unscreened(home, message_id, SCREEN_FAILED)
        return None
    if alert is not None:
        with contextlib.suppress(Exception):
            alerts.hand_in(alert)
    return events


async def screen_held_async(
    home: Path, message_id: str, limiter: anyio.CapacityLimiter
) -> list[mail.DeliveryEvent] | None:
    """Run `screen_held` in a worker thread from `limiter`; return its result.

    The thread is abandoned on cancel. A cancelled wait for a slot or for the
    thread certifies the letter with reason SCREEN_FAILED (`certify_unscreened`,
    which leaves a row already screened or decided alone) in a shielded scope,
    on the default thread limiter so it never waits for a held slot; a failed
    cleanup leaves the letter held with no reason. The cancellation is then
    raised again.
    """
    try:
        return await anyio.to_thread.run_sync(
            partial(screen_held, home, message_id),
            abandon_on_cancel=True,
            limiter=limiter,
        )
    except anyio.get_cancelled_exc_class():
        with anyio.CancelScope(shield=True), contextlib.suppress(Exception):
            await anyio.to_thread.run_sync(
                partial(certify_unscreened, home, message_id, SCREEN_FAILED)
            )
        raise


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
