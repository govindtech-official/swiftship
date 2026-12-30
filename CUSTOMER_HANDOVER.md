# SwiftShip Customer Handover

## 1. Summary

- This tool matches orders, carrier tracking and bills to find money at risk. [View the sample dashboard](https://swiftship.streamlit.app).
- In 59 accepted sample orders, **$10,696.33 was at risk** on 28 December 2026, not guaranteed savings.
- Tomorrow morning, Accounts Payable should dispute Kestrel Express's bills and Operations should call Meridian Cargo.

## 2. Diagnosis

- Late delivery penalties: **$5,165.24**.
- Unmatched bills, conflicting records and excess customer claims: **$2,833.68**.
- Wrong carrier bills: **$1,603.02**.
- Stalled shipments: **$1,094.39** in further penalties that could still be avoided at the sample date.
- Ten orders arrived late; all had a delay warning on their promised date. Six more were overdue: 16 of 48 due orders (33.3%).
- Fourteen carrier bills were wrong: four repeat charges, seven above contract rates and three for cancelled orders.
- **$3,769.17** could be saved from wrong bills, unsupported claims and avoidable penalties. Another $1,761.92 is on hold, not a saving.
- Penalties already incurred are not counted as savings. Earlier action on delays can reduce next month's penalties.
- SwiftShip estimates losses of $18,000 a month, including manual work. The sample is small; calculate the actual monthly savings opportunity with real records after Week 4.

## 3. Day 1 and the next 30 days

- Today, SwiftShip sends order, tracking and bill files; an AntBox engineer loads them. Staff can review problems on the dashboard.
- There is no login yet. Keep the public dashboard on sample data until a private, secure version is ready.
- This tool prepares email drafts. SwiftShip staff check and send them.
- Day 1: Accounts Payable disputes $579.17 across six Kestrel Express invoices totalling $1,389.53. Request a credit note or proof by 5 January 2027.
- Day 1: Operations calls Meridian Cargo about ORD-1047 to confirm its location and arrange urgent delivery. Up to $786.29 was avoidable at the sample date.
- Day 1: The order team corrects promised dates for ORD-1032 and ORD-1044 and the order value for ORD-1038. Bills worth $638.70 are waiting.
- By Week 1's end, Accounts Payable disputes the remaining $1,023.85 with Meridian Cargo, BlueHaul and Northline Freight. Finance checks unsupported customer claims.
- Every morning, the Operations team checks "Delayed" warnings. The assigned shipment owner calls the carrier that day, before promised delivery where possible, and records the next action.

| Week | What we need from SwiftShip | Risk if delayed |
|---|---|---|
| Week 2 | IT sets up private staff login with AntBox and approves secure ERP access. After that, IT supplies daily order exports. | Real orders cannot be matched safely. |
| Week 3 | IT and carrier teams arrange tracking access; Finance supplies daily invoice files. | Delay warnings and wrong bills may be missed. |
| Week 4 | Finance supplies actual contract rates, penalties and exchange rates. IT completes access needed to review a full month of real records. | Savings estimates may be wrong. |

## 4. Runbook

**When a carrier stops sending updates**

- Step 1: Check "Quiet for" on the Quarantine page. If a carrier is quiet for 24 hours, act.
- Step 2: Do not rely on that carrier's stalled shipment warnings until fresh tracking is confirmed.
- Step 3: Operations calls the carrier that day for shipment locations and missing updates.
- Step 4: SwiftShip sends the updates to the AntBox engineer to load. Operations checks the shipment list again.
- Step 5: If not fixed by day's end, inform the Operations Manager, who escalates to the carrier's account manager.

**When held records keep increasing**

- Step 1: Check daily. If 10 or more records are held (11 today), review them that day and read each reason.
- Step 2: If the same column problem repeats, confirm the correct column with the file owner once. Choose "Use this column and replay".
- Step 3: For different problems, confirm and correct each record, then select "Replay this record".
- Step 4: Check that the held count falls. Finance reviews bills before payment; unresolved records go to the Operations Manager daily.

## 5. 30-day KPIs

Proposed targets. Count only money actually returned and wrong claims actually stopped.

| Number | Today (sample) | In 30 days (target) | Who checks |
|---|---|---|---|
| Money recovered from carriers | $0 recorded | $1,603.02 in refunds or credit notes | Finance |
| Wrong customer claims stopped | $0 recorded | $1,071.76 not paid | Finance |
| Late penalties | $5,165.24 | 25% lower for similar order volume, through same-day delay follow-up | Operations |
| Late orders | 33.3% (16/48) | 25% or less of due orders | Operations |
| Money on hold | $1,761.92 | $0 unresolved after review | Finance |

## 6. Please confirm

- Penalties: Enterprise 5% per day (cap 25%); Standard 2% (cap 10%). Part days count as full days. Can past penalties be claimed from carriers?
- Promised date: delivery is due by the end of that date, UTC.
- Bill difference allowed: $2 or 2% of the contract rate, whichever is higher. Beyond that, count the full difference.
- Exchange rates: EUR 1 = USD 1.08; GBP 1 = USD 1.27.
