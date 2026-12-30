from html import escape

from . import reconcile
from .reconcile import deadline, show, show_day, when
from .rules import AS_OF, CARRIERS, TIERS, plain, plural, usd

INK = {"Dispute approved": "blue", "Resolved": "green", "Escalated": "red"}
PENCIL = ("<svg class='pencil' viewBox='0 0 280 70' preserveAspectRatio='none' aria-hidden='true'><path pathLength='1' "
          "d='M56 9C123-2 272 1 274 31C277 60 179 69 104 68C31 66 0 52 8 33C17 15 84 3 185 4'/></svg>")


def carrier_name(code):
    return CARRIERS.get(code, code or "Unknown")


def rolling(key, value, text, kind="usd"):
    # paper.js counts up or down to this number
    return f"<span data-roll='{escape(key)}' data-value='{value}' data-as='{kind}'>{text}</span>"


# summary

def figure(label, number, note=""):
    return f"<div><p class='label'>{label}</p><strong>{number}</strong><p class='soft'>{note}</p></div>"


def bars(con, column, chosen, label=str):
    rows = reconcile.breakdown(con, column, **chosen)
    longest = max((r["cents"] for r in rows), default=0) or 1
    body = ""
    for r in rows:
        key = f"{column}|{r['name']}"
        body += (f"<tr><td><button data-pick='{escape(key)}'>{escape(label(r['name']))}</button> ({r['n']})</td>"
                 f"<td><i data-bar='{escape(key)}' style='width:{100 * r['cents'] / longest:.1f}%'></i></td>"
                 f"<td>{rolling(key, r['cents'], usd(r['cents']))}</td></tr>")
    return f"<table class='bars'>{body}</table>"


def summary(con, **chosen):
    at_risk = reconcile.total(con, **chosen)
    resolved = reconcile.total(con, "exceptions", **chosen) - at_risk
    still_open = sum(r["n"] for r in reconcile.breakdown(con, "type", **chosen))
    late_by_tier, due = reconcile.sla_rate(con, chosen["carriers"], chosen["tiers"])
    late = late_by_tier.total()
    split = "<br>" + ", ".join(f"{late_by_tier[t]} {t}" for t in TIERS) if len(late_by_tier) > 1 else ""
    clause, values = reconcile.where(**chosen)
    bills, over = con.execute(
        f"SELECT COUNT(*), COALESCE(SUM(impact_cents), 0) FROM (SELECT * FROM open_exceptions{clause}) "
        "WHERE type = 'Billing overcharge'", values).fetchone()
    held = con.execute("SELECT COUNT(*) FROM quarantine WHERE state = 'waiting'").fetchone()[0]
    received = con.execute("SELECT COUNT(*) FROM inbox").fetchone()[0]
    figures = [
        figure("Total at risk", rolling("total", at_risk, usd(at_risk)) + PENCIL,
               f"{plural(still_open, 'open exception')}" + (f", {usd(resolved)} resolved so far" if resolved else "")),
        figure("SLA breach rate", rolling("rate", late / due, f"{late / due:.1%}", "percent") if due else "None due",
               f"{late} of {due} due orders were late{split}"),
        figure("Overcharges found", rolling("over", over, usd(over)), f"on {plural(bills, 'invoice')}"),
        figure("Quarantined records", rolling("held", held, held, "count"), f"of {received} received, not filtered"),
    ]
    fixes = [r for r in reconcile.ranked_fixes(con, **chosen) if r["n"]][:3]
    fix_rows = "".join(f"<tr><td>{n}. {escape(r['fix'])}</td><td>{rolling(r['fix'], r['cents'], usd(r['cents']))}</td></tr>"
                       for n, r in enumerate(fixes, 1))
    return (f"<div class='sheet'><div class='frame'><div class='kpis'>{''.join(figures)}</div><div class='where'>"
            f"<div><p class='label'>By exception type</p>{bars(con, 'type', chosen)}</div>"
            f"<div><p class='label'>By carrier</p>{bars(con, 'carrier', chosen, carrier_name)}</div>"
            f"<div><p class='label'>The 3 fixes worth the most</p><table class='fixes'>{fix_rows}</table></div>"
            "</div></div></div>")


# lists

def printout(columns, rows, clickable=True):
    """columns: (heading, css class), rows: (id, css class, cells)"""
    head = "".join(f"<th class='{css}'>{heading}</th>" for heading, css in columns)
    body = ""
    for key, look, cells in rows:
        cells = [escape(str(c)) for c in cells]
        if clickable:
            cells[0] = f"<button data-pick='{escape(key)}'>{cells[0]}</button>"
        body += f"<tr class='{look}' data-row='{escape(str(key))}'>" + "".join(
            f"<td class='{css}'>{cell}</td>" for cell, (_, css) in zip(cells, columns)) + "</tr>"
    return (f"<div class='printout'><div class='feed'><table><thead><tr>{head}</tr></thead>"
            f"<tbody>{body}</tbody></table></div></div>")


# root causes

def cause(facts, ai=None):
    title, *lines = facts.split("\n\n")
    body = ""
    for line in lines:
        label, text = line.split(": ", 1)
        body += f"<p><b>{escape(label)}:</b> {escape(text)}</p>"
    if ai:
        answer, note = ai
        note = f"<p class='soft'>{escape(note)}</p>"
        body = (f"<p>{escape(answer)}</p>{note}<details><summary>The facts it was given</summary>{body}</details>"
                if answer else body + note)
    return f"<section><p>{escape(title)}</p>{body}</section>"


# one exception

def short(moment):
    return moment.strftime("%d %b %H:%M")


def stub(x, last, just_stamped=False):
    history, stamp = "No decision yet.", ""
    if last:
        history = f"Last action: {last['action']}, {last['who']}, {show(when(last['at']))}." + (
            f" Note: {last['note']}." if last["note"] else "")
        if last["new_state"] != x["state"]:
            history += " The amount has changed since then, so it is open again."
    if x["state"] in INK:
        stamp = (f"<div class='stamp {INK[x['state']]}{' hit' if just_stamped else ''}'>{x['state']}"
                 f"<small>{when(last['at']):%d %b %Y}</small></div>")
    return (f"<div class='stub'><div><p class='serial'>{escape(x['order_id'])}</p>"
            f"<h2>{x['subtype'].capitalize()}, {usd(x['impact_cents'])} {'resolved' if x['state'] == 'Resolved' else 'at risk'}</h2>"
            f"<p>{escape(x['detail'])}</p><p class='soft'>{escape(history)}</p></div>"
            f"<div class='barcode' aria-hidden='true'>*{escape(x['order_id'])}*</div>{stamp}</div>")


def in_quarantine(con, source, order_id):
    return "".join(
        f"<div class='rec'><b class='bad'>In quarantine</b>{escape(q['reason'])}<span>{escape(q['raw'])}</span></div>"
        for q in con.execute("SELECT * FROM quarantine WHERE source = ? AND order_id = ? AND state = 'waiting'", (source, order_id)))


def erp_slip(con, order_id):
    o = con.execute("SELECT * FROM orders WHERE order_id = ?", (order_id,)).fetchone()
    if not o:
        return f"<p class='bad'>No valid order {escape(order_id)} in the ERP.</p>" + in_quarantine(con, "erp", order_id)
    carrier = carrier_name(o["carrier"]) + ("" if o["carrier_source"] == "ERP" else f" (from {o['carrier_source']})")
    facts = [("Order", o["order_id"]), ("Customer", o["customer"]), ("Tier", o["tier"]), ("Carrier", carrier),
             ("Ordered", show_day(o["order_date"])), ("Promised by end of", show_day(o["promised_date"])),
             ("Order value", usd(o["value_cents"])), ("Contracted freight", usd(o["contract_cents"])), ("Status", o["status"])]
    return ("<dl>" + "".join(f"<dt>{k}</dt><dd>{escape(v)}</dd>" for k, v in facts) + "</dl>"
            + in_quarantine(con, "erp", order_id))


def tracking_slip(con, order_id):
    order = con.execute("SELECT * FROM orders WHERE order_id = ? AND status = 'Active'", (order_id,)).fetchone()
    events = con.execute("SELECT * FROM events WHERE order_id = ? ORDER BY event_time, event_id", (order_id,)).fetchall()
    due = deadline(order) if order else None
    due_line = f"<p class='due'>Promised date ended, {short(due)}</p>" if due else ""
    body = ""
    for e in events:
        if due and when(e["event_time"]) > due:
            body, due = body + due_line, None
        place = e["location"] + (f": {e['note']}" if e["note"] else "")
        body += (f"<div class='rec'><b>{plain(e['status']).capitalize()}<em>{short(when(e['event_time']))}</em></b>"
                 f"<span>{escape(place)} ({escape(e['event_id'])})</span></div>")
        if e["status"] == "Delivered":
            due = None
    if due and AS_OF > due:
        body += due_line
    return (body or "<p>No tracking events.</p>") + in_quarantine(con, "tracking", order_id)


def billing_slip(con, order_id, invoice_id):
    invoices = con.execute("SELECT i.*, o.contract_cents FROM invoices i LEFT JOIN orders o USING (order_id) "
                           "WHERE i.order_id = ? ORDER BY invoice_date, invoice_id", (order_id,)).fetchall()
    body = ""
    for i in invoices:
        about = "Carrier charge" if i["kind"] == "carrier_charge" else "Customer refund claim"
        about += f", {show_day(i['invoice_date'])}."
        if i["currency"] != "USD":
            about += f" {i['currency']} {float(i['amount']):,.2f} on the invoice."
        if i["kind"] == "carrier_charge" and i["contract_cents"]:
            about += f" Contracted: {usd(i['contract_cents'])}."
        flag = " class='bad'" if i["invoice_id"] == invoice_id else ""
        body += (f"<div class='rec'><b{flag}>{escape(i['invoice_id'])}<em>{usd(i['usd_cents'])}</em></b>"
                 f"<span>{about}</span></div>")
    return (body or "<p>No invoices or claims.</p>") + in_quarantine(con, "billing", order_id)


def slips(con, order_id, invoice_id=None):
    return (f"<div class='slips'><div class='slip erp'><h3>ERP order</h3>{erp_slip(con, order_id)}</div>"
            f"<div class='slip track'><h3>Carrier tracking, times in UTC</h3>{tracking_slip(con, order_id)}</div>"
            f"<div class='slip bill'><h3>Billing</h3>{billing_slip(con, order_id, invoice_id)}</div></div>")
