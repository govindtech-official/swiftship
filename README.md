# SwiftShip: where the money is going

SwiftShip keeps its orders, carrier tracking and bills in three systems that do not talk to each other.
This project loads all three, matches them with fixed rules, and puts a dollar amount on every late delivery, wrong bill, stuck shipment and record that does not match.

**Live dashboard: https://swiftship.streamlit.app**
No login needed. If nobody has used it for some hours it goes to sleep: press the button on the page and give it a minute.

![The dashboard](docs/dashboard.png)

SwiftShip is an assignment scenario. All companies, orders and amounts are made up.

## Run it

```
pip install -r requirements.txt
python run.py --fresh
streamlit run app.py
```

Needs Python 3.11 or newer. `run.py` loads the files, prints the totals and writes the reports to `outputs/`.
Run it again without `--fresh` and nothing changes, because every record was seen before.

Tests: `pip install -r requirements-dev.txt`, then `pytest`.

## What it found

| | |
|---|---|
| **Total at risk** | **$10,696.33** |
| SLA breaches | $5,165.24 |
| Orphans and conflicts | $2,833.68 |
| Billing overcharges | $1,603.02 |
| Stalled shipments | $1,094.39 |

16 of 48 due orders were late. The 5 Enterprise ones cost $3,945.16, the 11 Standard ones $1,220.08.
The same total by carrier is in `outputs/totals.txt`.

The three fixes worth the most:

1. Act on delay alerts before the promised date: $3,975.25
2. Hold bills and claims that do not match an order: $2,833.68
3. Chase every shipment that goes quiet or passes its date: $2,284.38

SwiftShip's own estimate is $18,000 a month. That includes manual spreadsheet work, which these files cannot show.
The sample has about 60 orders, so its total is not a forecast for the whole company.

## Where things are

| | |
|---|---|
| Part A, loading messy data | `data/raw/`, `swiftship/parse.py`, `swiftship/load.py` |
| Part B, matching and dollar amounts | `swiftship/reconcile.py`, `swiftship/rules.py` |
| Part C, root causes and emails | `swiftship/write_up.py`, `outputs/` |
| Part D, handover for the VP of Operations | [`CUSTOMER_HANDOVER.md`](CUSTOMER_HANDOVER.md) |
| Dashboard | `app.py`, `swiftship/paper.py`, `page/` |
| Stretch: fix and replay, dirty feed, decisions, AI wording | `swiftship/actions.py`, `swiftship/feed.py`, `swiftship/ai.py` |

`python trace.py ORD-1032` prints everything that happened to one order, from the raw rows to its exceptions.
`python seed.py` makes the sample data again.

## What is wrong in the sample data

67 order rows, 256 tracking events and 68 bills and claims, with these faults:

| Fault | In the sample | What happens to it |
|---|---|---|
| Sent twice | 14 events with the same ID, 4 orders, 2 invoices | Loaded once |
| Out of order | 115 events arrive after a later event of the same order | Sorted by the time they happened |
| Mixed dates and times | 3 date formats, 3 time formats | Turned into one format, UTC |
| Mixed currencies | 4 bills in EUR and 3 in GBP, some written like `213,26` | Converted to US dollars |
| No matching order | ORD-7701, ORD-7702, ORD-7703 | Shown as "Orphan or conflict" |
| Missing carrier code | 4 orders | Filled from tracking or billing if they agree |
| Same ID, different details | ORD-1013, EVT-0031 | Quarantine, a person decides |
| Cannot be read | 9 records, such as a cut-off event, `25/12/2026`, `next Friday`, `TBC`, a bill in JPY | Quarantine, with the exact reason |

## How it works

1. **Load.** Files can be CSV or JSON. Every raw record is kept, and ends as loaded, a repeat, or in quarantine. One damaged record never takes the rest of its file with it.
2. **Match.** Tracking events are sorted by when they happened, because webhooks arrive in any order. Each problem becomes one exception.
3. **Add up.** Money is whole US cents, and every total is a SQL sum of the exceptions table.
4. **Write.** Root causes and emails are templates filled from the database. If an ID or amount in the text is not in the database, `run.py` stops.

A later file, such as `data/raw/erp_orders_2.csv`, is loaded too. If it has a corrected copy of a quarantined order, the old copy is closed.

## On the dashboard

- Filter by carrier, tier or type, or click a bar. Click an exception to see its order, tracking and bills side by side.

![One exception with its order, tracking and bill](docs/one-exception.png)

- **Quarantine:** correct a record and replay it. The totals update at once.
- **Simulate dirty feed:** sends in new messy records. The ERP file has a renamed column, and its orders wait until someone says which column it is.
- **Approve dispute, Mark resolved, Escalate:** saved to an audit log that cannot be edited. Resolved money leaves the total, and comes back if the amount changes later.
- **Let AI explain these:** rewrites the three root causes in plain words. Code checks every ID, amount, date and number in the answer against the facts it was given. If one is not there, or the service does not answer, the template stays. The switch shows only when the host has a `GEMINI_API_KEY`.

Every visitor gets their own copy of the data, so nobody can break it for the next person.

## Assumptions to confirm

The brief does not set these. They are all in `swiftship/rules.py`.

- **Late penalty:** Enterprise 5% of order value per day, up to 25%. Standard 2% per day, up to 10%. Part of a day counts as a day.
- **Promised date:** the customer has until the end of that day, UTC.
- **Overcharge tolerance:** $2.00 or 2% of the contracted rate, whichever is larger. Beyond it, the full difference counts.
- **Exchange rates:** 1 EUR = 1.08 USD, 1 GBP = 1.27 USD.
- **Dates with slashes:** month/day/year. `25/12/2026` goes to quarantine, it is not guessed.
- **Export time:** 28 Dec 2026 18:00 UTC, so the same files always give the same answer.

## No dollar is counted twice

- If an order is late and stalled, the penalty owed so far counts as SLA, and only the part that can still be avoided counts as stalled.
- A bill that is already an overcharge is not counted again when the order also has a conflict.
- A refund claim counts only for the part above the late penalty.
- Tracking with no order counts as $0.00, because tracking alone does not show an amount.

## Known limits

- There is no login. The audit log saves whatever name is typed in.
- An order that arrives again with different details goes to quarantine. A person decides if it replaces the old one.
- A second carrier charge on the same order is treated as a repeat bill. A real extra charge would need its own type.
- If a carrier's feed stops, its shipments start to look stalled. The Quarantine tab shows when each carrier last sent an update.
- The AI check finds values that are not in the facts. It cannot find a correct value in the wrong place, or a wrong word next to it, so the facts stay one click away.
