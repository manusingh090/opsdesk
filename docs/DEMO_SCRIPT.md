# OpsDesk demo script (Journeys A–E, about 7 minutes)

Before you present, reseed so every clock is fresh:

```powershell
docker compose exec api python -m app.db.seed --reset
```

Wait 30 seconds after reseeding so the SLA monitor has auto-escalated the breached Northwind ticket. Open http://localhost:8080. Password for every account: the `OPSDESK_DEMO_PASSWORD` value (default `opsdesk-demo`).

---

## Journey A: one refund, three contacts (Problem 1, plus routing from Problem 2), about 90 seconds

**Say:** "Skyline Travels in Dubai cancelled a booking. They asked for the refund four days ago; the ticket was closed too early. They followed up this morning. Now they're writing a third time."

1. Sign in as **Skyline Travels** (`ops@skyline.demo`). Point out the agency sees only its own tickets.
2. **New ticket.** Enter TBOH **4471882** and tab out: hotel, supplier, check-in tomorrow and LCD fill in from the booking.
3. Subject: *Refund not received for cancelled stay*. Description: *Third time asking: the refund is still not credited and the guest was due to check in tomorrow.* Priority **P2** (agencies can only pick P2 to P4).
   - The intent box already says **Auto-detect: Refund delay (~89%)**. Leave it on auto.
4. **Create ticket.** It shows **P1**: check-in is within 24 hours, so the travel clock raised it, and the timeline says why. The agency sees the **linked case: 3**, both earlier contacts, and a clean public timeline with no internal routing detail.
5. Sign out; sign in as **Aisha Khan (Agent 07)** (`agent07@opsdesk.demo`). Open the new ticket (top of **My queue**; it opens on the right of the list).
6. Point out:
   - **Ownership → Why · 0.94:** *Middle East region · P1 skill · load 2/8 · owns #…*. "It came back to the agent who already owns this case, and the reason is on screen."
   - **Linked case:** the two earlier tickets on the same TBOH, linked automatically, with no third-party app.
   - **Suggested:** other Skyline refund tickets on different bookings. "Exact TBOH matches link automatically; looser matches are only suggested. Click **Link** or **Dismiss**."
   - **Timeline** (folded by default, click **Show**): classified, auto-linked, SLA set, routed, all internal and timestamped.

## Journey B: routing by region, priority and availability (Problem 2), about 75 seconds

**Say:** "Today routing is hardcoded FIFO/LIFO triggers. Here every ticket goes to the best eligible agent, and the reason is on screen."

1. Sign in as **Sara Kapoor (Ops Lead)** (`lead@opsdesk.demo`). Open **Triage** → **Guest refused check-in: hotel says it is overbooked** (Globetrek, P1, TBOH 5520660).
2. **Ownership → See every agent's score.** Point out:
   - The formula with live weights, and one stacked bar per agent showing what each term contributed.
   - **Priya** leads (India region + P1 skill); **Rohan** is in-region but not cleared for P1.
   - **Not eligible:** Omar *Unavailable*, Wei *Off shift (works …)*. Eligibility is checked before scoring, so it can't be outweighed.
3. **Auto-route.** Owner: **Priya**, *Why: India region · P1 skill · load 2/4*. Ownership is clear and the reason is on the ticket and the timeline.
4. **Team** → click Priya's **On shift** to mark her **Unavailable**. Back on the ticket, **Auto-route**: it goes to **Rohan**, *India region · no P1 skill*. The timeline keeps both decisions.
5. **Routing** page: drag **Free capacity** up. The what-if table shows which urgent tickets would change owner, before anything is saved. "The lead tunes routing without a code change and sees the effect first."
6. Optional: the Lotus Trails (APAC) ticket in triage follows the sun to an agent in another region because Wei is off shift.

Reseed (or set Priya back to available) before running Journey A again.

## Journey C: a supplier thread survives a transfer (Problem 3), about 75 seconds

**Say:** "In today's tool, side-conversation recipients follow the ticket's group. Transfer the ticket and the next email goes to the wrong people. Here the recipients belong to the thread."

1. Sign in as **Aisha Khan (Agent 07)**. Open **Booking still on request, guest arrives tomorrow** (TBOH 4472610, in **My queue**).
2. Open the **Supplier and hotel** tab under the request. Point out:
   - **Recipients:** *BlueWave Beds, Reservations* (supplier) and *Corniche Pearl Hotel, Front office* (hotel), labelled "owned by this thread, unchanged by transfers".
   - The history: Omar started the thread, the supplier replied, Omar went off shift and the lead moved the ticket to Aisha. The **timeline** line *Transferred Omar → Aisha. 1 side conversation kept its recipients* proves it, and Aisha's follow-up was **delivered to** the same two.
3. **Transfer** (top right of the case) **→ Priya Nair.** The timeline adds *Transferred Aisha → Priya … kept their recipients*.
4. Type a follow-up and click **Send to 2 recipients**. It shows **Delivered to BlueWave Beds, Reservations, Corniche Pearl Hotel, Front office**: no delivery error, no broken thread.
5. Optional: **New side conversation** shows suggested recipients from the booking (supplier, hotel, regional TBO desk, agency), and any address can be added. **Log a reply received** records the supplier's answer against the thread.

## Journey D: travel clock and escalation (Problem 4), about 90 seconds

**Say:** "A Globetrek guest lands in three hours and the hotel says it has no booking."

1. Sign in as **Rohan Mehta (Agent 03)** (`agent03@opsdesk.demo`). Open **SLA at risk** (its count turns red in the sidebar when tickets are at risk).
2. Open **Hotel cannot find booking, guest arriving tonight** (TBOH 5520417).
   - **Travel clock:** about *1h left · at risk*, basis **check-in − 2h**. "A generic P2 SLA would give us 8 hours, which is after the guest is standing at reception."
3. **Escalate to EM** (top right of the case) → reason *Guest lands in 3h; supplier has not reconfirmed* → **Escalate**. Ownership moves to **Daniel Ortiz (EM)** and the reason shows in red.
4. Sign in as **Daniel Ortiz** (`em.global@opsdesk.demo`). The **Escalation queue** shows:
   - the ticket just escalated, and
   - **Change guest name before the last cancellation date** (Northwind), **auto-escalated by the SLA monitor**: its LCD − 2h deadline passed. Open it and show the timeline line *Auto-escalated … SLA breached*.
5. Optional: on the Globetrek ticket, **Return to agent queue** with a note. Ownership goes back to Rohan.

## Journey E: insights and data (Problems 5 and 6), about 60 seconds

**Say:** "Agencies tell us what's broken every day. Today those signals are trapped in tickets, AI help costs extra, and exports stop at about 3,000 rows."

Only the demo tickets are seeded (no bulk history), so Insights and export show just those tickets plus anything created during the demo. There is no built-in trend to point at.

1. Sign in as **Sara Kapoor (Ops Lead)** (`lead@opsdesk.demo`). Open **Insights** under Workspace in the sidebar.
   - KPI row: tickets this week vs last week, repeat contacts, SLA missed, median time to resolve.
   - Theme rows: the demo tickets grouped by theme, largest first.
2. **Details** on a row: the mined phrases and the latest tickets. "No add-on: phrases come from the ticket text itself."
3. **Send to product backlog**, then **Create backlog item**. The theme now shows **OPS-1**: the insight reaches the roadmap.
4. Point at **Needs a theme**: low-confidence tickets that may be a new problem.
5. Open **Data export**, then **Prepare export** with no filters, then **Download**. The export streams from the database with no row cap, unlike today's tool, which stops at about 3,000 rows.
6. Optional: choose **NDJSON** and set **Updated since** to show the incremental feed for near-realtime sync. Sign in as an agency and export: only that agency's rows.

## Optional extras (30 seconds each)

- **Live updates:** open two browser windows, the lead on **Escalations** and an agent on a ticket. Escalate in one; the other updates within a second (watch the **● Live** dot in the top bar).
- **Pilot gate:** as the lead, open **Pilot gate**: on a fresh seed it shows *Hold, 2 of 3 gates passing*. Repeat contacts linked into one case and time to owner (about 20s) pass; the SLA breach rate (25% of only a dozen demo tickets) is above the baseline. Loosen the breach baseline to show the verdict flip to *Go*.
- **Email intake:** as the lead, open **Inbox** (agents see it in their sidebar only while emails wait to be placed) → **Deliver email** (the Skyline refund preset). A ticket appears *via email*, with the TBOH found in the text and the signature stripped. Try **Reply to the last Skyline email** (it lands on the same ticket) and **Same email delivered twice** (recorded once, no second ticket). The **Unknown sender** row waits for an agent to place it with an agency.
- **Kill switch:** as the lead, **Automations** → **Pause** auto-routing with a reason. A sidebar notice appears for every staff member, new tickets (try an email) stay in Triage with *Auto-routing is paused* on the timeline, and the Auto-route button is disabled. **Resume** puts it back; the change log shows both.
- **No double tickets:** the API test suite fires the same ticket four times at once with one `Idempotency-Key` and gets one ticket back.

- **Agency isolation:** as Skyline, search TBOH 5520417 (Globetrek's booking); it doesn't exist for them. Isolation is enforced by Postgres row-level security, not just the UI.
- **Internal notes:** as an agent, add a note on the **Internal** tab; sign in as the agency and it isn't there.
