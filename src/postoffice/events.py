"""Push: an in-process hub and the `GET /events` Server-Sent Events stream.

Each app from `server.create_app` owns one Hub. A stream subscribes with the
caller's box and current repo, both from the authenticated request. `send`
publishes one event per delivery of a new message after its transaction
commits, and the hub queues it only for subscribers of the recipient box
whose repo matches: an untagged delivery matches every repo (and no repo), a
tagged one only that repo.

A stream subscribes, writes a `: subscribed` comment, replays the box's
un-acked deliveries whose `notified_at` is NULL (oldest first), then writes
live events. Each event is one `data:` line of compact JSON with the header
keys of `mail.Event`, never parts. After an event is written, the delivery's
`notified_at` is set once, with a `notify` audit row, in one transaction. An
idle stream writes a comment every HEARTBEAT_SECONDS. Before each event and
each heartbeat the stream checks that the caller's credential is still
unrevoked and its box active, and ends when it isn't, so push never outlives
`postoffice admin revoke`. On disconnect the subscriber leaves the hub and
the stream's store connection is closed.
"""

import json
import math
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from pathlib import Path

import anyio
from anyio.streams.memory import MemoryObjectReceiveStream, MemoryObjectSendStream
from starlette.responses import StreamingResponse

from postoffice import audit, auth, context, db, mail

EVENTS_PATH = "/events"
HEARTBEAT_SECONDS = 30.0
SUBSCRIBED = b": subscribed\n\n"
HEARTBEAT = b": heartbeat\n\n"


@dataclass(eq=False)
class Subscriber:
    """One open stream: its box, its repo and its queue of events."""

    box_id: str
    repo_id: str | None
    send: MemoryObjectSendStream[mail.Event] = field(repr=False)
    receive: MemoryObjectReceiveStream[mail.Event] = field(repr=False)

    def matches(self, delivery: mail.DeliveryEvent) -> bool:
        recipient_repo = delivery["recipient_repo"]
        return delivery["recipient_box"] == self.box_id and (
            recipient_repo is None or recipient_repo == self.repo_id
        )


class Hub:
    """Publish and subscribe for one app's open streams. Lives on one event loop."""

    def __init__(self) -> None:
        self.subscribers: list[Subscriber] = []

    def subscribe(self, box_id: str, repo_id: str | None) -> Subscriber:
        send, receive = anyio.create_memory_object_stream[mail.Event](math.inf)
        subscriber = Subscriber(box_id, repo_id, send, receive)
        self.subscribers.append(subscriber)
        return subscriber

    def unsubscribe(self, subscriber: Subscriber) -> None:
        self.subscribers.remove(subscriber)
        subscriber.send.close()
        subscriber.receive.close()

    def publish(self, deliveries: list[mail.DeliveryEvent]) -> None:
        """Queue each delivery's event for the subscribers it matches. Never blocks."""
        for delivery in deliveries:
            for subscriber in self.subscribers:
                if subscriber.matches(delivery):
                    subscriber.send.send_nowait(delivery["event"])


def encode(event: mail.Event) -> bytes:
    """Return one SSE event: a single `data:` line of compact JSON."""
    data = json.dumps(event, separators=(",", ":"))
    return f"data: {data}\n\n".encode()


def live(home: Path, identity: context.Identity) -> bool:
    """Return whether the stream's credential is still live and its box active."""
    conn = db.connect(home)
    try:
        return auth.credential_live(conn, identity.token_hash)
    finally:
        conn.close()


def notify(home: Path, box_id: str, message_id: str) -> None:
    """Set the delivery's `notified_at` once and audit it, in one transaction."""
    conn = db.connect(home)
    try:
        with conn:
            if mail.mark_notified(conn, box_id, message_id):
                audit.record(conn, box_id, "notify", message_id=message_id)
    finally:
        conn.close()


async def stream(
    home: Path, hub: Hub, identity: context.Identity
) -> AsyncGenerator[bytes]:
    """Yield the caller's SSE stream: replay, then live events and heartbeats."""
    subscriber = hub.subscribe(identity.box_id, identity.repo_id)
    try:
        yield SUBSCRIBED
        conn = db.connect(home)
        try:
            replay = mail.pending_events(conn, identity.box_id, identity.repo_id)
        finally:
            conn.close()
        sent: set[str] = set()
        for event in replay:
            if not live(home, identity):
                return
            sent.add(event["message_id"])
            yield encode(event)
            notify(home, identity.box_id, event["message_id"])
        while True:
            received: mail.Event | None = None
            with anyio.move_on_after(HEARTBEAT_SECONDS):
                received = await subscriber.receive.receive()
            if received is None:
                if not live(home, identity):
                    return
                yield HEARTBEAT
                continue
            if received["message_id"] in sent:
                continue
            if not live(home, identity):
                return
            sent.add(received["message_id"])
            yield encode(received)
            notify(home, identity.box_id, received["message_id"])
    finally:
        hub.unsubscribe(subscriber)


def response(home: Path, hub: Hub, identity: context.Identity) -> StreamingResponse:
    """Return the `/events` response for an authenticated caller."""
    return StreamingResponse(
        stream(home, hub, identity),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache"},
    )
