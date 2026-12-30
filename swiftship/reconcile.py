from collections import Counter, defaultdict
from datetime import datetime, time, timedelta, timezone

from . import rules
from .rules import AS_OF, plain, plural, usd

TYPES = ("SLA breach", "Billing overcharge", "Stalled shipment", "Orphan or conflict")

# each subtype is in one fix only, so the fixes add up to the total
FIXES = {
    "Chase every shipment that goes quiet or passes its date": ("overdue", "stalled"),
    "Act on delay alerts before the promised date": ("delivered late",),
    "Check every carrier bill against the contract before paying": ("above contract", "cancelled order", "billed twice"),
    "Hold bills and claims that do not match an order": (
        "unknown order", "order in quarantine", "contradictory status", "claim too high"),
}


def when(iso):
    return datetime.fromisoformat(iso)


def show(moment):
    return moment.strftime("%d %b %Y %H:%M UTC")


def show_day(iso):
    return when(iso).strftime("%d %b %Y")


def deadline(order):
    # the customer was promised the whole day
    day = datetime.fromisoformat(order["promised_date"]).date()
    return datetime.combine(day + timedelta(days=1), time(0), timezone.utc)


def first_delivery(events):
    return next((when(e["event_time"]) for e in events if e["status"] == "Delivered"), None)


def fill_missing_carriers(con):
    for (order_id,) in con.execute("SELECT order_id FROM orders WHERE carrier IS NULL").fetchall():
        found = con.execute(
            "SELECT carrier FROM events WHERE order_id = ?1 AND carrier IS NOT NULL "
            "UNION SELECT carrier FROM invoices WHERE order_id = ?1 AND carrier IS NOT NULL", (order_id,)).fetchall()
        if len(found) == 1:  # only when tracking and billing agree
            con.execute("UPDATE orders SET carrier = ?, carrier_source = 'tracking or billing' WHERE order_id = ?",
                        (found[0][0], order_id))


# The checks return (subtype, cents, detail), or None if there is no problem.

def check_sla(order, events):
    if order["status"] == "Cancelled":
        return None
    delivered = first_delivery(events)
    days = rules.days_late(deadline(order), delivered or AS_OF)
    if days == 0:
        return None
    owed = rules.penalty(order["value_cents"], order["tier"], days)
    what = f"delivered {show(delivered)}" if delivered else f"still not delivered at {show(AS_OF)}"
    return ("delivered late" if delivered else "overdue", owed,
            f"Promised by the end of {show_day(order['promised_date'])}, {what}: {plural(days, 'day')} late. "
            f"{order['tier']} penalty on {usd(order['value_cents'])} is {usd(owed)}.")


def check_stalled(order, events, owed):
    if order["status"] == "Cancelled" or not events or first_delivery(events):
        return None
    last = when(events[-1]["event_time"])
    quiet = AS_OF - last
    if quiet <= rules.STALLED_AFTER:
        return None
    # the part already owed is counted under SLA
    left = rules.penalty_cap(order["value_cents"], order["tier"]) - owed
    ahead = (f"A further {usd(left)} of penalty can still be avoided." if left
             else "The late penalty has already reached its limit.")
    return ("stalled", left,
            f"The last scan said '{plain(events[-1]['status'])}' at {show(last)}, {int(quiet.total_seconds() // 3600)} hours before "
            f"the export. {ahead}")


def check_bill(order, bill, first):
    billed, contract = bill["usd_cents"], order["contract_cents"]
    if order["status"] == "Cancelled":
        return "cancelled order", billed, f"{bill['invoice_id']} bills {usd(billed)} for a cancelled order."
    if bill is not first:
        return ("billed twice", billed,
                f"{bill['invoice_id']} bills {usd(billed)} for a shipment that was already billed on {first['invoice_id']}.")
    if billed - contract > rules.tolerance(contract):
        return ("above contract", billed - contract,
                f"{bill['invoice_id']} bills {usd(billed)} against a contracted {usd(contract)}: "
                f"{usd(billed - contract)} too much.")
    return None


def check_conflict(order, events, rest_of_bill):
    delivered = first_delivery(events)
    if order["status"] == "Cancelled" and events:
        problem = f"The ERP says cancelled, but tracking shows '{plain(events[-1]['status'])}' at {show(when(events[-1]['event_time']))}."
    elif delivered and events[-1]["status"] != "Delivered":
        problem = (f"Delivered at {show(delivered)}, then scanned as '{plain(events[-1]['status'])}' at "
                   f"{show(when(events[-1]['event_time']))}.")
    else:
        return None
    if rest_of_bill:
        problem += f" Hold the freight bill of {usd(rest_of_bill)} until the carrier explains."
    else:
        problem += " No other freight bill is waiting, so no money is added here."
    return "contradictory status", rest_of_bill, problem


def check_claim(claim, owed):
    extra = claim["usd_cents"] - owed
    if extra <= 0:
        return None
    reason = f"the late penalty is only {usd(owed)}" if owed else "the order was not late"
    return ("claim too high", extra,
            f"The customer claims {usd(claim['usd_cents'])} on {claim['invoice_id']}, but {reason}. "
            f"{usd(extra)} is not supported.")


def reconcile(con):
    with con:
        fill_missing_carriers(con)
        con.execute("DELETE FROM exceptions")
        orders = {o["order_id"]: o for o in con.execute("SELECT * FROM orders ORDER BY order_id")}
        events, bills, claims = defaultdict(list), defaultdict(list), defaultdict(list)
        # by event time, webhooks do not arrive in order
        for e in con.execute("SELECT * FROM events ORDER BY event_time, event_id"):
            events[e["order_id"]].append(e)
        for i in con.execute("SELECT * FROM invoices ORDER BY invoice_date, invoice_id"):
            (bills if i["kind"] == "carrier_charge" else claims)[i["order_id"]].append(i)

        def add(kind, result, order_id, order=None, invoice=None):
            subtype, cents, detail = result
            carrier = (invoice["carrier"] if invoice else None) or (order["carrier"] if order else None)
            if not order and not carrier:
                carrier = next((e["carrier"] for e in events[order_id] if e["carrier"]), None)
            parts = [kind.split()[0].upper(), subtype.replace(" ", "-"), order_id]
            if invoice:
                parts.append(invoice["invoice_id"])
            con.execute("INSERT INTO exceptions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'Open')", (
                "/".join(parts), kind, subtype, order_id, invoice["invoice_id"] if invoice else None,
                carrier or "Unknown", order["tier"] if order else "No order",
                order["customer"] if order else None, cents, detail))

        for order_id, order in orders.items():
            owed = 0
            late = check_sla(order, events[order_id])
            if late:
                owed = late[1]
                add("SLA breach", late, order_id, order)
            stalled = check_stalled(order, events[order_id], owed)
            if stalled:
                add("Stalled shipment", stalled, order_id, order)

            rest_of_bill = 0
            for bill in bills[order_id]:
                over = check_bill(order, bill, first=bills[order_id][0])
                rest_of_bill += bill["usd_cents"] - (over[1] if over else 0)
                if over:
                    add("Billing overcharge", over, order_id, order, bill)

            conflict = check_conflict(order, events[order_id], rest_of_bill)
            if conflict:
                add("Orphan or conflict", conflict, order_id, order)
            for claim in claims[order_id]:
                too_high = check_claim(claim, owed)
                if too_high:
                    add("Orphan or conflict", too_high, order_id, order, claim)

        held = {r["order_id"]: r["reason"] for r in con.execute(
            "SELECT order_id, reason FROM quarantine WHERE source = 'erp' AND state = 'waiting' AND order_id IS NOT NULL")}
        for order_id in sorted((set(events) | set(bills) | set(claims)) - set(orders)):
            if order_id in held:
                subtype, why = "order in quarantine", f"The ERP row for {order_id} is in quarantine ({held[order_id]})."
            else:
                subtype, why = "unknown order", f"{order_id} is not in the ERP."
            if events[order_id]:
                add("Orphan or conflict", (subtype, 0, f"{why} {plural(len(events[order_id]), 'tracking event')} cannot be "
                    "matched. No dollar amount can be shown from tracking alone."), order_id)
            for bill in bills[order_id] + claims[order_id]:
                add("Orphan or conflict", (subtype, bill["usd_cents"], f"{why} {bill['invoice_id']} for "
                    f"{usd(bill['usd_cents'])} cannot be approved."), order_id, invoice=bill)

        # keep what people decided earlier, unless the amount has changed since
        con.execute("""
            UPDATE exceptions SET state = COALESCE((
                SELECT CASE WHEN a.impact_cents = exceptions.impact_cents THEN a.new_state END
                FROM audit_log a WHERE a.exception_id = exceptions.exception_id
                ORDER BY a.id DESC LIMIT 1), 'Open')""")


def where(carriers=None, tiers=None, types=None):
    parts, values = [], []
    for column, chosen in (("carrier", carriers), ("tier", tiers), ("type", types)):
        if chosen:
            parts.append(f"{column} IN ({', '.join('?' * len(chosen))})")
            values += chosen
    return (" WHERE " + " AND ".join(parts) if parts else ""), values


def total(con, table="open_exceptions", **filters):
    clause, values = where(**filters)
    return con.execute(f"SELECT COALESCE(SUM(impact_cents), 0) FROM {table}{clause}", values).fetchone()[0]


def breakdown(con, column, **filters):
    clause, values = where(**filters)
    return con.execute(f"SELECT {column} AS name, COUNT(*) AS n, SUM(impact_cents) AS cents FROM open_exceptions{clause} "
                       f"GROUP BY {column} ORDER BY cents DESC, name", values).fetchall()


def ranked_fixes(con, **filters):
    by_subtype = {r["name"]: r for r in breakdown(con, "subtype", **filters)}
    rows = []
    for fix, subtypes in FIXES.items():
        found = [by_subtype[s] for s in subtypes if s in by_subtype]
        rows.append({"fix": fix, "n": sum(r["n"] for r in found), "cents": sum(r["cents"] for r in found)})
    return sorted(rows, key=lambda r: -r["cents"])


def sla_rate(con, carriers=None, tiers=None):
    """(late orders for each tier, orders that were due). Cancelled orders are left out."""
    clause, values = where(carriers=carriers, tiers=tiers)
    active = con.execute(f"SELECT * FROM orders{clause}{' AND' if clause else ' WHERE'} status = 'Active'", values)
    delivered = {r[0] for r in con.execute("SELECT DISTINCT order_id FROM events WHERE status = 'Delivered'")}
    due = {o["order_id"]: o["tier"] for o in active if deadline(o) <= AS_OF or o["order_id"] in delivered}
    late = {r[0] for r in con.execute("SELECT order_id FROM exceptions WHERE type = 'SLA breach'")}
    return Counter(tier for order_id, tier in due.items() if order_id in late), len(due)


def last_updates(con):
    return con.execute("""
        SELECT carrier, MAX(event_time) AS last, (
            SELECT COUNT(*) FROM orders o WHERE o.carrier = e.carrier AND o.status = 'Active'
            AND o.order_id NOT IN (SELECT order_id FROM events WHERE status = 'Delivered')) AS on_the_way
        FROM events e WHERE carrier IS NOT NULL GROUP BY carrier ORDER BY last""").fetchall()
