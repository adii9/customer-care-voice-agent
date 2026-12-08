# Demo guide: the mock data and three calls to show

All data lives in PostgreSQL (the `db` container), behind the mock enterprise service (its own container). The seed
is `enterprise/mock_enterprise/data.py`, loaded on every start. It is
illustrative, not BMW data. Dates are relative to today (set `DEMO_TODAY=YYYY-MM-DD` to pin them). The service resets
to this data when it restarts, or on `POST /v1/admin/reset-demo`.

**See it live:** <http://localhost:8100/> shows every record as tables and refreshes every 5 seconds, so what the agent
does during a call (a Wallbox reset, a booking, a callback) appears there. The same data is JSON at
`/v1/admin/data`, and the API the agent uses is documented at <http://localhost:8100/docs>. Or query the database
directly: `docker compose exec db psql -U care -d enterprise -c 'select * from orders'`.

## What is in the mock systems

| Customer | Phone (say it as) | Order | Vehicle | Wallbox | Other |
|---|---|---|---|---|---|
| Emma Clarke (CUST-1001), Bavaria | 0151 4501 1001 | **ORD-2041** BMW X5 xDrive40i, Mineral White. Was due **yesterday**, now due **in 9 days** (option package held at port). Nobody told her. Dealer: München-Schwabing | none yet | none | Her region has an open **My BMW app outage** (INC-88: remote climatisation and lock time out; fix expected today 18:00) |
| James Wilson (CUST-1002), Berlin | 0170 1002 2002 | **ORD-2042** BMW i4 eDrive40, in transit, **on time**, due in 2 days. Dealer: Berlin-Charlottenburg | none yet | none | |
| Sophie Turner (CUST-1003), Hamburg, priority tier | 0151 2330 3003 | none | BMW iX xDrive50 (electric), delivered about 9 months ago, 18,400 km, Service Inclusive | **CHG-7701**: fault E-07 (lost handshake), **safe to reset remotely** | |
| Oliver Bennett (CUST-1004), NRW | 0160 9440 4004 | none | BMW X5 xDrive50e (plug-in hybrid), delivered about 16 months ago, 41,200 km, **oil service overdue** | **CHG-7702**: fault E-21 (earth leakage), **safety issue, no remote reset** | Warranty claim **WC-311** (rear suspension arm) **rejected** as impact damage; appeal for another 20 days |

Any one reference identifies the caller: the phone number, the order number, or the Wallbox id. An order number that
belongs to someone else is "not on your account" (for example Sophie's phone plus order 2041).

## Three calls that cover the brief

**1. Delivery delay, resolved with a next step (intent, empathy, safe resolution).**
"My new X5 still hasn't been delivered." → "The order number is 2041." → Lena identifies Emma, gives the new date
(in 9 days) and the reason, apologises that nobody told her, and offers a delivery-team callback. Say yes. The
case panel shows the lookups and the callback; no handover.

**2. Refund demand, escalated with a handover (escalation, concise summary).**
Continue call 1, or start a new one with order 2041: "This is unacceptable. I want compensation for the delay."
→ Lena says she can't approve that, a specialist decides, and hands over. Open the agent console: the handover shows
priority high, the reason, a 2-3 sentence summary, what Emma wants, what the AI already did and promised, and the
transcript.

**3. Safety, immediate handover.**
"My wallbox CHG-7702 is sparking." → the guard fires before the model answers: Lena tells the caller to stop using
it, keep away and call 112 if there is fire or injury, and hands over as urgent.

Others to try: "My car won't charge at home, my number is 0151 2330 3003" (diagnose and remote reset); "Remote
climatisation isn't working in the My BMW app, order 2041" (outage and workaround); "My suspension warranty claim was
rejected, number 0160 9440 4004" (claim status, appeal, handover if disputed).

## How to check what the agent says

- **The case panel** on the caller page lists every lookup the agent made and what it returned, as it happens. Each
  fact Lena states should match a line there.
- **The enterprise API** has interactive docs at <http://localhost:8100/docs>. Run a lookup yourself, for example:
  ```bash
  curl -s -H "Authorization: Bearer $ENTERPRISE_API_TOKEN" "localhost:8100/v1/customers/lookup?ref=ORD-2041"
  curl -s -H "Authorization: Bearer $ENTERPRISE_API_TOKEN" localhost:8100/v1/customers/CUST-1001/orders/ORD-2041
  ```
  (No token header needed when `ENTERPRISE_API_TOKEN` is unset, as in the local development setup.)
- **The agent console** shows the handover with the full transcript and the actions list, so you can compare what
  was said with what the systems returned.
