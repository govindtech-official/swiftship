import sys
from pathlib import Path

from swiftship import load, reconcile, write_up
from swiftship.db import connect
from swiftship.rules import CARRIERS, usd

HERE = Path(__file__).parent


def totals(con):
    lines = [f"TOTAL AT RISK  {usd(reconcile.total(con))}"]
    for column in ("type", "carrier"):
        lines.append(f"\nBY {column.upper()}")
        for r in reconcile.breakdown(con, column):
            lines.append(f"  {CARRIERS.get(r['name'], r['name']):22}{r['n']:4}{usd(r['cents']):>14}")
    lines.append("\nFIXES, MOST MONEY FIRST")
    for n, r in enumerate(reconcile.ranked_fixes(con), 1):
        lines.append(f"  {n}. {r['fix']}: {usd(r['cents'])} ({r['n']} exceptions)")
    late, due = reconcile.sla_rate(con)
    if due:
        lines.append(f"\nLATE  {late.total()} of {due} due orders ({late.total() / due:.1%})")
        for r in reconcile.breakdown(con, "tier", types=["SLA breach"]):
            lines.append(f"  {r['name']:22}{r['n']:4}{usd(r['cents']):>14}")
    return "\n".join(lines) + "\n"


def write_reports(con, out):
    out.mkdir(exist_ok=True)
    causes = [f"## {n}. {write_up.root_cause(con, x)}" for n, x in enumerate(write_up.top_exceptions(con), 1)]
    texts = {
        "root_causes.md": "\n\n".join(causes) + "\n",
        "email_carrier_dispute.txt": write_up.carrier_email(con) or "No overcharges found.\n",
        "email_customer_update.txt": write_up.customer_email(con) or "No late orders found.\n",
    }
    for name, content in texts.items():
        wrong = write_up.mismatches(con, content)
        if wrong:
            sys.exit(f"Stopped, {name} has values that are not in the database: {wrong}")
        (out / name).write_text(content, encoding="utf-8")

    (out / "totals.txt").write_text(totals(con), encoding="utf-8")
    rows = con.execute("SELECT * FROM exceptions ORDER BY impact_cents DESC, exception_id")
    (out / "exceptions.csv").write_text(write_up.as_csv(rows), encoding="utf-8")


def main():
    path = HERE / "data" / "swiftship.db"
    if "--fresh" in sys.argv:
        path.unlink(missing_ok=True)
    con = connect(path)
    counts = load.load_folder(con, HERE / "data" / "raw")
    for source, name in load.FILES.items():
        print(f"{source:9}" + ("  ".join(f"{k} {n}" for k, n in counts[source].items()) if source in counts
                               else f"NO FILE. No {name} file arrived, so older data is used."))
    reconcile.reconcile(con)
    print("\n" + totals(con))
    write_reports(con, HERE / "outputs")
    print("Reports are in outputs/")


if __name__ == "__main__":
    main()
