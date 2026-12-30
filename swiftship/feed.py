import csv
import io
import json
import random
from datetime import timedelta

from .rules import AS_OF, CARRIERS

ENTERPRISE = ["Alder Medical Supply", "Brightwater Foods", "Corvid Electronics"]
STANDARD = ["Dunmore Hardware", "Elmfield Books", "Fenwick Garden Co", "Hollis Home Goods"]


def make_feed(n):
    """One new batch of messy records. The ERP file calls promised_date delivery_due."""
    rng = random.Random(n)
    orders, events, bills = [], [], []

    def add_event(order_id, carrier, status, hours_ago, place, note=""):
        events.append({"event_id": f"EVT-{n}{len(events):03d}", "order_id": order_id, "carrier_code": carrier,
                       "status": status, "event_time": (AS_OF - timedelta(hours=hours_ago)).isoformat(),
                       "location": place, "note": note})

    def add_bill(order_id, carrier, amount, currency="USD"):
        bills.append({"invoice_id": f"INV-{8000 + n * 10 + len(bills)}", "order_id": order_id, "carrier_code": carrier,
                      "type": "carrier_charge", "amount": amount, "currency": currency, "invoice_date": "12/27/2026"})

    for k, story in enumerate(["late", "above contract", "billed twice", "stalled", "fine", "bad date"]):
        order_id = f"ORD-{2000 + n * 10 + k}"
        carrier = rng.choice(list(CARRIERS))
        big = story in ("late", "stalled")
        value = round(rng.uniform(2000, 7000) if big else rng.uniform(300, 2500), 2)
        rate = round(rng.uniform(80, 400), 2)
        due = {"late": "2026-12-24", "stalled": "27-Dec-2026", "bad date": "26/12/2026"}.get(story, "12/26/2026")
        orders.append({"order_id": order_id, "customer": rng.choice(ENTERPRISE if big else STANDARD),
                       "customer_tier": "Enterprise" if big else "Standard",
                       "carrier_code": "" if story == "fine" else carrier, "order_date": "2026-12-20",
                       "delivery_due": due, "order_value_usd": f"${value:,.2f}", "contract_rate_usd": rate,
                       "status": "Active"})

        add_event(order_id, carrier, "PickedUp", 140, "SwiftShip warehouse")
        if story == "stalled":
            add_event(order_id, carrier, "InTransit", 60, "Tampa FL")
            continue
        if story == "late":
            add_event(order_id, carrier, "Delayed", 100, "Denver CO", "Hub backlog")
        add_event(order_id, carrier, "Delivered", 52 if story == "late" else 75, "Boston MA")

        billed = round(rate * 1.3, 2) if story == "above contract" else rate
        if story == "fine":
            add_bill(order_id, carrier, f"{rate / 1.08:.2f}".replace(".", ","), "EUR")
        else:
            add_bill(order_id, carrier, billed)
        if story == "billed twice":
            add_bill(order_id, carrier, billed)

    add_event(f"ORD-{8800 + n}", "BLH", "PickedUp", 30, "Unknown shipper")
    add_bill(orders[0]["order_id"], "KEX", 950, "AED")
    orders.append(orders[1])
    events += rng.sample(events, 2)
    rng.shuffle(events)
    lines = [json.dumps(e) for e in events]
    lines.append(lines[0][:70])

    out = io.StringIO()
    writer = csv.DictWriter(out, orders[0].keys(), lineterminator="\n")
    writer.writeheader()
    writer.writerows(orders)
    return {"erp": out.getvalue(), "tracking": "\n".join(lines), "billing": json.dumps(bills)}
