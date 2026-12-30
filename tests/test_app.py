import json
import re
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from swiftship import ai, load

APP = str(Path(__file__).parent.parent / "app.py")


@pytest.fixture
def app():
    return AppTest.from_file(APP, default_timeout=60).run()


def total(app):
    app.run()
    assert not app.exception
    summary = json.loads(app.get("bidi_component")[0].proto.json)["html"]
    return summary.split("data-roll='total'")[1].split(">")[1].split("<")[0]


def test_opens_with_the_right_total(app):
    assert total(app) == "$10,696.33"


def test_filters(app):
    for box, value in ((0, "KEX"), (1, "Enterprise"), (2, "Stalled shipment")):
        app.multiselect[box].select(value).run()
        assert not app.exception


def test_every_tab_opens(app):
    for tab in ("Root causes and emails", "Quarantine", "Audit log", "Rules used", "Exceptions"):
        app.session_state["tab"] = tab
        app.run()
        assert not app.exception


def test_resolve_and_reopen(app):
    app.button("Mark resolved").click().run()
    assert total(app) == "$9,251.29"  # ORD-1019 is $1,445.04
    app.button("Reopen").click().run()
    assert total(app) == "$10,696.33"


def test_feed_then_accept_the_renamed_column(app):
    app.button("feed").click().run()
    app.button("open_quarantine").click().run()
    app.button("use-promised_date").click().run()
    assert not app.exception
    assert app.session_state["con"].execute("SELECT COUNT(*) FROM orders WHERE order_id LIKE 'ORD-20%'").fetchone()[0] == 5


def test_two_renamed_columns_in_one_file(app):
    con = app.session_state["con"]
    load.load_batch(con, "erp", "order_id,customer,customer_tier,carrier_code,order_date,due,value,contract_rate_usd,status\n"
                                "ORD-9001,Test Co,Standard,NLN,2026-12-20,2026-12-29,500,50,Active", "renamed")
    app.session_state["tab"] = "Quarantine"
    app.run()
    for ours, theirs in (("promised_date", "due"), ("order_value_usd", "value")):
        app.selectbox(f"column-{ours}").select(theirs)
        app.button(f"use-{ours}").click().run()
        assert not app.exception
    assert con.execute("SELECT value_cents FROM orders WHERE order_id = 'ORD-9001'").fetchone()[0] == 50000


def test_fix_a_record(app):
    app.session_state["tab"] = "Quarantine"
    app.run()
    next(i for i in app.text_input if "promised_date" in i.label).set_value("12/25/2026")
    next(b for b in app.button if b.label == "Replay this record").click().run()
    assert total(app) == "$10,476.18"  # INV-5035 for $220.15 is no longer on hold


def test_ai_switch(app, monkeypatch):
    app.session_state["tab"] = "Root causes and emails"
    assert not app.run().toggle  # no key, no switch

    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setattr(ai, "ask", lambda facts, key: "ORD-1019 was late.")
    app.run().toggle[0].set_value(True).run()
    assert not app.exception
    causes = next(m.value for m in app.get("html") if "class='causes'" in m.proto.body)
    assert causes.count("Written by AI") == 1 and causes.count("Not in the records: ORD-1019") == 2


def test_changes_come_back_after_a_refresh(app):
    app.button("Escalate").click().run()
    again = AppTest.from_file(APP, default_timeout=60)
    again.query_params["visit"] = app.session_state["visit"]
    again.run()
    assert again.session_state["con"].execute("SELECT action FROM audit_log").fetchone()[0] == "Escalate"


def test_search_shows_an_order_without_exceptions(app):
    app.text_input[0].set_value("ord-1001").run()
    assert not app.exception
    assert "No exception matches ORD-1001" in app.caption[0].value


def test_bad_visit_in_the_link_gets_a_new_copy():
    app = AppTest.from_file(APP, default_timeout=60)
    app.query_params["visit"] = "../../app"
    assert total(app) == "$10,696.33"
    assert re.fullmatch("[0-9a-f]{12}", app.session_state["visit"])
