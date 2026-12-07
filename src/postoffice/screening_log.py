"""The postmaster's screening log, Troy's review marks and the strictness stats.

Backs the local `postoffice postmaster log`, `review` and `stats` commands;
never MCP or the window. It reads only headers, verdicts, audit rows and the
doors, never a letter's summary, parts or files, and logs nothing. `log` and
`stats` write nothing; `review` writes its mark and one audit row.
"""

import json
import math
import sqlite3
import statistics
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from postoffice import audit, db

MARKS = ("agree", "too-strict", "too-lenient")
STATUSES = ("clear", "flagged", "unscreened", "certified", "released", "rejected")
HELD_STATUSES = ("certified", "released", "rejected")
DOORS = ("internal", "tunnel")
NOTE_MAX = 200
LOG_FIELDS = (
    "screened_at",
    "message_id",
    "sender",
    "recipients",
    "door",
    "kind",
    "status",
    "held",
    "decision",
    "rules",
    "latency_ms",
    "rules_sha8",
    "model",
    "mark",
    "reason",
    "note",
)
DECISION_ACTIONS = {"released": "postmaster_release", "rejected": "postmaster_reject"}
AUDIT_ACTIONS = (
    "postmaster_screen",
    "postmaster_certified",
    *DECISION_ACTIONS.values(),
)

# A letter is screened when its row is past `queued` and the postmaster left
# a verdict or a certification in the audit log; `s` is its screenings row.
SCREENED = (
    "s.status != 'queued' AND EXISTS (SELECT 1 FROM audit_log a"
    " WHERE a.message_id = s.message_id"
    " AND a.action IN ('postmaster_screen', 'postmaster_certified'))"
)
# Whether the sender or any recipient of `m` is on the tunnel door now.
TUNNEL = (
    "EXISTS (SELECT 1 FROM boxes b WHERE b.door = 'tunnel' AND (b.box_id ="
    " m.sender_box OR b.box_id IN (SELECT recipient_box FROM deliveries d"
    " WHERE d.message_id = m.message_id)))"
)


class Refused(Exception):
    """A review refused; the message is shown to the owner as is."""


@dataclass
class Entry:
    """One screened letter as the log shows it; fields in LOG_FIELDS order."""

    screened_at: str | None
    message_id: str
    sender: str
    recipients: list[str]
    door: str
    kind: str
    status: str
    held: str | None
    decision: str | None
    rules: list[str]
    latency_ms: int | None
    rules_sha8: str | None
    model: str | None
    mark: str | None
    reason: str | None
    note: str | None

    def fields(self) -> dict[str, Any]:
        return {name: getattr(self, name) for name in LOG_FIELDS}


@dataclass
class AuditRow:
    id: int
    at: str
    action: str
    detail: dict[str, str]


def parse_detail(detail: str | None) -> dict[str, str]:
    """Split an audit detail of space-separated `key=value` pairs."""
    pairs = (item.partition("=") for item in (detail or "").split())
    return {key: value for key, _, value in pairs}


def held_verdict(status: str, rows: list[AuditRow]) -> str | None:
    """The verdict that held a Certified letter, or None for any other status."""
    if status not in HELD_STATUSES:
        return None
    bound = math.inf
    if status in DECISION_ACTIONS:
        decided = [row.id for row in rows if row.action == DECISION_ACTIONS[status]]
        if decided:
            bound = min(decided)
    screens = [
        row for row in rows if row.action == "postmaster_screen" and row.id < bound
    ]
    if screens:
        return screens[-1].detail.get("status")
    certified = [row for row in rows if row.action == "postmaster_certified"]
    return certified[0].detail.get("cause") if certified else None


def entries(conn: sqlite3.Connection) -> list[Entry]:
    """Every screened letter, newest screened first, ties by message id descending."""
    audits: dict[str, list[AuditRow]] = defaultdict(list)
    placeholders = ",".join("?" * len(AUDIT_ACTIONS))
    for row_id, at, action, message_id, detail in conn.execute(
        "SELECT id, at, action, message_id, detail FROM audit_log"
        f" WHERE message_id IS NOT NULL AND action IN ({placeholders}) ORDER BY id",
        AUDIT_ACTIONS,
    ):
        audits[message_id].append(AuditRow(row_id, at, action, parse_detail(detail)))
    result = []
    for (
        message_id,
        sender,
        kind,
        tunnel,
        status,
        rules,
        reason,
        rules_sha256,
        model,
        screened_at,
        mark,
        note,
    ) in conn.execute(
        f"SELECT m.message_id, m.sender_box, m.kind, {TUNNEL}, s.status, s.rules,"
        " s.reason, s.rules_sha256, s.model, s.screened_at, r.mark, r.note"
        " FROM screenings s JOIN messages m ON m.message_id = s.message_id"
        " LEFT JOIN screening_reviews r ON r.message_id = s.message_id"
        f" WHERE {SCREENED}"
    ).fetchall():
        rows = audits[message_id]
        certified = [row.at for row in rows if row.action == "postmaster_certified"]
        screens = [row for row in rows if row.action == "postmaster_screen"]
        latency = screens[-1].detail.get("latency_ms") if screens else None
        recipients = sorted(
            box if box_repo is None else f"{box}@{box_repo}"
            for box, box_repo in conn.execute(
                "SELECT recipient_box, recipient_repo FROM deliveries"
                " WHERE message_id = ?",
                (message_id,),
            )
        )
        result.append(
            Entry(
                screened_at=(
                    screened_at
                    if screened_at is not None
                    else min(certified, default=None)
                ),
                message_id=message_id,
                sender=sender,
                recipients=recipients,
                door="tunnel" if tunnel else "internal",
                kind=kind,
                status=status,
                held=held_verdict(status, rows),
                decision=status if status in DECISION_ACTIONS else None,
                rules=[] if rules is None else json.loads(rules),
                latency_ms=None if latency is None else int(latency),
                rules_sha8=None if rules_sha256 is None else rules_sha256[:8],
                model=model,
                mark=mark,
                reason=reason,
                note=note,
            )
        )
    result.sort(key=lambda entry: (entry.screened_at or "", entry.message_id))
    result.reverse()
    return result


def select(
    found: list[Entry],
    *,
    since: str | None = None,
    status: str | None = None,
    rule: str | None = None,
    door: str | None = None,
    limit: int | None = None,
) -> list[Entry]:
    """Keep the entries matching every filter given; `since` is `YYYY-MM-DD` UTC."""
    kept = [
        entry
        for entry in found
        if (since is None or (entry.screened_at or "")[:10] >= since)
        and (status is None or entry.status == status)
        and (rule is None or rule in entry.rules)
        and (door is None or entry.door == door)
    ]
    return kept if limit is None else kept[:limit]


def escape(value: str) -> str:
    """The ASCII JSON string escape of `value`, without the surrounding quotes."""
    return json.dumps(value)[1:-1]


def text_value(value: object) -> str:
    if value is None or value == "" or value == []:
        return "-"
    if isinstance(value, list):
        return ",".join(escape(str(item)) for item in value)
    if isinstance(value, str):
        return escape(value)
    return str(value)


def log_line(entry: Entry) -> str:
    """One tab-separated line; every string escaped, so the letter stays on one line."""
    return "\t".join(text_value(value) for value in entry.fields().values())


def json_line(fields: dict[str, Any]) -> str:
    return json.dumps(fields, separators=(",", ":"))


def rule_order(rule: str) -> tuple[float, str]:
    number = rule[1:]
    return (int(number) if number.isdigit() else math.inf, rule)


def p95(latencies: list[int]) -> int:
    """The nearest-rank 95th percentile of a non-empty list."""
    return sorted(latencies)[math.ceil(0.95 * len(latencies)) - 1]


def stats(found: list[Entry]) -> list[dict[str, Any]]:
    """One dict per rules-hash group and door, groups oldest first, internal first."""
    groups: dict[str | None, list[Entry]] = defaultdict(list)
    for entry in sorted(found, key=lambda entry: entry.screened_at or ""):
        groups[entry.rules_sha8].append(entry)
    lines = []
    for sha8, group in groups.items():
        for door in DOORS:
            letters = [entry for entry in group if entry.door == door]
            if not letters:
                continue
            counts: dict[str, int] = defaultdict(int)
            for entry in letters:
                for rule in set(entry.rules):
                    counts[rule] += 1
            latencies = [
                entry.latency_ms
                for entry in letters
                if entry.latency_ms is not None and entry.latency_ms > 0
            ]
            flagged = sum(
                entry.status == "flagged" or entry.held == "flagged"
                for entry in letters
            )
            marks = [entry.mark for entry in letters]
            lines.append(
                {
                    "rules_sha8": sha8,
                    "door": door,
                    "screened": len(letters),
                    **{
                        status: sum(entry.status == status for entry in letters)
                        for status in STATUSES
                    },
                    "flag_rate": round(flagged / len(letters), 3),
                    "rules": {
                        rule: counts[rule] for rule in sorted(counts, key=rule_order)
                    },
                    "latency_median_ms": (
                        statistics.median_low(latencies) if latencies else None
                    ),
                    "latency_p95_ms": p95(latencies) if latencies else None,
                    "reviewed": sum(mark is not None for mark in marks),
                    "agree": marks.count("agree"),
                    "too_strict": marks.count("too-strict"),
                    "too_lenient": marks.count("too-lenient"),
                    "held_then_released": sum(
                        entry.status == "released"
                        and entry.held == "flagged"
                        and entry.mark != "agree"
                        for entry in letters
                    ),
                }
            )
    return lines


def stats_line(line: dict[str, Any]) -> str:
    """`key=value` pairs joined by tabs; a null is `none`, rules `R1:2,R4:1` or `-`."""
    pairs = []
    for key, value in line.items():
        if key == "rules":
            text = ",".join(f"{escape(rule)}:{n}" for rule, n in value.items()) or "-"
        elif value is None:
            text = "none"
        elif isinstance(value, str):
            text = escape(value)
        else:
            text = str(value)
        pairs.append(f"{key}={text}")
    return "\t".join(pairs)


def review(
    conn: sqlite3.Connection,
    message_id: str,
    mark: str,
    note: str | None,
    *,
    via: str | None = None,
) -> None:
    """Store Troy's mark on a screened letter and audit it, in the caller's transaction.

    Replaces any earlier review whole. The `postmaster_review` row holds the
    mark only, never the note; `via` is added to its detail as ` via=<via>`.
    """
    found = conn.execute(
        "SELECT 1 FROM messages WHERE message_id = ?", (message_id,)
    ).fetchone()
    if found is None:
        raise Refused("message not found")
    screened = conn.execute(
        f"SELECT 1 FROM screenings s WHERE s.message_id = ? AND {SCREENED}",
        (message_id,),
    ).fetchone()
    if screened is None:
        raise Refused("the letter has no verdict to review")
    conn.execute(
        "INSERT OR REPLACE INTO screening_reviews (message_id, mark, note, reviewed_at)"
        " VALUES (?, ?, ?, ?)",
        (message_id, mark, note, db.utc_now()),
    )
    detail = f"mark={mark}" if via is None else f"mark={mark} via={via}"
    audit.record(conn, None, "postmaster_review", message_id, detail)
