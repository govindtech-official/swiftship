from swiftship import load, paper


def test_text_from_a_file_cannot_add_html(con):
    header = ",".join(load.FIELDS["erp"])
    load.load_batch(con, "erp", f"{header}\nORD-1,<img src=x>,Enterprise,NLN,2026-12-05,2026-12-10,1000,100,Active", "erp")
    page = paper.slips(con, "ORD-1") + paper.printout([("Order", "")], [("ORD-1", "", ["<img src=x>"])])
    assert "&lt;img src=x&gt;" in page and "<img" not in page


def test_summary_splits_late_orders_by_tier(full):
    page = paper.summary(full, carriers=[], tiers=[], types=[])
    assert "16 of 48 due orders were late<br>5 Enterprise, 11 Standard" in page


def test_deadline_is_drawn_between_the_right_scans(full):
    slip = paper.tracking_slip(full, "ORD-1019")
    assert slip.index("Delayed") < slip.index("Promised date ended, 10 Dec 00:00") < slip.index("Out for delivery")


def test_order_on_time_has_no_deadline_line(full):
    assert "Promised date ended" not in paper.tracking_slip(full, "ORD-1001")


def test_record_in_quarantine_is_shown_with_its_reason(full):
    slip = paper.erp_slip(full, "ORD-1032")
    assert "No valid order ORD-1032" in slip and "is not a valid month/day/year date" in slip
