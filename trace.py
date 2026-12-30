import sys
from pathlib import Path

from swiftship.db import connect
from swiftship.rules import usd


def show(title, rows, line):
    print(f"\n{title}")
    for r in rows:
        print("  " + line(r))


def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: python trace.py ORD-1032  (an order, event or invoice ID)")
    key = sys.argv[1].upper()
    con = connect(Path(__file__).parent / "data" / "swiftship.db")

    show("RECEIVED", con.execute("SELECT * FROM inbox WHERE upper(raw) || ' ' GLOB '*' || ? || '[^0-9A-Z]*' ORDER BY source, row_no", (key,)),
         lambda r: f"{r['source']} row {r['row_no']}, {r['outcome']}: {r['raw']}")
    show("QUARANTINE", con.execute("SELECT * FROM quarantine WHERE order_id = ?1 OR upper(record_key) = ?1", (key,)),
         lambda r: f"{r['source']} row {r['row_no']}, {r['state']}: {r['reason']}")
    for table, id_field, order_by in (("orders", "order_id", "order_id"), ("events", "event_id", "event_time"),
                                      ("invoices", "invoice_id", "invoice_date")):
        show(table.upper(), con.execute(f"SELECT * FROM {table} WHERE order_id = ?1 OR {id_field} = ?1 ORDER BY {order_by}", (key,)),
             lambda r: ", ".join(f"{k}={r[k]}" for k in r.keys() if k != "raw"))
    show("EXCEPTIONS", con.execute("SELECT * FROM exceptions WHERE order_id = ?1 OR invoice_id = ?1", (key,)),
         lambda r: f"{r['type']}, {r['subtype']}, {usd(r['impact_cents'])}: {r['detail']}")


if __name__ == "__main__":
    main()
