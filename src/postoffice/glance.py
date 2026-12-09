"""`postoffice glance`: what waits on Troy, as three counts on one JSON line.

The counts come from the window's own counter query (`window.counter_rows`)
and `admin.list_certified`, so they match what the window shows. The store is
opened only through the window's `mode=ro` helper: no audit row, no mode
change, no token, Keychain or server. The output holds the three integers and
no mail content.
"""

import json
import sqlite3
import sys
from contextlib import closing

from postoffice import admin, config, window


def counts(conn: sqlite3.Connection) -> dict[str, int]:
    """Return troy's letters in line, the unreviewed flagged letters and those to sign."""
    rows = [dict(zip(window.COUNTER_KEYS, row)) for row in window.counter_rows(conn)]
    # syncColumn: troy's column counts its rows not yet acked.
    in_line = sum(
        1 for row in rows if row["recipient_box"] == "troy" and row["acked_at"] is None
    )
    # syncFlagged: each flagged letter with no review mark, once per message id.
    flagged = {
        row["message_id"]
        for row in rows
        if row["status"] == "flagged" and row["mark"] is None
    }
    return {
        "in_line": in_line,
        "flagged": len(flagged),
        "to_sign": len(admin.list_certified(conn)),
    }


def main() -> int:
    """Print the counts for the data home's store; exit 1 when it has none."""
    home = config.store_home()
    if not (home / "postoffice.db").is_file():
        print(f"postoffice: no post office store at {home}", file=sys.stderr)
        return 1
    with closing(window.read_only(home)) as conn:
        found = counts(conn)
    print(json.dumps(found))
    return 0
