import csv
import io
import re
from datetime import timedelta

from .reconcile import deadline, first_delivery, show, show_day, when
from .rules import AS_OF, CARRIERS, days_late, plain, plural, usd

CAUSES = {
    "above contract": "The carrier's bill does not follow the contracted rate.",
    "billed twice": "The carrier sent a second invoice for the same shipment.",
    "cancelled order": "The order was cancelled, but the carrier billed it anyway.",
    "claim too high": "The customer asked for more than the late penalty covers.",
    "contradictory status": "The records do not agree on what happened to this shipment.",
    "unknown order": "The order number is not in the ERP, so there is nothing to check it against.",
    "order in quarantine": "The ERP row cannot be read, so there is nothing to check this against yet.",
}
ADVICE = {
    "overdue": "Call the carrier today for a delivery time and tell the customer.",
    "stalled": "Ask the carrier to find the shipment today, before more penalty builds up.",
    "delivered late": "Credit the customer, and show the carrier these scan times when you raise the delay.",
    "above contract": "Pay the contracted amount only and dispute the rest.",
    "billed twice": "Do not pay the second invoice.",
    "cancelled order": "Do not pay. Ask the carrier to void the invoice.",
    "claim too high": "Pay only the part the late penalty covers, and ask the customer for proof of the rest.",
    "contradictory status": "Hold the freight bill and ask the carrier for proof of delivery.",
    "unknown order": "Do not pay. Ask the carrier which order this belongs to.",
    "order in quarantine": "Correct the ERP row in the Quarantine tab. It is then matched automatically.",
}
CSV_COLUMNS = ("order_id", "invoice_id", "type", "subtype", "carrier", "tier", "customer", "impact_usd", "state", "detail")


def story(con, order_id):
    order = con.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
    events = con.execute("SELECT * FROM events WHERE order_id = ? ORDER BY event_time, event_id", (order_id,)).fetchall()
    bills = con.execute("SELECT * FROM invoices WHERE order_id = ? AND kind = 'carrier_charge' "
                        "ORDER BY invoice_date, invoice_id", (order_id,)).fetchall()
    return order, events, bills


def longest_gap(events, end=None):
    stops = [(when(e["event_time"]), f"'{plain(e['status'])}'", e) for e in events]
    if end:
        stops.append((end, "the export", None))
    return max(zip(stops, stops[1:]), key=lambda pair: pair[1][0] - pair[0][0], default=None)


def why_late(events, carrier, delivered):
    gap = longest_gap(events, None if delivered else AS_OF)
    if not gap:
        return "There are not enough scans to say where the time went."
    (start, status, event), (stop, next_status, _) = gap
    hours = int((stop - start).total_seconds() // 3600)
    note = event["note"] or next((e["note"] for e in events if e["note"]), "")
    return (f"The shipment was stuck at {event['location']} with no scan for {hours} hours, from {status} ({show(start)}) "
            f"to {next_status} ({show(stop)})." + (f" {carrier}'s reason: {note.lower()}." if note else ""))


def root_cause(con, x):
    order, events, bills = story(con, x["order_id"])
    delivered = first_delivery(events)
    carrier = CARRIERS.get(x["carrier"], "The carrier")
    late = x["type"] in ("SLA breach", "Stalled shipment")
    cause = why_late(events, carrier, delivered) if late else CAUSES[x["subtype"]]
    lines = [f"{x['order_id']} ({x['type']}, {usd(x['impact_cents'])})",
             f"What happened: {x['detail']}", f"Root cause: {cause}"]
    if order and not late:
        arrived = f"delivered {show(delivered)}" if delivered else "no delivery scan"
        lines.append(f"Delivery record: Promised by the end of {show_day(order['promised_date'])}, {arrived}.")
    if order:
        billed = " and ".join(f"{b['invoice_id']} for {usd(b['usd_cents'])}" for b in bills)
        billed = f"{carrier} billed {billed}" if bills else "No invoice yet"
        lines.append(f"Invoiced against contracted: {billed}, against a contracted {usd(order['contract_cents'])}.")
    lines.append(f"Next step: {ADVICE[x['subtype']]}")
    return "\n\n".join(lines)


def top_exceptions(con, n=3):
    return con.execute("SELECT * FROM open_exceptions ORDER BY impact_cents DESC, exception_id LIMIT ?", (n,)).fetchall()


def day(moment):
    return moment.strftime("%d %B %Y")


def carrier_email(con):
    worst = con.execute("SELECT carrier, SUM(impact_cents) AS cents FROM open_exceptions WHERE type = 'Billing overcharge' "
                        "GROUP BY carrier ORDER BY cents DESC, carrier LIMIT 1").fetchone()
    if not worst:
        return None
    rows = con.execute(
        "SELECT x.*, i.usd_cents, i.amount, i.currency, o.contract_cents FROM open_exceptions x "
        "JOIN invoices i USING (invoice_id) JOIN orders o ON o.order_id = x.order_id "
        "WHERE x.type = 'Billing overcharge' AND x.carrier = ? ORDER BY x.impact_cents DESC, x.invoice_id",
        (worst["carrier"],)).fetchall()
    lines = []
    for r in rows:
        foreign = f" ({r['currency']} {float(r['amount']):,.2f})" if r["currency"] != "USD" else ""
        _, events, bills = story(con, r["order_id"])
        delivered = first_delivery(events)
        reason = {"above contract": f"contracted rate is {usd(r['contract_cents'])}",
                  "billed twice": f"this shipment was already billed on {bills[0]['invoice_id']}",
                  "cancelled order": "this order was cancelled" + (
                      f", but your tracking shows a delivery on {day(delivered)}. Please send the pickup request and "
                      "proof of delivery" if delivered else "")}[r["subtype"]]
        lines.append(f"- {r['invoice_id']}, order {r['order_id']}: billed {usd(r['usd_cents'])}{foreign}; {reason}. "
                     f"Disputed: {usd(r['impact_cents'])}")
    name = CARRIERS[worst["carrier"]]
    return (f"To: Billing team, {name}\n"
            f"Subject: Dispute of {usd(worst['cents'])} on {plural(len(rows), 'invoice')}\n\n"
            f"Hello,\n\nWe checked your December invoices against our orders and contracted rates. "
            f"We are disputing {usd(worst['cents'])} in total:\n\n" + "\n".join(lines) +
            f"\n\nPlease send a credit note for {usd(worst['cents'])}, or the documents that support these charges, "
            f"by {day(AS_OF + timedelta(days=8))}. We will hold the disputed amounts until then. Anything on these "
            "invoices that we do not dispute will be paid on the normal date.\n\n"
            "Regards,\nSwiftShip Logistics, Accounts Payable\n")


def customer_email(con):
    x = con.execute("SELECT * FROM open_exceptions WHERE type = 'SLA breach' "
                    "ORDER BY tier = 'Enterprise' DESC, impact_cents DESC, exception_id LIMIT 1").fetchone()
    if not x:
        return None
    order, events, _ = story(con, x["order_id"])
    delivered = first_delivery(events)
    days = days_late(deadline(order), delivered or AS_OF)
    promised = day(when(order["promised_date"]))
    late_by = plural(days, "day")
    credit = usd(x["impact_cents"])
    if delivered:
        subject = f"Your late delivery {x['order_id']} and your {credit} credit"
        happened = f"Your order {x['order_id']} was promised for {promised}. It arrived on {day(delivered)}, {late_by} late."
        following = [f"We will take {credit} off your next invoice. You do not need to file a claim.",
                     f"We are raising the delay with {CARRIERS.get(order['carrier'], 'the carrier')}.",
                     f"We will write to you by {day(AS_OF + timedelta(days=3))} to confirm the credit."]
    else:
        last = events[-1] if events else None
        subject = f"Your order {x['order_id']} is late: what we are doing"
        happened = (f"Your order {x['order_id']} was promised for {promised} and has not arrived. It is {late_by} late.")
        if last:
            happened += (f" The last update from the carrier was at {last['location']} on "
                         f"{show(when(last['event_time']))}.")
        following = [f"We are asking {CARRIERS.get(order['carrier'], 'the carrier')} to locate it and confirm a delivery date.",
                     f"We will write to you by {day(AS_OF + timedelta(days=1))} with that date, or tell you if we still do not have one.",
                     f"Your late delivery credit is {credit} so far. We will confirm the final amount once the order arrives."]
    return (f"To: {order['customer']}\nSubject: {subject}\n\nHello,\n\n{happened} We are sorry.\n\n"
            "What happens next:\n" + "\n".join(f"{n}. {step}" for n, step in enumerate(following, 1)) +
            "\n\nReply to this email if you need anything before then.\n\nRegards,\nSwiftShip Logistics, Customer Operations\n")


def as_csv(rows):
    out = io.StringIO()
    writer = csv.DictWriter(out, CSV_COLUMNS, extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    writer.writerows({**r, "impact_usd": f"{r['impact_cents'] / 100:.2f}"} for r in rows)
    return out.getvalue()


def mismatches(con, text):
    """IDs and dollar amounts in the text that are not in the database."""
    known_ids = {r[0] for r in con.execute(
        "SELECT order_id FROM orders UNION SELECT order_id FROM events UNION SELECT order_id FROM invoices "
        "UNION SELECT invoice_id FROM invoices")}
    known_money = {usd(r[0]) for r in con.execute(
        "SELECT value_cents FROM orders UNION SELECT contract_cents FROM orders UNION SELECT usd_cents FROM invoices "
        "UNION SELECT impact_cents FROM exceptions "
        "UNION SELECT SUM(impact_cents) FROM open_exceptions WHERE type = 'Billing overcharge' GROUP BY carrier")}
    found_ids = set(re.findall(r"\b(?:ORD|INV)-\w+", text))
    found_money = set(re.findall(r"\$[\d,]+(?:\.\d+)?", text.replace(", ", " ")))
    return sorted((found_ids - known_ids) | (found_money - known_money))
