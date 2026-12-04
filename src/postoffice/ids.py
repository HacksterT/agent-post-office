"""Identifiers: ULIDs for rows, short ids a human can type, box and repo ids."""

import re
import secrets
import threading
import time

CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
SHORT_ALPHABET = "abcdefghijkmnopqrstuvwxyz"
NAME_PATTERN = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
ULID_PATTERN = re.compile(r"[0-7][0-9A-HJKMNP-TV-Z]{25}")

_lock = threading.Lock()
_last = 0


def new_ulid() -> str:
    """Return a 26-character ULID: 48-bit Unix ms timestamp, then 80 random bits.

    Monotonic: an id made in the same millisecond as the previous one (or after
    the clock steps back) is the previous id plus one, so ids sort in creation
    order.
    """
    global _last
    ms = time.time_ns() // 1_000_000
    with _lock:
        if ms <= _last >> 80:
            value = _last + 1
        else:
            value = ms << 80 | secrets.randbits(80)
        _last = value
    chars = []
    for _ in range(26):
        chars.append(CROCKFORD[value & 0x1F])
        value >>= 5
    return "".join(reversed(chars))


def short_id() -> str:
    """Return 5 random lowercase letters without 'l'."""
    return "".join(secrets.choice(SHORT_ALPHABET) for _ in range(5))


def valid_name(value: str) -> bool:
    """Return whether `value` is a valid box or repo id: ^[a-z0-9][a-z0-9_-]{0,63}$."""
    return NAME_PATTERN.fullmatch(value) is not None


def valid_ulid(value: str) -> bool:
    """Return whether `value` is a ULID: 26 uppercase Crockford chars, 0-7 first."""
    return ULID_PATTERN.fullmatch(value) is not None
