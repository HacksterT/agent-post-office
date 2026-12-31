"""`postoffice relay`: push one box's new mail to its agent's webhook.

The relay is a long-running client for agents with no MCP channel, such as
GrokBot (a routine webhook with a bearer key) and Hermes (a gateway route
signed with HMAC). It follows the server's `GET /events` stream as one box,
through the shim's `follow_events` and its backoff, and POSTs one
header-only JSON event per new letter to the webhook named in the secret
file. It sends no repo headers, so it follows only the box's untagged mail.

Start-up refuses, each with one fixed line on stderr and exit 2: the `troy`
box; a `--server` other than the configured URL; a configured URL off this
machine; an unusable secret file; a secret file with the wrong shape or a
refused webhook URL; and no token. Nothing is read or connected past the
first refusal.

The token alone decides whose mail `/events` streams, whatever
`$POSTOFFICE_BOX` says, so every stream that opens with 200 is checked
before any of its events is passed on: the server names the token's box in
the `X-Postoffice-Box` header. A `troy` box, or a missing or invalid header
(an older server), ends the relay with one fixed line on stderr and exit 2,
with no webhook POST.

The first new letter with no window open is POSTed at once and opens a
`WINDOW_SECONDS` window; letters inside it are held, and when it ends the
latest held one is POSTed with the number held as `count`. A failed POST is
retried after each of `RETRY_DELAYS_SECONDS`, then dropped; the letter stays
in the box. A dropped wake hands one `wake_dropped` alert (headers only) to
the relay's own `alerts.Alerter`, which runs `$POSTOFFICE_ALERT_COMMAND`
in a worker thread under the server alerter's rules and 5-minute collapse,
without `POSTOFFICE_TOKEN` in its environment; a failed run prints one
fixed line and writes no store. Nothing more is done for the letter.

A start-up refusal, a stream refusal and a 401 from `/events` each raise one
`relay_down` alert naming only the box, through the same rules: a start-up
or stream refusal runs the command once, synchronously, before exit 2, and
a 401 hands the alert to the running alerter while the relay keeps
retrying. The marker `~/.config/postoffice/<box>.relay-down` (mode 0600,
under the token file's folder checks) holds the fixed id of the failure
last alerted for, so launchd's restarts don't repeat the alert; the same
failure alerts once, a different one alerts again, and an accepted stream
that opens with 200 deletes the marker. An unusable marker or folder, or an
invalid box id, raises no alert. With `$POSTOFFICE_ALERT_COMMAND` unset or
empty nothing is run and no marker is touched.
Stderr gets one fixed line per state change and never the webhook URL, the
key, the secret file path, the token or the server URL; stdout stays
empty. The relay reads no `.env` and no data home, makes no tool call, and
once started exits only on a refused stream.
"""

import argparse
import contextlib
import hashlib
import hmac
import json
import logging
import math
import os
import stat
import sys
import tempfile
import time
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlsplit

import anyio
import httpx
from anyio.streams.memory import MemoryObjectReceiveStream, MemoryObjectSendStream

from postoffice import alerts, client, db, ids, shim, token

PREFIX = "postoffice relay: "
WINDOW_SECONDS = 60
MESSAGE_IDS_MAX = 50
WEBHOOK_TIMEOUT_SECONDS = 10
RETRY_DELAYS_SECONDS = (5, 20)
SECRET_FILE_MAX_BYTES = 4096
# How often held letters are checked for a window that has ended.
TICK_SECONDS = 0.5
AUTH_SCHEMES = ("bearer", "hmac-v2")
# The `/events` response header naming the token's box (events.BOX_HEADER).
BOX_HEADER = "X-Postoffice-Box"
TROY_TOKEN = "refusing a troy token: the relay never relays troy's mail"
NO_BOX = "refusing the stream: the server did not name the token's box"
UNUSABLE = (
    "the secret file is unusable: it must be a regular file you own with mode"
    " 0600, at most 4096 bytes of UTF-8 JSON"
)
BAD_SHAPE = "the secret file must hold exactly url, key and auth (bearer or hmac-v2)"
BAD_URL = "the webhook url must be https://, or http:// to 127.0.0.1, ::1 or localhost"
# The `relay_down` marker, `<box>.relay-down` in the token file folder.
MARKER_SUFFIX = ".relay-down"
MARKER_MAX_BYTES = 64
# The failure id of each stream refusal.
STREAM_FAILURES = {TROY_TOKEN: "stream_troy", NO_BOX: "stream_no_box"}


class Failed(Exception):
    """A start-up refusal: the fixed text after `postoffice relay: ` and its failure id."""

    def __init__(self, text: str, failure: str):
        super().__init__(text)
        self.failure = failure


@dataclass(frozen=True)
class Webhook:
    """Where and how to POST: the secret file's contents."""

    url: str
    key: str
    auth: str


@dataclass(frozen=True)
class Event:
    """The header fields of one `/events` event that the relay passes on."""

    message_id: str
    thread_id: str | None
    sender_box: str
    kind: str
    repo_id: str | None
    response_expected: bool | None


@dataclass(frozen=True)
class Post:
    """One POST that is due: the latest letter, the ids it covers and the count."""

    event: Event
    message_ids: list[str]
    count: int


def say(text: str) -> None:
    print(f"{PREFIX}{text}", file=sys.stderr, flush=True)


def read_secret_file(path: str) -> str:
    """Return the secret file's text, or raise Failed(UNUSABLE).

    The file is opened without following a symlink and without blocking,
    and must be a regular file owned by the user with no group or other bits
    and at most `SECRET_FILE_MAX_BYTES` by `fstat`. Reads stop at that many
    bytes in total, and the bytes must be strict UTF-8.
    """
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_mode & 0o077
                or info.st_size > SECRET_FILE_MAX_BYTES
            ):
                raise Failed(UNUSABLE, "secret_unusable")
            chunks = []
            size = 0
            while size < SECRET_FILE_MAX_BYTES and (
                chunk := os.read(fd, SECRET_FILE_MAX_BYTES - size)
            ):
                chunks.append(chunk)
                size += len(chunk)
        finally:
            os.close(fd)
        return b"".join(chunks).decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        raise Failed(UNUSABLE, "secret_unusable") from exc


def parse_secret(text: str) -> Webhook:
    """Return the webhook in the secret file's text, or raise Failed."""
    try:
        secret = json.loads(text)
    except ValueError as exc:
        raise Failed(BAD_SHAPE, "secret_shape") from exc
    if not isinstance(secret, dict) or set(secret) != {"url", "key", "auth"}:
        raise Failed(BAD_SHAPE, "secret_shape")
    url, key, auth = secret["url"], secret["key"], secret["auth"]
    if not (
        isinstance(url, str)
        and isinstance(key, str)
        and key
        and all("!" <= char <= "~" for char in key)
        and auth in AUTH_SCHEMES
    ):
        raise Failed(BAD_SHAPE, "secret_shape")
    if not webhook_url_ok(url):
        raise Failed(BAD_URL, "secret_url")
    return Webhook(url, key, auth)


def webhook_url_ok(url: str) -> bool:
    """Return whether `url` is https://, or http:// to a loopback host, with no userinfo."""
    if any(char.isspace() or unicodedata.category(char) == "Cc" for char in url):
        return False
    try:
        parts = urlsplit(url)
        host = parts.hostname
        # Reading the port raises ValueError for one out of range or not a number.
        _ = parts.port
    except ValueError:
        return False
    if "@" in parts.netloc:
        return False
    if parts.scheme == "https":
        return bool(host)
    return parts.scheme == "http" and host in client.LOOPBACK_HOSTS


def parse_event(data: str) -> Event | None:
    """Return the event in one `/events` data block, or None for a malformed one."""
    try:
        event = json.loads(data)
    except ValueError:
        return None
    if not isinstance(event, dict):
        return None
    message_id = event.get("message_id")
    sender_box = event.get("sender_box")
    kind = event.get("kind")
    if not (
        isinstance(message_id, str)
        and isinstance(sender_box, str)
        and isinstance(kind, str)
    ):
        return None
    thread_id = event.get("thread_id")
    repo_id = event.get("repo_id")
    response_expected = event.get("response_expected")
    return Event(
        message_id,
        thread_id if isinstance(thread_id, str) else None,
        sender_box,
        kind,
        repo_id if isinstance(repo_id, str) else None,
        response_expected if isinstance(response_expected, bool) else None,
    )


class Collapser:
    """Dedup and the one-POST-per-window rule. Lives on one event loop."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self.seen: set[str] = set()
        # POSTs due now, in the order they became due.
        self.due: list[Post] = []
        # When the open window ends, or None with no window open.
        self.window_end: float | None = None
        self.held: Event | None = None
        self.held_ids: list[str] = []
        self.held_count = 0

    def hand_in(self, event: Event) -> None:
        """Make a new letter due at once, or hold it while a window is open."""
        if event.message_id in self.seen:
            return
        self.seen.add(event.message_id)
        now = self.clock()
        self._roll(now)
        if self.window_end is None:
            self.due.append(Post(event, [event.message_id], 1))
            self.window_end = now + WINDOW_SECONDS
        else:
            self.held = event
            self.held_count += 1
            if len(self.held_ids) < MESSAGE_IDS_MAX:
                self.held_ids.append(event.message_id)

    def _roll(self, now: float) -> None:
        """Close an ended window, making its latest held letter due."""
        if self.window_end is None or now < self.window_end:
            return
        if self.held is None:
            self.window_end = None
            return
        self.due.append(Post(self.held, self.held_ids, self.held_count))
        self.held = None
        self.held_ids = []
        self.held_count = 0
        self.window_end = now + WINDOW_SECONDS

    def take_due(self) -> list[Post]:
        """Return and clear the POSTs due now, closing an ended window first."""
        self._roll(self.clock())
        due, self.due = self.due, []
        return due


def payload(box: str, post: Post) -> dict[str, Any]:
    """Return the JSON object POSTed for `post`: headers only, never content."""
    event = post.event
    return {
        "event": "postoffice_mail",
        "box": box,
        "message_id": event.message_id,
        "thread_id": event.thread_id,
        "message_ids": post.message_ids,
        "sender_box": event.sender_box,
        "kind": event.kind,
        "repo_id": event.repo_id,
        "response_expected": event.response_expected,
        "at": db.utc_now(),
        "count": post.count,
    }


def signed_headers(webhook: Webhook, body: bytes) -> dict[str, str]:
    """Return the request headers for one attempt, signing `body` for hmac-v2."""
    headers = {"Content-Type": "application/json"}
    if webhook.auth == "bearer":
        headers["Authorization"] = f"Bearer {webhook.key}"
    else:
        timestamp = str(int(time.time()))
        signature = hmac.new(
            webhook.key.encode(), f"{timestamp}.".encode() + body, hashlib.sha256
        ).hexdigest()
        headers["X-Webhook-Timestamp"] = timestamp
        headers["X-Webhook-Signature-V2"] = signature
    return headers


async def attempt(webhook: Webhook, body: bytes) -> int | None:
    """POST `body` once; return the status, or None when there was no answer.

    A new client per attempt keeps no cookies; redirects are not followed and
    proxy variables are ignored. The response body is never read.
    """
    try:
        with anyio.fail_after(WEBHOOK_TIMEOUT_SECONDS):
            async with (
                httpx.AsyncClient(
                    timeout=WEBHOOK_TIMEOUT_SECONDS,
                    trust_env=False,
                    follow_redirects=False,
                ) as http,
                http.stream(
                    "POST",
                    webhook.url,
                    content=body,
                    headers=signed_headers(webhook, body),
                ) as response,
            ):
                return response.status_code
    # Timeouts, transport errors and bad URLs alike are no answer.
    except Exception:  # noqa: BLE001
        return None


async def deliver(webhook: Webhook, box: str, post: Post) -> bool:
    """POST one due letter, retrying after each of RETRY_DELAYS_SECONDS, then drop it.

    Returns whether an attempt succeeded.
    """
    body = json.dumps(payload(box, post)).encode()
    for delay in (0, *RETRY_DELAYS_SECONDS):
        if delay:
            await anyio.sleep(delay)
        status = await attempt(webhook, body)
        if status is not None and 200 <= status < 300:
            return True
        say(
            "webhook failed (no answer)"
            if status is None
            else f"webhook failed (HTTP {status})"
        )
    say("webhook event dropped")
    return False


def relay_alerter() -> alerts.Alerter:
    """Return an alerter with no store whose command never sees the box token."""
    return alerts.Alerter(
        None,
        on_failed=lambda alert, detail: say("alert failed"),
        withheld_env=("POSTOFFICE_TOKEN",),
    )


def open_marker_folder(create: bool) -> tuple[Path, int] | None:
    """Return the token file folder and a descriptor for it, or None.

    The folder is opened without following a symlink and must be owned by
    the user and not writable by group or other, as for the token file. With
    `create`, a missing folder is created at 0700 with its parents; an
    existing one is never chmodded. No home folder, a failed check or any
    OSError gives None.
    """
    try:
        folder = token.token_dir()
    except RuntimeError:
        return None
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    try:
        try:
            dir_fd = os.open(folder, flags)
        except FileNotFoundError:
            if not create:
                return None
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            dir_fd = os.open(folder, flags)
    except OSError:
        return None
    try:
        info = os.fstat(dir_fd)
    except OSError:
        info = None
    if info is None or info.st_uid != os.getuid() or info.st_mode & 0o022:
        os.close(dir_fd)
        return None
    return folder, dir_fd


def read_marker(name: str, dir_fd: int) -> str | None:
    """Return the marker's first line, `""` for a missing marker, or None if unusable.

    The marker is opened relative to `dir_fd` without following a symlink
    and without blocking, and must be a regular file owned by the user with
    no group or other bits and at most `MARKER_MAX_BYTES` by `fstat`; reads
    stop at that many bytes, and the bytes must be strict UTF-8.
    """
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
    except FileNotFoundError:
        return ""
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
            or info.st_size > MARKER_MAX_BYTES
        ):
            return None
        chunks = []
        size = 0
        while size < MARKER_MAX_BYTES and (
            chunk := os.read(fd, MARKER_MAX_BYTES - size)
        ):
            chunks.append(chunk)
            size += len(chunk)
        text = b"".join(chunks).decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    finally:
        os.close(fd)
    return text.split("\n", 1)[0]


def write_marker(path: Path, failure: str) -> None:
    """Write `failure` and a newline to `path` at 0600 by atomic replace."""
    fd, temp = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="ascii") as file:
            file.write(failure + "\n")
        os.replace(temp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(temp)
        raise


def relay_down(box: str, failure: str) -> alerts.Alert | None:
    """Return the `relay_down` alert to deliver for `failure`, or None.

    None, with nothing opened, when `$POSTOFFICE_ALERT_COMMAND` is unset or
    empty or `box` is not a valid box id; None, with nothing written, when
    the folder or the marker is unusable or the marker already names
    `failure`. Otherwise `failure` is written to the marker first, and a
    failed write gives None.
    """
    if not os.environ.get(alerts.COMMAND_VAR) or not ids.valid_name(box):
        return None
    opened = open_marker_folder(create=True)
    if opened is None:
        return None
    folder, dir_fd = opened
    name = f"{box}{MARKER_SUFFIX}"
    try:
        current = read_marker(name, dir_fd)
    finally:
        os.close(dir_fd)
    if current is None or current == failure:
        return None
    try:
        write_marker(folder / name, failure)
    except OSError:
        return None
    return alerts.Alert("relay_down", None, None, [box], None, None, [])


def clear_marker(box: str) -> None:
    """Delete the box's marker, when the command is set and the folder is usable."""
    if not os.environ.get(alerts.COMMAND_VAR) or not ids.valid_name(box):
        return
    opened = open_marker_folder(create=False)
    if opened is None:
        return
    _, dir_fd = opened
    try:
        with contextlib.suppress(OSError):
            os.unlink(f"{box}{MARKER_SUFFIX}", dir_fd=dir_fd)
    finally:
        os.close(dir_fd)


def alert_now(box: str, failure: str) -> None:
    """Deliver the `relay_down` alert for `failure` once, now, before exit."""
    alert = relay_down(box, failure)
    if alert is not None:
        once = relay_alerter()
        once.hand_in(alert)
        once.dispatch()


class Relay:
    """One relay's state: the collapse window and the queue of due POSTs."""

    def __init__(
        self, webhook: Webhook, box: str, clock: Callable[[], float] = time.monotonic
    ):
        self.webhook = webhook
        self.box = box
        self.collapser = Collapser(clock)
        self.outbox: MemoryObjectSendStream[Post]
        self.inbox: MemoryObjectReceiveStream[Post]
        self.outbox, self.inbox = anyio.create_memory_object_stream[Post](math.inf)
        # The fixed text of the stream refusal that ended the relay, if any.
        self.refusal: str | None = None
        # Its own alerter: no store, and the box token never reaches the command.
        self.alerter = relay_alerter()

    def accept(self, headers: httpx.Headers) -> bool:
        """Return whether a 200 stream's box may be relayed, noting the refusal if not."""
        box = headers.get(BOX_HEADER)
        if box == "troy":
            self.refusal = TROY_TOKEN
        elif box is None or not ids.valid_name(box):
            self.refusal = NO_BOX
        return self.refusal is None

    def on_open(self) -> None:
        """Note an accepted stream: print `connected` and clear the marker."""
        say("connected")
        clear_marker(self.box)

    def token_refused(self) -> None:
        """Hand the alerter one `relay_down` alert for a 401, unless already alerted."""
        alert = relay_down(self.box, "token_refused")
        if alert is not None:
            self.alerter.hand_in(alert)

    async def on_data(self, data: str) -> None:
        """Hand one event to the collapser; never waits on a POST."""
        event = parse_event(data)
        if event is not None:
            self.collapser.hand_in(event)
            self.flush()

    def flush(self) -> None:
        for post in self.collapser.take_due():
            self.outbox.send_nowait(post)

    async def tick(self) -> None:
        """Make held letters due when their window ends, until cancelled."""
        while True:
            await anyio.sleep(TICK_SECONDS)
            self.flush()

    async def send_all(self) -> None:
        """POST due letters one at a time, in the order they became due."""
        async for post in self.inbox:
            if not await deliver(self.webhook, self.box, post):
                self.wake_dropped(post)

    def wake_dropped(self, post: Post) -> None:
        """Hand the alerter one `wake_dropped` alert naming the post's latest letter."""
        if not os.environ.get(alerts.COMMAND_VAR):
            return
        event = post.event
        self.alerter.hand_in(
            alerts.Alert(
                "wake_dropped",
                event.message_id,
                event.sender_box,
                [self.box],
                event.kind,
                event.repo_id,
                [],
            )
        )

    async def run(self, events_url: str, headers: dict[str, str]) -> str | None:
        """Follow `/events` and relay its letters until a stream is refused.

        Returns the refusal's fixed text once `accept` refuses a stream, after
        cancelling the POST, tick and alerter tasks.
        """
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(self.send_all)
            tasks.start_soon(self.tick)
            tasks.start_soon(self.alerter.dispatch_forever)
            await shim.follow_events(
                events_url,
                headers,
                self.on_data,
                on_open=self.on_open,
                on_end=lambda: say("stream lost"),
                accept=self.accept,
                on_unauthorized=self.token_refused,
            )
            tasks.cancel_scope.cancel()
        return self.refusal


def start(server: str | None, secret_file: str) -> tuple[str, dict[str, str], Webhook]:
    """Run the start-up checks in order; return the events URL, headers and webhook.

    Raises Failed with the fixed text of the first check that fails.
    """
    # The relay never relays troy's mail.
    if token.box_id() == "troy":
        raise Failed(
            "refusing the troy box: the relay never relays troy's mail", "troy_box"
        )
    url = os.environ.get("POSTOFFICE_URL") or shim.DEFAULT_URL
    if server is not None and shim.strip_userinfo(server) != shim.strip_userinfo(url):
        raise Failed(
            "refusing --server: it is not the configured server URL", "other_server"
        )
    if not client.loopback(url):
        raise Failed(
            "refusing to send the token to a server off this machine",
            "server_off_machine",
        )
    webhook = parse_secret(read_secret_file(secret_file))
    token_value = token.load_token()
    if token_value is None:
        box = token.box_id()
        hint = (
            f"postoffice admin issue-token {box} --keychain"
            if box
            else "set POSTOFFICE_BOX"
        )
        raise Failed(
            f"no token (set POSTOFFICE_TOKEN, or run: {hint})",
            "no_token",
        )
    events_url = urljoin(shim.strip_userinfo(url), "events")
    return events_url, {"Authorization": f"Bearer {token_value}"}, webhook


def main(args: argparse.Namespace) -> int:
    """Run `postoffice relay`: exit 2 on a start-up or stream refusal."""
    # Transport errors are logged with text that may name a URL; none may
    # reach stderr.
    logging.disable(logging.CRITICAL)
    try:
        events_url, headers, webhook = start(args.server, args.secret_file)
    except Failed as failure:
        say(str(failure))
        alert_now(token.box_id(), failure.failure)
        return 2
    relay = Relay(webhook, token.box_id())
    refusal = anyio.run(relay.run, events_url, headers)
    if refusal is None:
        return 0
    say(refusal)
    alert_now(relay.box, STREAM_FAILURES[refusal])
    return 2
