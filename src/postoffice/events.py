"""Push: an in-process hub and the `GET /events` Server-Sent Events stream.

Each app from `server.create_app` owns one Hub. A stream subscribes with the
caller's box and current repo, both from the authenticated request. `send`
publishes one event per delivery of a new message after its transaction
commits, and the hub queues it only for subscribers of the recipient box
whose repo matches: an untagged delivery matches every repo (and no repo), a
tagged one only that repo.

The 200 response carries `X-Postoffice-Box` (BOX_HEADER) naming the
authenticated caller's box, so a client holding only a token learns whose it
is; `server.AuthMiddleware` adds the same header to every authenticated
`/mcp` response. A stream subscribes, writes a `: subscribed` comment, replays the box's
un-acked deliveries whose `notified_at` is NULL (oldest first), then writes
live events. Each event is one `data:` line of compact JSON with the header
keys of `mail.Event`, never parts. After an event is written, the delivery's
`notified_at` is set once, with a `notify` audit row, in one transaction. An
idle stream writes a comment every HEARTBEAT_SECONDS. Before each event and
each heartbeat the stream checks that the caller's credential is still
unrevoked, its box active and its box's door still the listener's, and ends
when it isn't, so push never outlives `postoffice admin revoke` or
`postoffice admin set-door`. On disconnect the subscriber leaves the hub and
the stream's store connection is closed.

Two limits bound the memory a box can hold. Each subscriber's queue holds at
most QUEUE_MAX_EVENTS unwritten events; a publish that finds it full drops
that subscriber, and its stream ends without writing anything more, so the
mail it never wrote keeps `notified_at` NULL and is replayed when the box
connects again. A box may hold at most MAX_STREAMS_PER_BOX streams at once;
one more is refused with 429 before it subscribes. Neither writes an audit
row.
"""

import json
from collections.abc import AsyncGenerator
from dataclasses import dataclass, field
from pathlib import Path

import anyio
from anyio.streams.memory import MemoryObjectReceiveStream, MemoryObjectSendStream
from starlette.responses import JSONResponse, Response, StreamingResponse
from starlette.types import Receive, Scope, Send

from postoffice import audit, auth, context, db, mail

EVENTS_PATH = "/events"
HEARTBEAT_SECONDS = 30.0
QUEUE_MAX_EVENTS = 100
MAX_STREAMS_PER_BOX = 16
SUBSCRIBED = b": subscribed\n\n"
HEARTBEAT = b": heartbeat\n\n"
BOX_HEADER = "X-Postoffice-Box"


@dataclass(eq=False)
class Subscriber:
    """One open stream: its box, its repo and its queue of events."""

    box_id: str
    repo_id: str | None
    send: MemoryObjectSendStream[mail.Event] = field(repr=False)
    receive: MemoryObjectReceiveStream[mail.Event] = field(repr=False)
    dropped: bool = False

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
        send, receive = anyio.create_memory_object_stream[mail.Event](QUEUE_MAX_EVENTS)
        subscriber = Subscriber(box_id, repo_id, send, receive)
        self.subscribers.append(subscriber)
        return subscriber

    def unsubscribe(self, subscriber: Subscriber) -> None:
        """Remove the subscriber and close its queue. A no-op once it is gone."""
        if subscriber in self.subscribers:
            self.subscribers.remove(subscriber)
        subscriber.send.close()
        subscriber.receive.close()

    def streams(self, box_id: str) -> int:
        """Return how many streams `box_id` holds open."""
        return sum(subscriber.box_id == box_id for subscriber in self.subscribers)

    def publish(self, deliveries: list[mail.DeliveryEvent]) -> None:
        """Queue each delivery's event for the subscribers it matches. Never blocks.

        A subscriber whose queue is full is dropped, so its stream ends.
        """
        for delivery in deliveries:
            for subscriber in list(self.subscribers):
                if subscriber.matches(delivery):
                    try:
                        subscriber.send.send_nowait(delivery["event"])
                    except anyio.WouldBlock:
                        subscriber.dropped = True
                        self.unsubscribe(subscriber)


def encode(event: mail.Event) -> bytes:
    """Return one SSE event: a single `data:` line of compact JSON."""
    data = json.dumps(event, separators=(",", ":"))
    return f"data: {data}\n\n".encode()


def live(home: Path, identity: context.Identity) -> bool:
    """Return whether the stream's credential is live, its box active and on its door."""
    conn = db.connect(home)
    try:
        return auth.credential_live(conn, identity.token_hash, identity.door)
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


def stream(home: Path, hub: Hub, identity: context.Identity) -> AsyncGenerator[bytes]:
    """Subscribe the caller now and return its SSE stream."""
    subscriber = hub.subscribe(identity.box_id, identity.repo_id)
    return feed(home, hub, identity, subscriber)


async def feed(
    home: Path, hub: Hub, identity: context.Identity, subscriber: Subscriber
) -> AsyncGenerator[bytes]:
    """Yield the subscriber's SSE stream: replay, then live events and heartbeats."""
    try:
        yield SUBSCRIBED
        conn = db.connect(home)
        try:
            replay = mail.pending_events(conn, identity.box_id, identity.repo_id)
        finally:
            conn.close()
        sent: set[str] = set()
        for event in replay:
            if subscriber.dropped or not live(home, identity):
                return
            sent.add(event["message_id"])
            yield encode(event)
            notify(home, identity.box_id, event["message_id"])
        while True:
            received: mail.Event | None = None
            try:
                with anyio.move_on_after(HEARTBEAT_SECONDS):
                    received = await subscriber.receive.receive()
            except anyio.ClosedResourceError:
                return
            if received is None:
                if subscriber.dropped or not live(home, identity):
                    return
                yield HEARTBEAT
                continue
            if received["message_id"] in sent:
                continue
            if subscriber.dropped or not live(home, identity):
                return
            sent.add(received["message_id"])
            yield encode(received)
            notify(home, identity.box_id, received["message_id"])
    finally:
        hub.unsubscribe(subscriber)


class EventStreamResponse(StreamingResponse):
    """An SSE response that frees its hub slot when it ends, even if never started."""

    def __init__(self, home: Path, hub: Hub, identity: context.Identity) -> None:
        self.hub = hub
        self.subscriber = hub.subscribe(identity.box_id, identity.repo_id)
        super().__init__(
            feed(home, hub, identity, self.subscriber),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", BOX_HEADER: identity.box_id},
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.hub.unsubscribe(self.subscriber)


def response(home: Path, hub: Hub, identity: context.Identity) -> Response:
    """Return the `/events` response for an authenticated caller.

    The count and the subscribe have no await between them, so concurrent
    connects can't push a box over MAX_STREAMS_PER_BOX.
    """
    if hub.streams(identity.box_id) >= MAX_STREAMS_PER_BOX:
        return JSONResponse({"error": "too many streams"}, status_code=429)
    return EventStreamResponse(home, hub, identity)
