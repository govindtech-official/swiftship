import os
import re
import tempfile
from concurrent.futures import ThreadPoolExecutor
from html import escape
from pathlib import Path
from uuid import uuid4

import streamlit as st

from swiftship import actions, ai, load, paper, reconcile, rules, write_up
from swiftship.db import connect
from swiftship.reconcile import show, when
from swiftship.rules import AS_OF, plural, usd

HERE = Path(__file__).parent
VISITS = Path(tempfile.gettempdir()) / "swiftship"
SYSTEMS = {"erp": "ERP", "tracking": "Tracking", "billing": "Billing"}
TABS = ["Exceptions", "Root causes and emails", "Quarantine", "Audit log", "Rules used"]
AI_KEY = os.environ.get("GEMINI_API_KEY")  # without a key the AI switch is not shown

st.set_page_config(page_title="SwiftShip: where the money is going", page_icon=":material/receipt_long:", layout="wide")
sheet = st.components.v2.component("sheet", js=(HERE / "page" / "paper.js").read_text(encoding="utf-8"), isolate_styles=False)
html = st.html
state = st.session_state


def open_database():
    # everyone gets their own copy, so one visitor cannot change what another sees
    visit = st.query_params.get("visit", "")
    if not re.fullmatch("[0-9a-f]{12}", visit) or not (VISITS / f"{visit}.db").exists():
        visit = uuid4().hex[:12]
        VISITS.mkdir(exist_ok=True)
        new = connect(VISITS / f"{visit}.db")
        load.load_folder(new, HERE / "data" / "raw")
        reconcile.reconcile(new)
        new.close()
    state.visit = visit
    return connect(VISITS / f"{visit}.db")


if "con" not in state:
    state.con = open_database()
con = state.con
state.who = state.get("who", "Demo user")
state.use_ai = state.get("use_ai", False)
notice_place, notice = state.pop("notice", (None, None))


# clicks

def say(place, message=""):
    # the id in the link brings this copy back after a refresh
    st.query_params["visit"] = state.visit
    state.notice = (place, message)


def on_feed():
    before = reconcile.total(con)
    n, c = actions.push_feed(con)
    say("feed", f"Feed {n} brought {c['read']} records: {c['loaded']} loaded, {plural(c['duplicate'], 'repeat')} ignored, "
                f"{c['quarantined']} quarantined. Total at risk went from {usd(before)} to {usd(reconcile.total(con))}.")


def on_start_over():
    st.query_params.clear()
    del state.con


def on_open_quarantine():
    state.tab = "Quarantine"


def on_bar():
    # a second click on the same bar takes the filter off
    box, value = state["summary"]["picked"].split("|")
    state[box] = [] if state[box] == [value] else [value]
    state.tab = "Exceptions"


def on_act(exception_id, action):
    actions.act(con, exception_id, action, state.who, state.note)
    state.note = ""
    say("stamp")


def on_column(ours):
    before = reconcile.total(con)
    loaded = actions.accept_column(con, state[f"column-{ours}"], ours, state.who)
    say("quarantine", f"{plural(loaded, 'order')} loaded. Files with this column name will load by themselves from now on. "
                      f"Total at risk went from {usd(before)} to {usd(reconcile.total(con))}.")


def on_fix(quarantine_id, fields):
    if fields:
        row = {f: state[f"{quarantine_id}-{f}"] for f in fields}
    else:
        row = load.from_text(state[f"{quarantine_id}-text"])
    before = reconcile.total(con)
    outcome, reason = actions.fix_record(con, quarantine_id, row, state.who, state[f"{quarantine_id}-replace"])
    if reason:
        say("quarantine", f"Still in quarantine: {reason}.")
        return
    done = {"loaded": "Record loaded.", "replaced": "Record loaded in place of the old one.",
            "duplicate": "This record was already loaded, so nothing was added."}[outcome]
    say("quarantine", f"{done} Total at risk went from {usd(before)} to {usd(reconcile.total(con))}.")


# pieces used in more than one place

def receipt(place):
    if notice and place == notice_place:
        html(f"<div class='receipt'><p>{escape(notice)}</p></div>")


def choose(name, columns, rows):
    """Prints a list and returns the id of the open row."""
    ids = [row[0] for row in rows]
    if state.get(name) not in ids:
        state[name] = ids[0]

    def on_pick():
        state[name] = state[f"{name}-list"]["picked"]

    sheet(key=f"{name}-list", data={"html": paper.printout(columns, rows), "list": name, "open": state[name]},
          on_picked_change=on_pick)
    return state[name]


# tabs

def exceptions_tab(chosen):
    a, b, c = st.columns([1.1, 2.2, .7], vertical_alignment="bottom")
    find = a.text_input("Find an order or invoice", placeholder="ORD-1032").strip().upper()
    clause, values = reconcile.where(**chosen)
    rows = [r for r in con.execute(f"SELECT * FROM exceptions{clause} ORDER BY impact_cents DESC, exception_id", values)
            if find in f"{r['order_id']} {r['invoice_id']}"]
    if not rows and not find:
        st.info("No exceptions match these filters. Remove one to see more.")
        return
    if not rows:
        b.caption(f"No exception matches {find}{' with these filters' if any(chosen.values()) else ''}. These are its records.")
        bill = con.execute("SELECT order_id FROM invoices WHERE invoice_id = ?", (find,)).fetchone()
        html(paper.slips(con, bill["order_id"] if bill else find, find))
        return

    b.caption(f"{plural(len(rows), 'exception')}, largest first. Click one to see its three records.")
    c.download_button("Download CSV", write_up.as_csv(rows), "exceptions.csv", "text/csv", width="stretch")
    opened = choose("exception", [
        ("Order", ""), ("Type", "wide mid"), ("Problem", ""), ("Carrier", "wide"), ("Tier", "wide"), ("Invoice", "wide mid"),
        ("At risk", "num"), ("State", "wide")], [
        (r["exception_id"], r["state"], [r["order_id"], r["type"], r["subtype"].capitalize(), paper.carrier_name(r["carrier"]),
                                         r["tier"], r["invoice_id"] or "", usd(r["impact_cents"]), r["state"]]) for r in rows])
    x = next(r for r in rows if r["exception_id"] == opened)
    last = con.execute("SELECT * FROM audit_log WHERE exception_id = ? ORDER BY id DESC LIMIT 1", (opened,)).fetchone()

    with st.container(gap="xsmall"):
        with st.container(key="ticket"):
            html(paper.stub(x, last, just_stamped=notice_place == "stamp"))
            name, note, *places = st.columns([1.1, 1.8] + [1.1] * len(actions.STATES), vertical_alignment="bottom")
            name.text_input("Your name", key="who")
            note.text_input("Note for the audit log (optional)", key="note")
            for place, (action, new_state) in zip(places, actions.STATES.items()):
                place.button(action, key=action, on_click=on_act, args=(opened, action), width="stretch",
                             disabled=new_state == x["state"])
        html(paper.slips(con, x["order_id"], x["invoice_id"]))


@st.cache_data(ttl="24h", show_spinner=False)
def ask_ai(facts):
    return ai.ask(facts, AI_KEY)


def words_tab():
    st.caption("These cover all the data and do not change with the filters.")
    html("<p class='h'>Root cause of the 3 largest exceptions</p>")
    use_ai = AI_KEY and st.toggle("Let AI explain these", key="use_ai", help="Every ID, amount, date and number in the answer "
                                  "is checked. If one is not in the records, the template is shown instead.")
    with st.spinner("Waiting for the AI"):
        facts = [write_up.root_cause(con, x) for x in write_up.top_exceptions(con)]
        with ThreadPoolExecutor() as pool:  # all at once, one after the other took 15 seconds
            answers = pool.map(lambda f: ai.diagnose(f, ask_ai), facts) if use_ai else [None] * len(facts)
        causes = [paper.cause(f, answer) for f, answer in zip(facts, answers)]
    html(f"<div class='causes'>{''.join(causes)}</div>")
    emails = {"Carrier dispute notice": write_up.carrier_email(con), "Customer update": write_up.customer_email(con)}
    for column, (title, words) in zip(st.columns(2, gap="medium"), emails.items()):
        with column:
            html(f"<p class='h'>{title}</p>")
            html(f"<div class='letter'>{escape(words or 'Nothing to send.')}</div>")
            wrong = write_up.mismatches(con, words or "")
            if wrong:
                st.error(f"Do not send. These values are not in the database: {', '.join(wrong)}")
            else:
                st.caption("Checked: every ID and dollar amount matches the database.")


def quarantine_tab():
    receipt("quarantine")
    for ours, (names, n) in actions.renamed_columns(con).items():
        with st.container(key=f"renamed-{ours}"):
            html(f"<p class='h'>The ERP file has no column called {ours}</p>"
                 f"<p>{plural(n, 'order')} cannot load until someone says which column it is now.</p>")
            a, b, _ = st.columns([1.5, 1.5, 2], vertical_alignment="bottom")
            a.selectbox(f"Which new column is {ours}?", names, key=f"column-{ours}")
            b.button("Use this column and replay", key=f"use-{ours}", type="primary", on_click=on_column, args=(ours,),
                     disabled=not names)

    waiting = con.execute(
        "SELECT * FROM quarantine WHERE state = 'waiting' ORDER BY batch LIKE 'feed-%' DESC, "
        "CASE WHEN batch LIKE 'feed-%' THEN batch END DESC, source = 'erp' DESC, source DESC, row_no").fetchall()
    if waiting:
        st.caption("Nothing here is counted in the total. Click a record to fix it.")
        opened = choose("held", [("Record", ""), ("System", "wide"), ("File", "wide"), ("Row", "wide"), ("Why it is here", "long")], [
            (q["quarantine_id"], "", [q["record_key"] or "Unknown", SYSTEMS[q["source"]], q["batch"], q["row_no"], q["reason"]])
            for q in waiting])
        fix_form(next(q for q in waiting if q["quarantine_id"] == opened))
    else:
        st.success("Nothing is waiting in quarantine.")

    html("<p class='h'>Every record received is accounted for</p>")
    html(paper.printout([("System", ""), ("Received", "num"), ("Loaded", "num"), ("Repeats", "num"), ("Held", "num")], [
        (r["source"], "", [SYSTEMS[r["source"]], *list(r)[1:]]) for r in con.execute(
            "SELECT source, COUNT(*), SUM(outcome = 'loaded'), SUM(outcome = 'duplicate'), SUM(outcome = 'quarantined') "
            "FROM inbox GROUP BY source ORDER BY source = 'erp' DESC, source DESC")], clickable=False))

    html("<p class='h'>Last update from each carrier</p>")
    st.caption("If a carrier with shipments on the way goes quiet, check its feed before chasing its stalled shipments.")
    html(paper.printout([("Carrier", ""), ("Last update", "wide"), ("Quiet for", "num"), ("On the way", "num")], [
        (r["carrier"], "", [paper.carrier_name(r["carrier"]), show(when(r["last"])),
                            plural(int((AS_OF - when(r["last"])).total_seconds() // 3600), "hour"), r["on_the_way"]])
        for r in reconcile.last_updates(con)], clickable=False))


def fix_form(q):
    row, key = load.held_row(con, q), q["quarantine_id"]
    with st.form(f"form-{key}", border=False):
        html(f"<p class='h'>{SYSTEMS[q['source']]} row {q['row_no']} of {q['batch']}</p><p class='bad'>{escape(q['reason'])}</p>")
        fields = []
        if isinstance(row, dict):
            known = load.FIELDS[q["source"]]
            fields = [*known, *(f for f in row if f not in known)]
            wrong = re.findall(r"\w+", q["reason"].split("different ")[-1])
            for start in range(0, len(fields), 3):
                for box, f in zip(st.columns(3), fields[start:start + 3]):
                    box = box.container(key=f"wrong-{f}") if f in wrong else box
                    box.text_input(f, actions.shown(row.get(f)), key=f"{key}-{f}")
        else:
            st.text_area("Record", q["raw"], key=f"{key}-text")
        st.checkbox("Replace the loaded record if this ID is already there", key=f"{key}-replace")
        st.form_submit_button("Replay this record", type="primary", on_click=on_fix, args=(key, fields))


def audit_tab():
    entries = con.execute("SELECT * FROM audit_log ORDER BY id DESC").fetchall()
    if not entries:
        st.info("No actions yet. Open an exception and use one of its buttons.")
        return
    st.caption("Newest first. Entries cannot be edited or deleted.")
    html(paper.printout([("Time, UTC", "when"), ("Who", ""), ("Action", ""), ("Amount", "num wide"), ("Note", "long")], [
        (e["id"], "", [paper.short(when(e["at"])), e["who"], ", ".join(filter(None, (e["action"], e["order_id"]))),
                       "" if e["impact_cents"] is None else usd(e["impact_cents"]), e["note"]]) for e in entries], clickable=False))


def rules_tab():
    st.container(key="rules").markdown(f"""
The brief does not set these values. They are assumptions for SwiftShip to confirm. Changing one changes every figure here.

| Rule | Value used |
|---|---|
| Promised window | Ends when the promised day ends, UTC |
| Enterprise late penalty | {rules.PENALTY_PER_DAY['Enterprise']:.0%} of order value per day, up to {rules.PENALTY_CAP['Enterprise']:.0%} |
| Standard late penalty | {rules.PENALTY_PER_DAY['Standard']:.0%} of order value per day, up to {rules.PENALTY_CAP['Standard']:.0%} |
| Overcharge tolerance | {usd(rules.TOLERANCE_CENTS)} or {rules.TOLERANCE_SHARE:.0%} of the contracted rate, whichever is larger |
| Stalled | No update for more than 48 hours while in transit |
| Exchange rates | 1 EUR = {rules.USD_PER_UNIT['EUR']} USD, 1 GBP = {rules.USD_PER_UNIT['GBP']} USD |

**No dollar is counted twice**

- **SLA breach:** the late penalty owed so far.
- **Billing overcharge:** the amount above contract, or the whole bill if the order was cancelled or already billed.
- **Stalled shipment:** the late penalty that can still be avoided by acting now.
- **Orphan or conflict:** billed or claimed money that cannot be approved and is not already an overcharge.

Resolved exceptions leave the total. If the amount changes later, the exception opens again.
""".replace("$", "\\$"))


# page

html(HERE / "page" / "style.css")
title, start_over, feed = st.container(key="top").columns([3, .8, 1.2], vertical_alignment="bottom")
with title:
    html(f"<div class='top'><h1>SwiftShip: where the money is going</h1>"
         f"<p>Exports taken {show(AS_OF)}. Sample data, made up for this assignment.</p></div>")
feed.button("Simulate dirty feed", key="feed", type="primary", on_click=on_feed, width="stretch",
            help="Sends in a new batch of messy records. The ERP file has a renamed column.")
if "visit" in st.query_params:
    start_over.button("Start over", key="start_over", on_click=on_start_over, width="stretch")
with st.container(gap=None):
    html("<div class='slot'></div>")
    if notice_place == "feed":
        a, b = st.columns([4.4, 1], vertical_alignment="center")
        with a:
            receipt("feed")
        b.button("Open quarantine", key="open_quarantine", on_click=on_open_quarantine, width="stretch")

f1, f2, f3 = st.columns(3)
chosen = {
    "carriers": f1.multiselect("Carrier", [r[0] for r in con.execute("SELECT DISTINCT carrier FROM exceptions ORDER BY carrier")],
                               key="carrier", format_func=paper.carrier_name, placeholder="All carriers"),
    "tiers": f2.multiselect("Customer tier", [*rules.TIERS, "No order"], key="tier", placeholder="All tiers",
                            help="'No order' means the record has no valid ERP order, so there is no customer tier."),
    "types": f3.multiselect("Exception type", list(reconcile.TYPES), key="type", placeholder="All types"),
}
sheet(key="summary", data={"html": paper.summary(con, **chosen)}, on_picked_change=on_bar)

content = [lambda: exceptions_tab(chosen), words_tab, quarantine_tab, audit_tab, rules_tab]
for tab, draw in zip(st.tabs(TABS, key="tab", on_change="rerun"), content):
    if tab.open:
        with tab:
            draw()
