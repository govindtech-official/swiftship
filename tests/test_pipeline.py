import csv
import io
import json
import shutil
import sqlite3
import sys
from decimal import Decimal
from pathlib import Path

import pytest

import run
from swiftship import actions, load, parse, reconcile, write_up
from swiftship.db import connect

RAW = Path(__file__).parent.parent / "data" / "raw"
HEADER = "order_id,customer,customer_tier,carrier_code,order_date,promised_date,order_value_usd,contract_rate_usd,status"


def put(con, orders=(), events=(), invoices=()):
    load.load_batch(con, "erp", "\n".join([HEADER, *orders]), "erp")
    load.load_batch(con, "tracking", "\n".join(json.dumps(
        dict(zip(("event_id", "order_id", "carrier_code", "status", "event_time"), e))) for e in events), "tracking")
    load.load_batch(con, "billing", json.dumps([
        dict(zip(("invoice_id", "order_id", "carrier_code", "type", "amount", "currency", "invoice_date"), i))
        for i in invoices]), "billing")
    reconcile.reconcile(con)
    return {(x["type"], x["subtype"]): x["impact_cents"] for x in con.execute("SELECT * FROM exceptions")}


def order(tier="Enterprise", promised="2026-12-10", value="1000.00", rate="100.00", status="Active", carrier="NLN"):
    return f"ORD-1,Test Co,{tier},{carrier},2026-12-05,{promised},{value},{rate},{status}"


def bill(number, amount, currency="USD", day="2026-12-11", kind="carrier_charge"):
    return (f"INV-{number}", "ORD-1", "NLN", kind, amount, currency, day)


def event(number, status, moment):
    return (f"E{number}", "ORD-1", "NLN", status, moment)


ON_TIME = event(1, "Delivered", "2026-12-10T12:00:00Z")


def test_seed_is_big_enough(full):
    counts = dict(full.execute("SELECT source, COUNT(*) FROM inbox GROUP BY source").fetchall())
    assert counts["erp"] >= 50 and counts["tracking"] >= 150 and counts["billing"] >= 50


def test_second_run_changes_nothing(full):
    before = list(full.iterdump())
    load.load_folder(full, RAW)
    reconcile.reconcile(full)
    assert list(full.iterdump()) == before


def test_same_records_in_a_new_file_do_not_duplicate(full):
    before = {t: full.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("orders", "events", "invoices", "quarantine")}
    for source, name in load.FILES.items():
        file = next(RAW.glob(f"{name}*"))
        load.load_batch(full, source, file.read_text(encoding="utf-8"), "resent-" + file.name)
    after = {t: full.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in before}
    assert after == before


def test_nothing_disappears(con):
    for counts in load.load_folder(con, RAW).values():
        assert counts["read"] == counts["loaded"] + counts["duplicate"] + counts["quarantined"]


@pytest.mark.parametrize("source,content", [
    ("erp", ""), ("erp", "a,b\n1,2,3,4"), ("erp", "order_id\nORD-1"), ("tracking", "{broken"), ("tracking", "[1]\nnull\n7"),
    ("billing", "{broken"), ("billing", "[null, 5, {}]"), ("billing", '{"order_id": ["x"]}')])
def test_damaged_files_never_crash(con, source, content):
    counts = load.load_batch(con, source, content, "bad")
    assert counts["loaded"] == 0 and counts["quarantined"] == counts["read"]


def test_a_damaged_record_does_not_take_the_others_with_it(con):
    good = json.dumps(dict(zip(load.FIELDS["billing"], bill(1, 100))))
    text = f"[{good}, {good[:60]}, {good.replace('INV-1', 'INV-2')}, oops, {good.replace('INV-1', 'INV-3')}]"
    counts = load.load_batch(con, "billing", text, "billing")
    assert (counts["loaded"], counts["quarantined"]) == (3, 2)


def test_an_open_quote_damages_only_its_own_row(con):
    rows = [order(), order().replace("ORD-1,", 'ORD-2,"'), order().replace("ORD-1", "ORD-3")]
    counts = load.load_batch(con, "erp", "\n".join([HEADER, *rows]), "erp")
    assert (counts["loaded"], counts["quarantined"]) == (2, 1)
    q = con.execute("SELECT order_id, reason FROM quarantine").fetchone()
    assert tuple(q) == ("ORD-2", "row has 2 values, but the header has 9")


def test_erp_as_json_and_billing_as_csv(full, tmp_path):
    with open(RAW / "erp_orders.csv", encoding="utf-8") as f:
        (tmp_path / "erp_orders.json").write_text(json.dumps(list(csv.DictReader(f))), encoding="utf-8")
    with open(tmp_path / "invoices.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, load.FIELDS["billing"])
        writer.writeheader()
        writer.writerows(json.loads((RAW / "invoices.json").read_text(encoding="utf-8")))
    shutil.copy(RAW / "tracking_events.jsonl", tmp_path)
    con = connect(":memory:")
    load.load_folder(con, tmp_path)
    reconcile.reconcile(con)
    assert reconcile.total(con) == reconcile.total(full)


def test_a_corrected_order_in_a_later_file_closes_the_old_one(con, tmp_path):
    (tmp_path / "erp_orders.csv").write_text(f"{HEADER}\n{order(promised='soon')}", encoding="utf-8")
    (tmp_path / "erp_orders_2.csv").write_text(f"{HEADER}\n{order()}", encoding="utf-8")
    counts = load.load_folder(con, tmp_path)["erp"]
    assert (counts["loaded"], counts["quarantined"]) == (1, 1)
    assert con.execute("SELECT state FROM quarantine").fetchone()[0] == "replaced"


def test_run_without_any_files(tmp_path, monkeypatch, capsys):
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(run, "HERE", tmp_path)
    monkeypatch.setattr(sys, "argv", ["run.py"])
    run.main()
    assert capsys.readouterr().out.count("NO FILE") == 3


def test_a_file_that_did_not_arrive_is_skipped(con, tmp_path):
    (tmp_path / "erp_orders.csv").write_text((RAW / "erp_orders.csv").read_text(encoding="utf-8"), encoding="utf-8")
    assert list(load.load_folder(con, tmp_path)) == ["erp"]


def test_quietest_carrier_comes_first(full):
    first = reconcile.last_updates(full)[0]
    assert (first["carrier"], first["last"], first["on_the_way"]) == ("MRC", "2026-12-26T03:00:00+00:00", 1)


def test_quarantine_says_why(con):
    put(con, orders=[order(promised="25/12/2026")])
    assert con.execute("SELECT reason FROM quarantine").fetchone()[0] == \
        "promised_date '25/12/2026' is not a valid month/day/year date"


def test_unknown_carrier_code_is_not_a_missing_one(con):
    put(con, orders=[order(carrier="XYZ")])
    assert con.execute("SELECT reason FROM quarantine").fetchone()[0] == "carrier_code 'XYZ' is not a known carrier"


@pytest.mark.parametrize("text,expected", [("1240.5", "1240.5"), ("$1,240.50", "1240.50"), ("1.240,50", "1240.50"),
                                           ("213,26", "213.26"), ("1,240", "1240")])
def test_amounts(text, expected):
    assert str(parse.amount({"x": text}, "x")) == expected


@pytest.mark.parametrize("text", ["TBC", "-5", "0", "", None, "1.2.3", "NaN", "€50", "1.240", "9" * 30, "5\n6"])
def test_bad_amounts(text):
    with pytest.raises(parse.Unreadable):
        parse.amount({"x": text}, "x")


def test_times_become_utc():
    for text in ("2026-12-09T05:50:00-06:00", "2026-12-09T11:50:00Z", "2026-12-09T11:50:00", 1796817000):
        assert parse.timestamp({"x": text}, "x").isoformat() == "2026-12-09T11:50:00+00:00"


def test_on_time_and_billed_right_is_clean(con):
    assert put(con, [order()], [ON_TIME], [bill(1, 100)]) == {}


def test_delivered_at_the_last_minute_is_on_time(con):
    assert put(con, [order()], [event(1, "Delivered", "2026-12-10T23:59:59Z")]) == {}


def test_late_penalty(con):
    # 2 days x 5% x $1,000
    assert put(con, [order()], [event(1, "Delivered", "2026-12-12T12:00:00Z")]) == {("SLA breach", "delivered late"): 10000}


def test_standard_penalty_stops_at_the_cap(con):
    # 9 days x 2% is 18%, the cap is 10%
    assert put(con, [order("Standard")], [event(1, "Delivered", "2026-12-19T12:00:00Z")]) == \
        {("SLA breach", "delivered late"): 10000}


def test_stalled_and_overdue_share_one_cap(con):
    # 2 days late so $100 is owed, the cap is $250
    found = put(con, [order(promised="2026-12-26")], [event(1, "InTransit", "2026-12-26T17:00:00Z")])
    assert found == {("SLA breach", "overdue"): 10000, ("Stalled shipment", "stalled"): 15000}


def test_exactly_48_hours_is_not_stalled(con):
    assert put(con, [order(promised="2026-12-30")], [event(1, "InTransit", "2026-12-26T18:00:00Z")]) == {}


def test_events_are_sorted_by_time_not_arrival(con):
    assert put(con, [order()], [ON_TIME, event(2, "InTransit", "2026-12-08T12:00:00Z")]) == {}


def test_overcharge_tolerance(con):
    assert put(con, [order()], [ON_TIME], [bill(1, "102.00")]) == {}


def test_overcharge_counts_everything_above_contract(con):
    assert put(con, [order()], [ON_TIME], [bill(1, "102.01")]) == {("Billing overcharge", "above contract"): 201}


def test_foreign_bill_is_converted_first(con):
    # EUR 100 is $108
    assert put(con, [order()], [ON_TIME], [bill(1, "100,00", "EUR")]) == {("Billing overcharge", "above contract"): 800}


def test_second_bill_counts_in_full(con):
    assert put(con, [order()], [ON_TIME], [bill(1, 100), bill(2, 100, day="2026-12-14")]) == \
        {("Billing overcharge", "billed twice"): 10000}


def test_cancelled_order_bill_is_not_counted_twice(con):
    assert put(con, [order(status="Cancelled")], [ON_TIME], [bill(1, 100)]) == \
        {("Billing overcharge", "cancelled order"): 10000, ("Orphan or conflict", "contradictory status"): 0}


def test_scan_after_delivery_holds_the_unquestioned_part_of_the_bill(con):
    # $30 is an overcharge, the other $100 is held
    found = put(con, [order()], [ON_TIME, event(2, "InTransit", "2026-12-12T12:00:00Z")], [bill(1, 130)])
    assert found == {("Billing overcharge", "above contract"): 3000, ("Orphan or conflict", "contradictory status"): 10000}


def test_claim_counts_only_above_the_penalty(con):
    # 1 day late, so $50 is owed
    found = put(con, [order()], [event(1, "Delivered", "2026-12-11T12:00:00Z")], [bill(1, 70, kind="refund_claim")])
    assert found == {("SLA breach", "delivered late"): 5000, ("Orphan or conflict", "claim too high"): 2000}


def test_unknown_order_and_quarantined_order_are_told_apart(con):
    assert put(con, [], [], [bill(1, 100)]) == {("Orphan or conflict", "unknown order"): 10000}
    assert put(con, [order(promised="soon")]) == {("Orphan or conflict", "order in quarantine"): 10000}


def test_late_orders_are_split_by_tier(full):
    assert reconcile.sla_rate(full) == ({"Enterprise": 5, "Standard": 11}, 48)


def test_missing_carrier_is_filled_from_tracking(con):
    put(con, [order(carrier="")], [ON_TIME])
    assert tuple(con.execute("SELECT carrier, carrier_source FROM orders").fetchone()) == ("NLN", "tracking or billing")


def test_every_breakdown_adds_up_to_the_total(full):
    total = reconcile.total(full)
    for column in ("type", "carrier", "subtype"):
        assert sum(r["cents"] for r in reconcile.breakdown(full, column)) == total
    assert sum(r["cents"] for r in reconcile.ranked_fixes(full)) == total
    assert {r["name"] for r in reconcile.breakdown(full, "type")} == set(reconcile.TYPES)


def test_write_ups_match_the_database(full):
    texts = [write_up.carrier_email(full), write_up.customer_email(full)]
    texts += [write_up.root_cause(full, x) for x in full.execute("SELECT * FROM exceptions").fetchall()]
    for text in texts:
        assert write_up.mismatches(full, text) == []


def test_csv_adds_up_to_the_total(full):
    text = write_up.as_csv(full.execute("SELECT * FROM exceptions"))
    amounts = [r["impact_usd"] for r in csv.DictReader(io.StringIO(text))]
    assert sum(map(Decimal, amounts)) * 100 == reconcile.total(full)


def test_the_check_catches_wrong_values(full):
    assert write_up.mismatches(full, "ORD-9999 owes $123,456.78 on INV-1.") == ["$123,456.78", "INV-1", "ORD-9999"]


@pytest.mark.parametrize("promised,reason", [
    ("9999-12-31", "promised_date '9999-12-31' is more than two years from the export date"),
    ("05/12/2026", "promised_date 2026-05-12 is before order_date 2026-12-05")])
def test_dates_that_cannot_be_right(con, promised, reason):
    put(con, orders=[order(promised=promised)])
    assert con.execute("SELECT reason FROM quarantine").fetchone()[0] == reason


def held(con, order_id):
    return con.execute("SELECT * FROM quarantine WHERE order_id = ? AND source = 'erp'", (order_id,)).fetchone()


def test_fixing_a_date_releases_the_order(full):
    before = reconcile.total(full)
    q = held(full, "ORD-1032")
    row = {**json.loads(q["raw"]), "promised_date": "12/25/2026"}
    assert actions.fix_record(full, q["quarantine_id"], row, "Asha") == ("loaded", None)
    # INV-5035 for $220.15 was on hold only because of this date
    assert before - reconcile.total(full) == 22015
    entry = full.execute("SELECT * FROM audit_log").fetchone()
    assert (entry["who"], entry["action"], entry["order_id"]) == ("Asha", "Fix record", "ORD-1032")
    assert "promised_date from '25/12/2026' to '12/25/2026'" in entry["note"]


def test_a_bad_fix_stays_in_quarantine(full):
    q = held(full, "ORD-1032")
    row = {**json.loads(q["raw"]), "promised_date": "soon"}
    outcome, reason = actions.fix_record(full, q["quarantine_id"], row, "Asha")
    assert outcome == "quarantined" and reason == "promised_date 'soon' is not a known date format"
    assert held(full, "ORD-1032")["state"] == "waiting"
    assert full.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0] == 0


def test_changed_order_needs_replace(full):
    q = held(full, "ORD-1013")
    row = json.loads(q["raw"])
    assert actions.fix_record(full, q["quarantine_id"], row, "Asha")[0] == "quarantined"
    assert actions.fix_record(full, q["quarantine_id"], row, "Asha", replace=True)[0] == "replaced"
    assert full.execute("SELECT promised_date FROM orders WHERE order_id = 'ORD-1013'").fetchone()[0] == "2026-12-19"


def test_fixed_record_survives_loading_the_files_again(full):
    q = held(full, "ORD-1032")
    actions.fix_record(full, q["quarantine_id"], {**json.loads(q["raw"]), "promised_date": "12/25/2026"}, "Asha")
    before = list(full.iterdump())
    load.load_folder(full, RAW)
    reconcile.reconcile(full)
    assert list(full.iterdump()) == before


def test_renamed_column_waits_for_a_person(full):
    n, counts = actions.push_feed(full)
    assert n == 1 and counts["read"] == counts["loaded"] + counts["duplicate"] + counts["quarantined"]
    assert actions.renamed_columns(full) == {"promised_date": (["delivery_due"], 6)}
    assert full.execute("SELECT COUNT(*) FROM orders WHERE order_id LIKE 'ORD-20%'").fetchone()[0] == 0

    # one of the 6 also has a bad date
    assert actions.accept_column(full, "delivery_due", "promised_date", "Asha") == 5
    assert held(full, "ORD-2015")["reason"] == "promised_date '26/12/2026' is not a valid month/day/year date"
    found = {r[0] for r in full.execute("SELECT subtype FROM exceptions WHERE order_id LIKE 'ORD-20%'")}
    assert found == {"delivered late", "above contract", "billed twice", "overdue", "stalled", "order in quarantine"}

    # the next file with the same new name goes straight in
    actions.push_feed(full)
    assert full.execute("SELECT COUNT(*) FROM orders WHERE order_id LIKE 'ORD-202%'").fetchone()[0] == 5


def test_held_record_uses_our_name_for_the_column(full):
    actions.push_feed(full)
    actions.accept_column(full, "delivery_due", "promised_date", "Test")
    q = full.execute("SELECT * FROM quarantine WHERE batch = 'feed-1' AND source = 'erp' AND state = 'waiting'").fetchone()
    assert load.held_row(full, q)["promised_date"] == "26/12/2026"


def test_resolved_money_leaves_the_total(full):
    before = reconcile.total(full)
    top = write_up.top_exceptions(full)[0]
    actions.act(full, top["exception_id"], "Mark resolved", "Asha", "credited")
    assert before - reconcile.total(full) == top["impact_cents"]
    reconcile.reconcile(full)
    assert before - reconcile.total(full) == top["impact_cents"]
    actions.act(full, top["exception_id"], "Reopen", "Asha")
    assert reconcile.total(full) == before


def test_resolved_opens_again_if_the_amount_changes(con):
    put(con, [order(promised="2026-12-27")], [event(1, "InTransit", "2026-12-28T12:00:00Z")])
    x = con.execute("SELECT * FROM exceptions").fetchone()
    actions.act(con, x["exception_id"], "Mark resolved", "Asha")
    con.execute("UPDATE orders SET value_cents = 200000")
    reconcile.reconcile(con)
    assert con.execute("SELECT state FROM exceptions").fetchone()[0] == "Open"


def test_audit_log_cannot_be_changed(full):
    actions.act(full, write_up.top_exceptions(full)[0]["exception_id"], "Escalate", "Asha")
    for sql in ("DELETE FROM audit_log", "UPDATE audit_log SET who = 'x'"):
        with pytest.raises(sqlite3.IntegrityError):
            full.execute(sql)
