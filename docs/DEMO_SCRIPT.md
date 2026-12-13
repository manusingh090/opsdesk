# OpsDesk demo script (Journeys A–E, about 7 minutes)

Before you present, reseed so every clock is fresh. Load the optional history too, so Journey E has trends to show and an export bigger than today's ~3,000-row cap (the six demo tickets are the same either way):

```powershell
docker compose exec api python -m app.db.seed --reset --history 50000
```

Wait 30 seconds after reseeding so the SLA monitor has auto-escalated the breached Northwind ticket. Open http://localhost:8080. Password for every account: the `OPSDESK_DEMO_PASSWORD` value (default `opsdesk-demo`).

---

## Opener: we spotted it before they wrote (proactive cases), about 45 seconds

**Say:** "Today's tool waits for the agency to complain. OpsDesk watches the bookings."

1. Sign in as **Sara Kapoor (Ops Lead)**. In **All open**, the case marked **Proactive**: *Booking 7731204 still unconfirmed 14h before check-in* (Lotus Trails). The watch opened it within a minute of seeding.
2. Open it: **Opened by OpsDesk**, P1 from the travel clock, the desk's message to the agency already in the Agency tab, and **Money at stake: SGD 770, guest's stay at risk**.
3. **Admin → Booking feed (demo)**: on booking **5520999** click **Supplier cancels**. A *Supplier cancelled booking 5520999: rebooking needed* case opens straight away, before Globetrek knows. "The agency hears it from us first."

## Journey A: one refund, three contacts (Problem 1, plus routing from Problem 2), about 90 seconds

**Say:** "Skyline Travels in Dubai cancelled a booking. They asked for the refund four days ago; the ticket was closed too early. They followed up this morning. Now they're writing a third time."

1. Sign in as **Skyline Travels** (`ops@skyline.demo`). Point out the agency sees only its own tickets.
2. **New ticket.** Enter TBOH **4471882** and tab out: hotel, supplier, check-in tomorrow and LCD fill in from the booking.
3. Subject: *Refund not received for cancelled stay*. Description: *Third time asking: the refund is still not credited and the guest was due to check in tomorrow.* Priority **P2** (agencies can only pick P2 to P4).
   - The intent box already says **Auto-detect: Refund delay (~86%)**. Leave it on auto.
4. **Create ticket.** It shows **P1**: check-in is within 24 hours, so the travel clock raised it, and the timeline says why. The agency sees the **linked case: 3**, both earlier contacts, and a clean public timeline with no internal routing detail.
5. Sign out; sign in as **Aisha Khan (Agent 07)** (`agent07@opsdesk.demo`). Open the new ticket (top of **My queue**; it opens on the right of the list).
6. Point out:
   - **Ownership → Why · 0.94:** *Keeps the booking with its owner · Middle East region · P1 skill · load 2/8 · owns #…*. "It came back to the agent who already owns this booking, and the reason is on screen."
   - **Money at stake:** *AED 4,850, refund owed to the agency*. Every case says what it's worth and what this problem risks, and the queue can be sorted by money at stake.
   - **Linked case:** the two earlier tickets on the same TBOH, linked automatically, with no third-party app. A case stays on one booking: tickets about other bookings are never pulled in.
   - **Timeline** (folded by default, click **Show**): classified, auto-linked, SLA set, routed, all internal and timestamped.

### Journey A extra: the playbook would have caught it, about 30 seconds

1. On Journey A's first ticket, the **Playbook: Refund delay** card shows 3 of 5 steps done. The required step *Set a reminder for the date you gave the agency* was skipped, which is exactly why Skyline came back on day 4.
2. On the open follow-up, click **Fill reply** (the refund template, filled for this booking), **Remind me in 48h** and **Move to pending**: three clicks, and each is ticked.
3. As the lead, **Playbooks** compares tickets that did every required step with those that skipped some (time to resolve, SLA met, CSAT), and lets the lead edit the steps.

### Journey A extra: the agency said so, about 30 seconds

1. Open Journey A's first, resolved ticket. Skyline rated it **Poor (2/5), effort hard**: *"We were told 2 working days. It is day 4…"*. That low score alerted Aisha, and today the agency could have answered **Not solved**, which reopens the ticket instead of starting a new one.
2. As the lead, open **Satisfaction**: CSAT, effort and not-solved rate by agent and by theme. Refund delay is the hardest theme for agencies, and every low score is listed with its comment.

## Journey B: routing by region, priority and availability (Problem 2), about 75 seconds

**Say:** "Today routing is hardcoded FIFO/LIFO triggers. Here every ticket goes to the best eligible agent, and the reason is on screen."

1. Sign in as **Sara Kapoor (Ops Lead)** (`lead@opsdesk.demo`). Open **Triage** → **Guest refused check-in: hotel says it is overbooked** (Globetrek, P1, TBOH 5520660).
2. **Ownership → See every agent's score.** Point out:
   - The formula with live weights, and one stacked bar per agent showing what each term contributed.
   - **Priya** leads (India region + P1 skill); **Rohan** is in-region but not cleared for P1.
   - **Not eligible:** Omar *Unavailable*, Wei *Off shift (works …)*. Eligibility is checked before scoring, so it can't be outweighed.
3. **Auto-route.** Owner: **Priya**, *Why: India region · P1 skill · load 0/4*. Ownership is clear and the reason is on the ticket and the timeline.
4. **Team** → click Priya's **On shift** to mark her **Unavailable**. Back on the ticket, **Auto-route**: it goes to **Rohan**, *India region · no P1 skill*. The timeline keeps both decisions.
5. **Routing** page: drag a weight. The what-if table shows who each urgent open ticket would go to under the new weights, next to today's pick, before anything is saved. With only a few open tickets the picks may not change; the point is that the lead tunes routing without a code change and sees the effect first.
6. Optional, follow the sun: sign in as **Lotus Trails** (`team@lotus.demo`) and raise a ticket on TBOH **7730881**. Wei, the only Asia Pacific agent, is off shift, so it goes straight to the best agent in another region (*out-of-region fallback*) instead of waiting in Triage.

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

### Journey C extra: the supplier answers by magic link, about 30 seconds

1. On the Journey C ticket's **Supplier and hotel** tab, click **Copy reply link** for BlueWave Beds. Open it in a private window: there is no sign-in, and only this conversation shows, without the agency's name.
2. Choose **Confirm the booking**, enter `HCN-88231` and send.
3. Back on the ticket, the reply shows *via supplier portal* and the owner gets a *Supplier answered* alert. Booking 4472610 is now confirmed, and Skyline's view says so. **Withdraw** kills the link.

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

## Self-service tracker (Problem 2: repeat contacts), about 45 seconds, after Journey A

**Say:** "Journey A happened because Skyline had no way to see the refund. Most of those follow-ups never need a person."

1. Sign in as `ops@skyline.demo` and open **Track a booking**. 4471882 (Journey A) is first: supplier approved, **2 days late**, and *Case #1002 is already open*. 4471777 is with the supplier and on track; 4471905 was credited.
2. Open **New ticket** and type TBOH 4471777: *You may not need a ticket. On track, expected by ...*. That ticket never gets written.
3. **Share status with the traveller** and open the link in a private window: the same stages, no sign-in, no amount or supplier.
4. As the lead, **Booking tracker** shows lookups, tickets avoided and traveller views. In **Booking feed** a refund move posts to any open ticket on that booking, and a refund a day late opens a proactive case.

## Multilingual desk (Problem 2: routing), about 45 seconds, after Journey B

**Say:** "TBO's agencies write in their own languages. Today a Spanish email waits for whoever reads Spanish."

1. As the lead, open Northwind's ticket on TBOH 6610808 (*Spanish* chip). The request and every reply show the English under the original. Clara doesn't speak Spanish, so the routing reason says *No Spanish speaker on shift; machine translation helps*. Her reply went out in Spanish, with her English kept beside it.
2. Sign in as `desk@globetrek.demo` and raise a ticket in Hindi (for example *होटल ने हमारी बुकिंग की पुष्टि नहीं की*). It goes to Rohan, and the reason starts with *speaks Hindi*.
3. **Team** shows each agent's languages; the lead can edit them. **Automations** has the *Machine translation* switch.

With an AI provider configured (`OPSDESK_LLM_API_KEY` and `OPSDESK_LLM_MODEL`), new tickets and replies are translated within seconds. On an agency ticket, **Reply in Spanish** previews the reply before sending. Without one, the button explains that translation is off.

## Account tiers (Problem 4: the right SLA for the right account), about 30 seconds, after Journey D

**Say:** "A platinum account and a two-booking agency shouldn't wait the same time."

1. As the lead, open **Accounts**. Globetrek is Platinum (P2 in 4h), Skyline Gold (6h), the rest Silver (8h). Each tier shows whether the promise is kept.
2. Move Northwind to **Platinum**: its open tickets get tighter deadlines at once, and their timelines say why. (Move it back afterwards.)
3. Signed in as an agency, **New ticket** shows its own service level.

## Partner API and webhooks (Problem 1: one place for every channel), about 45 seconds

**Say:** "Big agencies don't want another portal; they want their own systems to talk to ours."

1. Sign in as `team@lotus.demo` and open **Developers**. **Create key**: it is shown once, and only a hash is kept.
2. **Use the test receiver**, then **Send test**. Within seconds the delivery shows *200*, and the receiver shows *signature valid*.
3. Raise a ticket (in the portal, or with the curl in **Quick start** and the key). A `ticket.created` event arrives. Replies, status changes and proactive cases arrive the same way.
4. Point out that the key acts as Lotus: the API returns only Lotus's tickets, and it cannot create keys.

## SLA pause and holidays (Problem 4: a fair clock), about 30 seconds

**Say:** "A clock that keeps running while we wait for the agency, or over Christmas, punishes agents for things they can't control. But a guest's arrival waits for nobody."

1. In **All open**, Lotus's late check-in request (TBOH 7731900) shows **Paused · 21h left**: Wei asked for the flight number and it is pending on Lotus. It never shows as at risk while it waits.
2. Signed in as `team@lotus.demo`, reply on it: it goes back to open, and the deadline moves out by the time it spent waiting (the timeline says *+2h pending*).
3. As the lead, open **SLA calendar**: each region's holidays, and what a P3 or P4 raised now would get. Add a holiday for tomorrow: open P3/P4 tickets in that region move at once. (Remove it afterwards.)

## Shift handover (Problem 2: nothing dropped between shifts), about 30 seconds

**Say:** "Shift change is where tickets get lost: the next person doesn't know who is waiting on whom."

1. As the lead, open **Shift handover** and pick Rohan. His Journey D ticket is under **Act first**: *No reply sent to the agency yet*, SLA at risk, check-in in 2h, and his last note.
2. Choose Priya, tick **Reassign** and **Mark Rohan unavailable**, add a note, and **Hand over**. Every ticket gets an internal note, Priya owns them now, routing stops sending Rohan new work, and Priya gets one *Shift handover* alert.
3. With an AI provider, **AI summary** writes 3 to 6 bullets from the same facts first; it can only name tickets that are in the brief.

## Disruption mode (Problem 4 at scale), about 60 seconds, after Journey D

**Say:** "One hotel overbooks and three agencies write in within hours. Today three agents chase the same hotel and three agencies wait."

1. As the lead, open **Disruptions**: *Possible disruption: Problems at Marine Lights Hotel: 4 tickets from 3 agencies* (Globetrek twice, Skyline, Northwind).
2. **Declare incident**. An Escalation Manager owns it; every ticket joins, and each agency's case now says TBO is handling a wider disruption.
3. Write one update ("We are moving every affected guest to the Sea Breeze, 5 minutes away, at TBO's cost") and **Send to 3 agencies**. Open the Skyline ticket: the update is there, from the desk.
4. Optional, last: **Resolve incident** with a closing message and *Resolve every open ticket*. (This also resolves Journey D's Globetrek ticket, which is at the same hotel, so do it at the end.)

## Journey E: insights and data (Problems 5 and 6), about 60 seconds

**Say:** "Agencies tell us what's broken every day. Today those signals are trapped in tickets, AI help costs extra, and exports stop at about 3,000 rows."

This needs the optional history (`--history 50000`, see the top). Without it, Insights and export show only the demo tickets, there is no trend to point at, and the export is a dozen rows.

1. Sign in as **Sara Kapoor (Ops Lead)** (`lead@opsdesk.demo`). Open **Insights** under Workspace in the sidebar.
   - KPI row: tickets this week vs last week (about 1,900), repeat contacts, SLA missed, median time to resolve.
   - Top row: **Inventory / rate mismatch ▲ Rising** (about +110% on last week). Hover the sparkline to see the jump.
2. **Details** on that row: the mined phrases (*"portal differs"*, *"allotment synced"*) and the latest tickets. "No add-on: phrases come from the ticket text itself."
3. **Send to product backlog**, then **Create backlog item**. The theme now shows **OPS-1**: the insight reaches the roadmap.
4. Point at **Needs a theme**: about 50 low-confidence tickets that may be a new problem.
5. Open **Data export**, then **Prepare export** with no filters: **about 50,000 rows ready**. **Download** streams the whole file in under two seconds. Today's tool stops at about 3,000 rows.
6. **Suppliers** (Workspace): *On watch: Meridian Supply Co, Marine Lights Hotel*. Click **Why** on Meridian: its "hotel can't find booking" rate is about twice the desk's, and the score shows exactly where the points went. "Leverage for the next supplier review, from data we already have." (Needs the history; without it only the demo tickets count.)
7. Optional: choose **NDJSON** and set **Updated since** to show the incremental feed for near-realtime sync. Sign in as an agency and export: only that agency's rows.

## Optional extras (30 seconds each)

- **Live updates:** open two browser windows, the lead on **Escalations** and an agent on a ticket. Escalate in one; the other updates within a second (watch the **● Live** dot in the top bar).
- **Pilot gate:** as the lead, open **Pilot gate**. With the history it shows *Go, 3 of 3 gates passing*: repeat contacts linked into one case (100%), time to owner (about 20s) and an SLA breach rate of about 12% against the 21% baseline. Tighten a target to show the verdict flip to *Hold*. (Without the history, only the demo tickets count and it shows *Hold, 2 of 3*.) Below the gates, **Running cost vs Zendesk** answers the brief's "efficiently and economically": Zendesk at 9 seats × $215 is about $1,935 a month against OpsDesk's ~$150 hosting plus measured AI tokens, a saving of about 92%.
- **Email intake:** as the lead, open **Inbox** (agents see it in their sidebar only while emails wait to be placed) → **Deliver email** (the Skyline refund preset). A ticket appears *via email*, with the TBOH found in the text and the signature stripped. Try **Reply to the last Skyline email** (it lands on the same ticket) and **Same email delivered twice** (recorded once, no second ticket). The **Unknown sender** row waits for an agent to place it with an agency.
- **Kill switch:** as the lead, **Automations** → **Pause** auto-routing with a reason. A sidebar notice appears for every staff member, new tickets (try an email) stay in Triage with *Auto-routing is paused* on the timeline, and the Auto-route button is disabled. **Resume** puts it back; the change log shows both.
- **No double tickets:** the API test suite fires the same ticket four times at once with one `Idempotency-Key` and gets one ticket back.

- **Agency isolation:** as Skyline, search TBOH 5520417 (Globetrek's booking); it doesn't exist for them. Isolation is enforced by Postgres row-level security, not just the UI.
- **Internal notes:** as an agent, add a note on the **Internal** tab; sign in as the agency and it isn't there.
