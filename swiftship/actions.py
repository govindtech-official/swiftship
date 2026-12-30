from collections import Counter
from datetime import datetime, timezone

from .feed import make_feed
from .load import column_changes, from_text, held_row, load_batch, our_names, replay
from .parse import Unreadable
from .reconcile import reconcile
from .rules import plural

STATES = {
    "Approve dispute": "Dispute approved",
    "Mark resolved": "Resolved",
    "Escalate": "Escalated",
    "Reopen": "Open",
}


def log(con, who, action, order_id=None, note="", exception=None):
    con.execute(
        "INSERT INTO audit_log (at, who, action, new_state, exception_id, order_id, impact_cents, note) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (datetime.now(timezone.utc).isoformat(timespec="seconds"), who.strip() or "No name", action,
         STATES.get(action), exception["exception_id"] if exception else None, order_id,
         exception["impact_cents"] if exception else None, note.strip()))


def act(con, exception_id, action, who, note=""):
    x = con.execute("SELECT * FROM exceptions WHERE exception_id = ?", (exception_id,)).fetchone()
    with con:
        log(con, who, action, x["order_id"], note, x)
        con.execute("UPDATE exceptions SET state = ? WHERE exception_id = ?", (STATES[action], exception_id))


def shown(value):
    return "" if value is None else str(value)


def what_changed(old, new):
    if not isinstance(old, dict) or not isinstance(new, dict):
        return "damaged record typed in again"
    return ", ".join(f"{field} from '{shown(old.get(field))}' to '{shown(value)}'"
                     for field, value in new.items() if shown(old.get(field)) != shown(value))


def fix_record(con, quarantine_id, row, who, replace=False):
    """Returns the outcome and, if it is still bad, the reason."""
    old = con.execute("SELECT * FROM quarantine WHERE quarantine_id = ?", (quarantine_id,)).fetchone()
    try:
        with con:
            outcome = replay(con, quarantine_id, row, replace)
            changes = [what_changed(held_row(con, old), row), f"{old['source']} row {old['row_no']} {outcome}"]
            log(con, who, "Fix record", row["order_id"].strip().upper(), "; ".join(c for c in changes if c))
    except Unreadable as problem:
        return "quarantined", str(problem)
    reconcile(con)
    return outcome, None


def waiting_orders(con):
    for q in con.execute("SELECT * FROM quarantine WHERE source = 'erp' AND state = 'waiting'").fetchall():
        row = from_text(q["raw"])
        if isinstance(row, dict):
            yield q, row


def renamed_columns(con):
    """{missing column: (new columns in the same file, rows waiting)}"""
    found = {}
    for _, row in waiting_orders(con):
        missing, new = column_changes(our_names(con, "erp", row))
        for column in missing:
            names, rows = found.get(column, ([], 0))
            found[column] = (names + [c for c in new if c not in names], rows + 1)
    return found


def accept_column(con, theirs, ours, who):
    loaded = 0
    with con:
        con.execute("INSERT OR REPLACE INTO column_names VALUES ('erp', ?, ?)", (theirs, ours))
        for q, row in waiting_orders(con):
            if theirs not in row:
                continue
            try:
                replay(con, q["quarantine_id"], row)
                loaded += 1
            except Unreadable as problem:
                con.execute("UPDATE quarantine SET reason = ? WHERE quarantine_id = ?", (str(problem), q["quarantine_id"]))
        log(con, who, "Accept column name", note=f"{theirs} means {ours}, {plural(loaded, 'waiting order')} loaded")
    reconcile(con)
    return loaded


def push_feed(con):
    n = con.execute("SELECT COUNT(DISTINCT batch) FROM inbox WHERE batch LIKE 'feed-%'").fetchone()[0] + 1
    counts = Counter()
    for source, content in make_feed(n).items():
        counts.update(load_batch(con, source, content, f"feed-{n}"))
    reconcile(con)
    return n, counts
