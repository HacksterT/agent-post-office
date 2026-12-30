"""`postoffice glance`: what waits on Troy, and each agent box's mail, on one JSON line.

The line holds `in_line`, `flagged`, `to_sign`, `owed` and `to_answer`, then
`boxes`: one entry per active box but troy, in the window's `/api/boxes`
order, with its unopened, un-acked and overdue owed counts. Everything comes
from the window's own counter query (`window.counter_rows`), its owed counts
(`window.owed_summary`, as `/api/owed` gives them), its box list
(`window.active_boxes`) and `admin.list_certified`, so it matches what the
window shows. The store is opened only through the window's `mode=ro` helper: no audit row, no mode
change, no token, Keychain or server. The output holds integers, box ids and
display names, and no mail content.
"""

import json
import sqlite3
import sys
from contextlib import closing
from typing import Any

from postoffice import admin, config, window


def counts(conn: sqlite3.Connection) -> dict[str, Any]:
    """Return troy's letters in line, the unreviewed flagged letters, those to
    sign, the overdue owed replies agent boxes owe, the letters waiting on
    troy's answer, and each agent box's unopened, un-acked and overdue owed
    letters."""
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
    waiting = [row for row in rows if row["acked_at"] is None]
    owed = window.owed_summary(conn)
    boxes = [
        {
            "box_id": box_id,
            "display_name": display_name,
            "unopened": sum(
                1
                for row in waiting
                if row["recipient_box"] == box_id and row["read_at"] is None
            ),
            "count": sum(1 for row in waiting if row["recipient_box"] == box_id),
            "owed": owed.overdue.get(box_id, 0),
        }
        for box_id, display_name in window.active_boxes(conn)
        if box_id != "troy"
    ]
    return {
        "in_line": in_line,
        "flagged": len(flagged),
        "to_sign": len(admin.list_certified(conn)),
        "owed": window.owed_total(owed.overdue),
        "to_answer": owed.to_answer,
        "boxes": boxes,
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
