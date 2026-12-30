import csv
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import NamedTuple

from . import parse
from .parse import Unreadable
from .rules import USD_PER_UNIT, round_cents

FILES = {"erp": "erp_orders", "tracking": "tracking_events", "billing": "invoices"}
TABLES = {"erp": ("orders", "order_id"), "tracking": ("events", "event_id"), "billing": ("invoices", "invoice_id")}
FIELDS = {
    "erp": ("order_id", "customer", "customer_tier", "carrier_code", "order_date", "promised_date",
            "order_value_usd", "contract_rate_usd", "status"),
    "tracking": ("event_id", "order_id", "carrier_code", "status", "event_time", "location", "note"),
    "billing": ("invoice_id", "order_id", "carrier_code", "type", "amount", "currency", "invoice_date"),
}
OBJECT = re.compile(r'\{\s*["}]')
GAPS = " \t\r\n,[]"


def clean_order(row):
    missing, new = column_changes(row)
    if missing:
        raise Unreadable(f"column {', '.join(missing)} is not in the file"
                         + (f", but {', '.join(new)} is new" if new else ""))
    status = parse.text(row, "status").title()
    if status not in ("Active", "Cancelled"):
        raise Unreadable(f"status '{status}' is not Active or Cancelled")
    ordered, promised = parse.date(row, "order_date"), parse.date(row, "promised_date")
    if promised < ordered:
        raise Unreadable(f"promised_date {promised} is before order_date {ordered}")
    carrier = parse.carrier(row)
    return {
        "order_id": parse.order_id(row),
        "customer": parse.text(row, "customer"),
        "tier": parse.tier(row),
        "carrier": carrier,
        "carrier_source": "ERP" if carrier else "missing",
        "order_date": ordered.isoformat(),
        "promised_date": promised.isoformat(),
        "value_cents": round_cents(parse.amount(row, "order_value_usd") * 100),
        "contract_cents": round_cents(parse.amount(row, "contract_rate_usd") * 100),
        "status": status,
    }


def clean_event(row):
    return {
        "event_id": parse.text(row, "event_id").upper(),
        "order_id": parse.order_id(row),
        "carrier": parse.carrier(row),
        "status": parse.status(row),
        "event_time": parse.timestamp(row, "event_time").isoformat(),
        "location": str(row.get("location") or ""),
        "note": str(row.get("note") or ""),
    }


def clean_invoice(row):
    kind = parse.text(row, "type")
    if kind not in ("carrier_charge", "refund_claim"):
        raise Unreadable(f"type '{kind}' is not carrier_charge or refund_claim")
    currency = parse.currency(row)
    amount = parse.amount(row, "amount", currency)
    return {
        "invoice_id": parse.text(row, "invoice_id").upper(),
        "order_id": parse.order_id(row),
        "carrier": parse.carrier(row),
        "kind": kind,
        "amount": str(amount),
        "currency": currency,
        "usd_cents": round_cents(amount * USD_PER_UNIT[currency] * 100),
        "invoice_date": parse.date(row, "invoice_date").isoformat(),
    }


CLEAN = {"erp": clean_order, "tracking": clean_event, "billing": clean_invoice}


class Broken(NamedTuple):
    text: str
    reason: str


def read_json(content):
    rows, at = [], 0
    while at < len(content):
        found = OBJECT.search(content, at)
        start = found.start() if found else len(content)
        if content[at:start].strip(GAPS):
            rows.append(Broken(content[at:start].strip(GAPS), "record is damaged: it is not a JSON object"))
        if not found:
            break
        try:
            row, at = json.JSONDecoder().raw_decode(content, start)
        except json.JSONDecodeError as problem:
            # carry on from the next record, so this one does not take the rest of the file with it
            found = OBJECT.search(content, start + 1)
            at = found.start() if found else len(content)
            message = problem.msg[0].lower() + problem.msg[1:].removesuffix(" at")
            row = Broken(content[start:at].strip(GAPS), f"record is damaged: {message} at character {problem.pos - start + 1}")
        rows.append(row)
    return rows


def split_line(line, delimiter):
    try:
        return next(csv.reader([line], delimiter=delimiter), [])
    except csv.Error:
        return []


def read_csv(content):
    header, *lines = content.strip().split("\n")
    delimiter = max(",;\t|", key=header.count)
    names = split_line(header, delimiter)
    if header and not lines and "order_id" not in names:
        return [Broken(content, "record is damaged: it is not a CSV row")]
    rows = []
    # line by line, so a quote that is never closed cannot swallow the next rows
    for line in filter(str.strip, lines):
        values = split_line(line, delimiter)
        if len(values) == len(names):
            rows.append(dict(zip(names, values)))
        else:
            rows.append(Broken(f"{header}\n{line}", f"row has {len(values)} values, but the header has {len(names)}"))
    return rows


def read_records(content):
    return read_json(content) if OBJECT.search(content) else read_csv(content)


def from_text(text):
    rows = read_records(text)
    return rows[0] if len(rows) == 1 else Broken(text, "this is not one complete record")


def to_text(row):
    return row.text if isinstance(row, Broken) else json.dumps(row, sort_keys=True, ensure_ascii=False)


def fingerprint(*parts):
    return hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:16]


def column_changes(row):
    missing = [c for c in FIELDS["erp"] if c not in row]
    new = [c for c in row if c not in FIELDS["erp"]]
    return missing, new


def our_names(con, source, row):
    names = dict(con.execute("SELECT theirs, ours FROM column_names WHERE source = ?", (source,)).fetchall())
    return {k if names.get(k) in row else names.get(k, k): v for k, v in row.items()}


def held_row(con, q):
    row = from_text(q["raw"])
    return our_names(con, q["source"], row) if isinstance(row, dict) else row


def save(con, source, row, raw, replace=False):
    if isinstance(row, Broken):
        raise Unreadable(row.reason)
    table, key = TABLES[source]
    record = CLEAN[source](our_names(con, source, row))
    old = con.execute(f"SELECT * FROM {table} WHERE {key} = ?", (record[key],)).fetchone()
    if old:
        # an empty carrier may have been filled in after the first load, so skip it
        changed = [f.removesuffix("_cents") for f in record
                   if f not in ("carrier", "carrier_source", "usd_cents") and old[f] != record[f]]
        if not changed:
            return "duplicate"
        if not replace:
            raise Unreadable(f"{key} {record[key]} was already loaded with a different {', '.join(changed)}")
    record["raw"] = raw
    marks = ", ".join("?" * len(record))
    con.execute(f"INSERT OR REPLACE INTO {table} ({', '.join(record)}) VALUES ({marks})", list(record.values()))
    return "replaced" if old else "loaded"


def load_batch(con, source, content, batch):
    counts = {"read": 0, "loaded": 0, "duplicate": 0, "quarantined": 0, "seen before": 0}
    with con:
        for row_no, row in enumerate(read_records(content), 1):
            raw = to_text(row)
            inbox_id = fingerprint(source, batch, row_no, raw)
            counts["read"] += 1
            if con.execute("SELECT 1 FROM inbox WHERE inbox_id = ?", (inbox_id,)).fetchone():
                counts["seen before"] += 1
                continue
            outcome = load_row(con, source, row, raw, batch, row_no)
            counts[outcome] += 1
            con.execute("INSERT INTO inbox VALUES (?, ?, ?, ?, ?, ?)", (inbox_id, source, batch, row_no, outcome, raw))
    return counts


def load_row(con, source, row, raw, batch, row_no):
    quarantine_id = fingerprint(source, raw)
    if con.execute("SELECT 1 FROM quarantine WHERE quarantine_id = ?", (quarantine_id,)).fetchone():
        return "duplicate"
    if isinstance(row, Broken):
        found = re.search(r"ORD-\d+", row.text, re.I)
        key, order_id = "", found[0].upper() if found else ""
    else:
        key, order_id = (str(row.get(f) or "").strip().upper() for f in (TABLES[source][1], "order_id"))
    try:
        outcome = save(con, source, row, raw)
    except Unreadable as problem:
        con.execute("INSERT INTO quarantine VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'waiting')",
                    (quarantine_id, source, batch, row_no, key or None, order_id or None, str(problem), raw))
        return "quarantined"
    if outcome == "loaded":
        # a corrected copy arrived, so the bad one does not have to wait any more
        for q in con.execute("SELECT * FROM quarantine WHERE source = ? AND record_key = ? AND state = 'waiting'",
                             (source, key)).fetchall():
            close(con, q, "replaced", "duplicate")
    return outcome


def close(con, q, state, outcome):
    con.execute("UPDATE quarantine SET state = ? WHERE quarantine_id = ?", (state, q["quarantine_id"]))
    con.execute("UPDATE inbox SET outcome = ? WHERE inbox_id = ?",
                (outcome, fingerprint(q["source"], q["batch"], q["row_no"], q["raw"])))


def replay(con, quarantine_id, row, replace=False):
    """Raises Unreadable if the record still has a problem."""
    q = con.execute("SELECT * FROM quarantine WHERE quarantine_id = ?", (quarantine_id,)).fetchone()
    outcome = save(con, q["source"], row, to_text(row), replace)
    close(con, q, "fixed", "duplicate" if outcome == "duplicate" else "loaded")
    return outcome


def load_folder(con, folder):
    counts = {}
    for source, name in FILES.items():
        # CSV or JSON, and also any later file such as erp_orders_2.csv
        for file in sorted(Path(folder).glob(f"{name}*")):
            text = file.read_text("utf-8-sig", errors="replace")
            counts.setdefault(source, Counter()).update(load_batch(con, source, text, file.name))
    return counts
