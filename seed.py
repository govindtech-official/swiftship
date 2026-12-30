import csv
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

RNG = random.Random(2026)
OUT = Path(__file__).parent / "data" / "raw"
AS_OF = datetime(2026, 12, 28, 18, 0, tzinfo=timezone.utc)

CUSTOMERS = [("Alder Medical Supply", "Enterprise"), ("Brightwater Foods", "Enterprise"),
             ("Corvid Electronics", "Enterprise"), ("Dunmore Hardware", "Standard"),
             ("Elmfield Books", "Standard"), ("Fenwick Garden Co", "Standard"),
             ("Granger Auto Parts", "Standard"), ("Hollis Home Goods", "Standard")]
CARRIERS = ["NLN", "BLH", "KEX", "MRC"]
HUBS = {"NLN": "Columbus OH", "BLH": "Memphis TN", "KEX": "Dallas TX", "MRC": "Reno NV"}
CITIES = ["Atlanta GA", "Denver CO", "Chicago IL", "Tampa FL", "Portland OR", "Boston MA"]
REASONS = ["Hub backlog", "Missed connection", "Trailer breakdown", "Weather hold"]
FX = {"EUR": 1.08, "GBP": 1.27}

# which orders go wrong and how, the rest are on time
LATE = {1003: 2, 1007: 6, 1011: 1, 1016: 3, 1019: 5, 1024: 1, 1028: 4, 1033: 2, 1037: 1, 1041: 3}
OVERDUE = [1049, 1050, 1051]  # past the date, still moving
STALLED_LATE = [1046, 1047, 1048]  # past the date, no scan for days
STALLED = [1056, 1057]  # not late yet, no scan for days
MOVING = [1058, 1059, 1060, 1061, 1062]
CANCELLED = {1014: "billed", 1030: "billed", 1036: "clean", 1043: "billed and delivered"}
ABOVE = {1005: 1.18, 1007: 1.35, 1012: 1.42, 1021: 1.27, 1028: 1.22, 1034: 1.60, 1039: 1.15}
WITHIN = {1008: 1.01, 1017: 1.015}
BILLED_TWICE = [1009, 1019, 1026, 1040]
SCAN_AFTER_DELIVERY = [1022, 1035]
NO_CARRIER = [1006, 1018, 1027, 1051]
BAD_DATE = {1032: "25/12/2026", 1044: "next Friday"}
BAD_VALUE = {1038: "N/A"}
FOREIGN = {1010: "EUR", 1012: "EUR", 1020: "GBP", 1026: "EUR", 1031: "GBP", 1034: "GBP"}


def messy_date(day):
    return day.strftime(RNG.choice(["%Y-%m-%d", "%Y-%m-%d", "%m/%d/%Y", "%d-%b-%Y"]))


def messy_time(moment):
    style = RNG.choice(["z", "z", "offset", "unix"])
    if style == "unix":
        return int(moment.timestamp())
    if style == "offset":
        return moment.astimezone(timezone(timedelta(hours=-6))).isoformat()
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def main():
    orders, events, invoices = [], [], []
    count = {"event": 0, "invoice": 0}

    def add_event(order, carrier, status, moment, place, note=""):
        count["event"] += 1
        events.append({"event_id": f"EVT-{count['event']:04d}", "order_id": order, "carrier_code": carrier,
                       "status": status, "event_time": messy_time(moment), "location": place, "note": note})

    def add_invoice(order, carrier, usd, day, currency="USD", kind="carrier_charge"):
        count["invoice"] += 1
        amount = round(usd / FX.get(currency, 1), 2)
        if currency == "EUR" and amount > 100:
            amount = f"{amount:.2f}".replace(".", ",")
        elif currency == "USD" and RNG.random() < 0.25:
            amount = f"${amount:,.2f}"
        invoices.append({"invoice_id": f"INV-{count['invoice'] + 5000}", "order_id": order, "carrier_code": carrier,
                         "type": kind, "amount": amount, "currency": currency, "invoice_date": messy_date(day)})

    for number in range(1001, 1063):
        order = f"ORD-{number}"
        customer, tier = RNG.choice(CUSTOMERS)
        carrier = RNG.choice(CARRIERS)
        value = round(RNG.uniform(900, 7800) if tier == "Enterprise" else RNG.uniform(250, 3200), 2)
        rate = round(RNG.uniform(70, 420), 2)
        open_order = number >= 1046 and number not in (1052, 1053, 1054, 1055)
        if number in MOVING:
            promised = datetime(2026, 12, 30, tzinfo=timezone.utc)
        elif number in STALLED:
            promised = datetime(2026, 12, 29, tzinfo=timezone.utc)
        elif open_order:
            promised = datetime(2026, 12, 23 + number % 4, tzinfo=timezone.utc)
        else:
            promised = datetime(2026, 12, 4 + (number - 1001) * 18 // 55, tzinfo=timezone.utc)
        ordered = promised - timedelta(days=RNG.randint(4, 6))
        cancelled = number in CANCELLED

        orders.append({
            "order_id": order if number % 9 else f" {order.lower()}",
            "customer": customer, "customer_tier": tier,
            "carrier_code": "" if number in NO_CARRIER else carrier,
            "order_date": messy_date(ordered),
            "promised_date": BAD_DATE.get(number) or messy_date(promised),
            "order_value_usd": BAD_VALUE.get(number) or (f"${value:,.2f}" if number % 5 == 0 else f"{value:.2f}"),
            "contract_rate_usd": f"{rate:.2f}",
            "status": "Cancelled" if cancelled else "Active"})

        city, hub = RNG.choice(CITIES), HUBS[carrier]
        pickup = ordered + timedelta(days=1, hours=RNG.randint(8, 16), minutes=RNG.randint(0, 59))
        if not cancelled or "delivered" in CANCELLED[number]:
            add_event(order, carrier, "PickedUp", pickup, "SwiftShip warehouse")
            if open_order:
                add_event(order, carrier, "InTransit", pickup + timedelta(hours=20), hub)
                if number in STALLED or number in STALLED_LATE:
                    quiet = timedelta(hours=RNG.randint(60, 90))
                    last = max(AS_OF - quiet, pickup + timedelta(hours=22))
                    add_event(order, carrier, "Delayed", last, hub, RNG.choice(REASONS))
                else:
                    last = AS_OF - timedelta(hours=RNG.randint(4, 30))
                    add_event(order, carrier, "InTransit", last, city)
            else:
                late = LATE.get(number, 0)
                delivered = promised + timedelta(days=late, hours=RNG.randint(9, 19), minutes=RNG.randint(0, 59))
                if not late:
                    delivered -= timedelta(days=RNG.choice([0, 0, 1]))
                add_event(order, carrier, "InTransit", pickup + timedelta(hours=RNG.randint(14, 26)), hub)
                if late:
                    add_event(order, carrier, "Delayed", promised + timedelta(hours=RNG.randint(6, 14)), hub,
                              RNG.choice(REASONS))
                add_event(order, carrier, "OutForDelivery", delivered - timedelta(hours=RNG.randint(2, 6)), city)
                add_event(order, carrier, "Delivered", delivered, city)
                if number in SCAN_AFTER_DELIVERY:
                    add_event(order, carrier, "InTransit", delivered + timedelta(hours=26), hub)

        bill_day = min(promised + timedelta(days=1), AS_OF)
        if CANCELLED.get(number) != "clean" and number not in MOVING + STALLED:
            billed = rate * (ABOVE.get(number) or WITHIN.get(number) or 1)
            add_invoice(order, carrier, billed, bill_day, FOREIGN.get(number, "USD"))
            if number in BILLED_TWICE:
                add_invoice(order, carrier, billed, bill_day + timedelta(days=3), FOREIGN.get(number, "USD"))

    claim_day = datetime(2026, 12, 26, tzinfo=timezone.utc)
    add_invoice("ORD-1011", None, 40.00, claim_day, kind="refund_claim")  # late, small claim
    add_invoice("ORD-1024", None, 900.00, claim_day, kind="refund_claim")  # late, claims too much
    add_invoice("ORD-1029", None, 185.00, claim_day, kind="refund_claim")  # was on time

    # no such order in the ERP
    lost = AS_OF - timedelta(days=9)
    add_event("ORD-7701", "BLH", "PickedUp", lost, "Unknown shipper")
    add_event("ORD-7701", "BLH", "InTransit", lost + timedelta(hours=18), HUBS["BLH"])
    add_event("ORD-7702", "KEX", "Delivered", lost, "Tampa FL")
    add_invoice("ORD-7702", "KEX", 268.40, lost)
    add_invoice("ORD-7703", "MRC", 341.75, lost)

    # repeats, and same ID with different details
    orders += [dict(orders[i]) for i in (4, 15, 27, 40)]
    events += [dict(e) for e in RNG.sample(events, 14)]
    invoices += [dict(invoices[i]) for i in (3, 20)]
    orders.append({**orders[12], "promised_date": "2026-12-19"})
    events.append({**events[30], "status": "Delayed", "note": "Resent with a new status"})

    # broken records
    add_event("ORD-1015", "NLN", "Teleported", lost, "Columbus OH")
    add_event("ORD-1023", "BLH", "InTransit", lost, "Memphis TN")
    events[-1]["event_time"] = ""
    add_invoice("ORD-1025", "KEX", 21000, lost)
    invoices[-1].update(amount=21000, currency="JPY")
    add_invoice("ORD-1042", "MRC", 1, lost)
    invoices[-1]["amount"] = "TBC"
    add_invoice("", "NLN", 154.20, lost)

    RNG.shuffle(events)
    lines = [json.dumps(e) for e in events]
    lines.insert(60, lines[60][:70])  # cut off

    OUT.mkdir(parents=True, exist_ok=True)
    with open(OUT / "erp_orders.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, orders[0].keys())
        writer.writeheader()
        writer.writerows(orders)
    (OUT / "tracking_events.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (OUT / "invoices.json").write_text(json.dumps(invoices, indent=1), encoding="utf-8")
    print(f"{len(orders)} order rows, {len(lines)} tracking events, {len(invoices)} invoices written to {OUT}")


if __name__ == "__main__":
    main()
