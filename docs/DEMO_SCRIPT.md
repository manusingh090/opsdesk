# OpsDesk demo script

The five journeys from the brief (A–E), each followed by the features we built beyond it. They run in this order because later steps depend on earlier ones (for example, the handover at the end picks up the Hindi ticket raised in Journey B).

- **Full run:** about 17 minutes.
- **8-minute cut:** only the rows marked ★ in the table.
- **5-minute run:** the brief's 3–5 minute script (linkage → routing → side conversation → escalate → insights), in [its own section](#the-5-minute-run) below.

## Before you start

Run one command. It reseeds so every clock is fresh, loads 50,000 history tickets so Insights, Satisfaction, Suppliers, Playbooks and the export have real volume, waits for the background jobs, and checks every moment this script relies on:

```powershell
.\scripts\demo-reset.ps1
```

(`./scripts/demo-reset.sh` on macOS or Linux.) It takes about two minutes and ends with a ✓ line per moment and "Ready for the demo". While it waits:
- the SLA monitor auto-escalates the breached Northwind ticket;
- the proactive watch opens the Lotus case;
- the arrival radar asks the risky hotels to reconfirm;
- the supplier ladder brings in Journey D's supplier escalations desk;
- the agency health on ticket headers catches up with the new data.

A ✗ line names what is missing. Run `docker compose exec api python -m app.demo check` to check again without reseeding.

Then open http://localhost:8080. Every account uses the password in `OPSDESK_DEMO_PASSWORD` (default `opsdesk-demo`); on the sign-in page, clicking an account fills its email.

| Account | Email | Used in |
|---|---|---|
| Sara Kapoor, Ops Lead | `lead@opsdesk.demo` | most segments |
| Aisha Khan, Agent 07 (Middle East) | `agent07@opsdesk.demo` | A, C |
| Rohan Mehta, Agent 03 (India) | `agent03@opsdesk.demo` | D |
| Daniel Ortiz, Escalation Manager | `em.global@opsdesk.demo` | D |
| Skyline Travels (Dubai) | `ops@skyline.demo` | A |
| Globetrek Holidays (Mumbai) | `desk@globetrek.demo` | B |
| Lotus Trails (Singapore) | `team@lotus.demo` | D, Close |

**AI features are optional.** Translation, the AI handover summary, reply drafts and AI triage need `OPSDESK_LLM_API_KEY` and `OPSDESK_LLM_MODEL`. Without them, every screen still works, and the AI buttons say why they are off. That is a point to make: nothing depends on the AI being up. To turn it on, follow [HOSTING.md](HOSTING.md) and check it with `docker compose exec api python -m app.demo ai`.

## Slides around the demo

The deck is [OpsDesk_Solution_v18.pptx](OpsDesk_Solution_v18.pptx) (11 slides, in this folder; the speaker notes hold detail for questions). Slide time is not counted in the 17 minutes. For the 5-minute run, show slides 10 and 11 at the end, or go straight to the app.

| Slide | When | What to do |
|---|---|---|
| 1–2: the idea, the six gaps | Before the app | About a minute. |
| **3: One screen, and a clock that follows the guest** | Before the app | 30 seconds. "This is the real product, not a mock-up." It is Journey A's follow-up as the agent sees it: the **case history** read from every linked ticket (the broken "48 hours" promise, the refund 2 days late, the first ticket's 2/5 and what this reply must do), the money, the travel clock and the owner with the reason. |
| 4: architecture | Before the app | 30 seconds: one Postgres, AI optional, 14 kill switches. |
| 5: the five journeys | Last slide before switching to the app | It lists what the panel is about to see. Then: "Let's do it live." |
| 6–9: features 1 to 25 beyond the brief | Questions only | The run has already shown most of them; the notes have a paragraph on each. |
| **10: cost against Zendesk, and the cost of misses** | After segment 13 | 30 seconds. What the seats cost, and what Skyline's bad week and the other misses cost. |
| 11: the ask | Close | Follows slide 10. |

**If the app or network fails:** play the backup video (*OpsDesk_5min_run_backup.mp4*, 85 seconds, captioned). It is the 5-minute run recorded from the real app; talk over it. To record it again after a reset: `cd frontend; $env:E2E_CHANNEL='msedge'; npm run e2e:record`, then convert `test-results/*/video.webm` with `ffmpeg -i video.webm -c:v libx264 -pix_fmt yuv420p OpsDesk_5min_run_backup.mp4`. Without the video, use the slides. They cover the main moments from real screens:
- slide 6 for the opener: the arrival radar, and Plan B;
- slide 3 for Journey A: case #1002, whose case history covers the linked tickets, the broken promise and the rating;
- slide 7 for the "any update?" answer and the silent supplier, and slide 9 for Skyline's health.

Then go on to slides 10 and 11. The screens come from a seed taken on 23 Dec, so live clocks and times will differ, and the counts may differ slightly.

## Run order

| # | Segment | Gap | Time | ★ |
|---|---|---|---|---|
| 1 | Opener: we spotted it before they wrote (proactive cases, arrival radar) | P1 P4 | 1:30 | ★ |
| 2 | Journey A: one refund, three contacts | P1 | 1:30 | ★ |
| 3 | Why Skyline came back: promise ledger, playbook, rating, tracker, instant answers, agency health | P1 P2 P5 | 2:15 | ★ promise, playbook and agency health |
| 4 | Journey B: routing by region, priority and availability | P2 | 1:15 | ★ |
| 5 | Multilingual desk | P2 | 0:45 | |
| 6 | Journey C: a supplier thread survives a transfer | P3 | 1:15 | ★ |
| 7 | The supplier answers by magic link | P3 | 0:30 | |
| 8 | Journey D: travel clock and escalation | P4 | 1:30 | ★ |
| 9 | A fair clock: account tiers, SLA pause, holidays | P4 | 0:45 | |
| 10 | Disruption mode and Plan B: one incident, every guest rehoused | P4 | 1:30 | ★ |
| 11 | Journey E: insights and data | P5 P6 | 1:00 | ★ |
| 12 | Suppliers and satisfaction | P5 | 0:45 | |
| 13 | Close: partner API, shift handover, pilot gate and cost | P1 P2 + ask | 1:45 | ★ pilot gate only |

P1 to P6 are the six gaps in the brief: no context, rigid routing, fragile threads, generic SLAs, lost insights, capped data.

## The 5-minute run

The brief asks for a 3–5 minute script: linkage → routing → side conversation → escalate → insights. This is that script, about 4:55, told as one agency's bad week: Skyline opens it with a third contact about the same refund and closes it as the account the lead calls this week. It uses the same seeded data as the full run, so reseed first (see *Before you start*). `frontend/e2e/five-minute-run.spec.ts` drives this exact run in a browser (CI runs it on every push), so if it passes, the run works.

**Set up:** sign each account in, in its own browser tab, before you start. Each tab keeps its own sign-in, so switching people is one click:
- Skyline Travels (`ops@skyline.demo`);
- Aisha Khan (`agent07@opsdesk.demo`);
- Sara Kapoor, the lead (`lead@opsdesk.demo`);
- Rohan Mehta (`agent03@opsdesk.demo`);
- Daniel Ortiz (`em.global@opsdesk.demo`).

| Time | Journey | What to show |
|---|---|---|
| 0:00 | — | **Say:** "Skyline Travels has written to us about one refund three times this week. Today's tool sees three tickets. OpsDesk sees one angry agency." |
| 0:15 | **A: linkage** (P1) | **Skyline tab** → **New ticket**, TBOH **4471882**. The booking fills in, and the intent says *Auto-detect: Refund delay*. Create it: it is **P1** because check-in is tomorrow, and the **linked case shows 3**. **Aisha tab** → open it from **My queue**. **Case history**: *3 contacts over 4 days*, our broken "within 48 hours" promise, the refund 2 days late, the 2/5 rating, and what this reply must do. |
| 1:15 | **A: "any update?"** | **Skyline tab** → ticket **#1002** → write *Any update on our refund please?*. OpsDesk answers at once: Aisha owns it, the refund is at *supplier approved*, 2 days late. "Answered in a second, and Aisha still owes a real reply: it never counts as ours." |
| 1:40 | **B: routing** (P2) | **Lead tab** → **Triage** → *Guest refused check-in* (Globetrek, P1). **See every agent's score**: Priya leads on India region + P1 skill; Omar is *unavailable* and Wei *off shift*. **Auto-route** → Priya, with the reason on the ticket. |
| 2:20 | **C: side conversation** (P3) | **Aisha tab** → *Booking still on request* (4472610) → **Supplier and hotel** tab. The recipients belong to the thread. **Transfer → Priya**, then send a follow-up: it is **delivered to the same recipients**. |
| 3:00 | **D: escalate** (P4) | **Rohan tab** → **SLA at risk** → *Hotel cannot find booking* (5520417). The **travel clock** card shows *58m left · at risk*: the deadline is 2 hours before check-in (the timeline says *check-in − 2h*). "a generic P2 SLA would give us 8 hours." **Escalate to EM** with a reason. **Daniel tab** → **Escalation queue**: this ticket, plus Northwind's that the SLA monitor escalated by itself. |
| 3:45 | **E: insights and data** (P5, P6) | **Lead tab** → **Insights**: top themes with sample tickets, **Inventory / rate mismatch ▲ Rising**. **Data export → Prepare export**: about **50,000 rows** in seconds. |
| 4:15 | **Back to Skyline** | **Accounts** → **Agency health**: Skyline first, **At risk · 44, ▼ −17**, with the reasons. **Pilot gate** → **Cost of misses**: about **₹18.6 lakh** in 30 days, Skyline the largest share. |
| 4:40 | — | **Say:** "Three tickets became one case; the agent knew why they were angry before replying; their chaser was answered in a second; and the lead knows to call Skyline this week, and what it costs not to." |

If you have a sixth minute, add the **pilot gate** from segment 13: *Go, 3 of 3*, and the running cost against Zendesk.

---

## 1. Opener: we spotted it before they wrote, 1:30 ★

**Say:** "Today's tool waits for the agency to complain. OpsDesk watches the bookings."

1. Sign in as **Sara Kapoor (Ops Lead)**. In **All open**, the case marked **Proactive**: *Booking 7731204 still unconfirmed 14h before check-in* (Lotus Trails). The watch opened it within a minute of seeding.
2. Open it:
   - **Opened by OpsDesk**;
   - P1 from the travel clock;
   - the desk's message to the agency already in the Agency tab;
   - **Money at stake: ₹52,500, guest's stay at risk**.
3. **Admin → Booking feed (demo)**: on booking **5520999** click **Supplier cancels**. A *Supplier cancelled booking 5520999: rebooking needed* case opens at once, before Globetrek knows. "The agency hears it from us first."
4. **Arrival radar**: every guest arriving in the next 24 hours, ranked by risk.
   - The Marine Lights arrivals score **80, high**: the hotel and its supplier are on the scorecard watch list, 3 other open problems at the hotel, a case open, arriving within 6 hours.
   - **Hotels asked**: with *Automatic reconfirmation* on, the radar already asked each high-risk hotel to reconfirm. It is usually 6 or 7, depending on the time of day you seed.
   - On Journey C's booking **4472610** click **Copy hotel link** and open it in a private window: no sign-in. Answer **The room is ready** with `CP-55120`. Back on the radar it shows **Reconfirmed** and its risk drops to 0.
   - "If the hotel reports a problem, or is silent 4 hours before check-in, OpsDesk opens the case itself."

## 2. Journey A: one refund, three contacts, 1:30 ★

**Say:** "Skyline Travels in Dubai cancelled a booking. They asked for the refund four days ago; the ticket was closed too early. They followed up this morning. Now they're writing a third time."

1. Sign in as **Skyline Travels**. The agency sees only its own tickets.
2. **New ticket.** Enter TBOH **4471882** and tab out:
   - hotel, supplier, check-in tomorrow and the last cancellation date (LCD) fill in from the booking;
   - the tracker card says a case is already open on this booking: "you may not need a ticket" (more on that in segment 3).
3. Subject: *Refund not received for cancelled stay*. Description: *Third time asking: the refund is still not credited.* Priority **P2** (agencies pick P2 to P4). The intent box already says **Auto-detect: Refund delay**.
4. **Create ticket.** It shows **P1**: check-in is within 24 hours, so the travel clock raised it, and the timeline says why. The agency sees the **linked case: 3** and a clean public timeline with no internal routing detail.
5. Sign in as **Aisha Khan (Agent 07)** and open the new ticket from **My queue**. Point out:
   - **Ownership → Why · 0.94:** *Keeps the booking with its owner · Middle East region · P1 skill · load …*. "It came back to the agent who already owns this booking, and the reason is on screen."
   - **Money at stake:** *₹1,16,400, refund owed to the agency*. The queue can be sorted by it.
   - **Linked case:** the two earlier tickets, linked automatically by TBOH, with no third-party app.
   - **Case history** (AI assist over linked history): *3 contacts from the agency about booking 4471882 over 4 days, across 3 tickets*. It reads every linked ticket:
     - Aisha's *"within 48 hours"* was not kept;
     - the refund is at *supplier approved, 2 days late*;
     - the first ticket was rated 2/5.

     It ends with what the next reply must do: say the promise was missed, give a new date, answer the complaint. "Nobody has to open three tickets to know why this agency is angry." With an AI provider, **AI summary** rewrites it from every message on the case, and **Draft reply** uses the same history.
   - The **Gold** badge: Skyline's account tier (segment 9).

## 3. Why Skyline came back, and how it doesn't happen again, 2:15 (★ promise, playbook and agency health)

1. **Promise ledger.** Open Journey A's first, resolved ticket. **Promises to the agency** shows Aisha's *"within 48 hours"*, **broken**: the reply was read, the due time set in Dubai time, and nobody went back to Skyline in time.
   - "Promises are tracked like SLAs: the owner is alerted before one lapses."
   - Open **Promises**: Journey C has *"within 3 hours"* coming due, and there is a kept rate per agent.
2. **Playbook.** On the same resolved ticket:
   - The **Playbook: Refund delay** card shows 3 of 5 steps done. The skipped required step is *Set a reminder for the date you gave the agency*. "That is exactly why Skyline came back on day 4."
   - On the new ticket, click **Fill reply** (the refund template, filled for this booking), **Remind me in 48h** and **Move to pending**: three clicks, each ticked.
3. **Rating.** The same resolved ticket shows Skyline's answer: **Poor (2/5), effort hard**, *"We were told 48 hours. It is day 4…"*. That score alerted Aisha. Today the agency would answer **Not solved**, which reopens the ticket instead of starting a new contact.
4. **Self-service tracker.** As Skyline, open **Track a booking**:
   - 4471882: supplier approved, **2 days late**, a case already open;
   - 4471777: on track;
   - 4471905: credited.

   **Share status with the traveller** opens a no-login page for the guest with no amounts or supplier.
5. **"Any update?" answered at once.** Still as Skyline, open the follow-up ticket (#1002). The card **When to expect an answer** says *Cases like this are usually resolved within about 11 hours*, worked out from hundreds of resolved refund-delay cases. The agency's list shows the same on every open ticket.
   - Write *Any update on our refund please?* and send. An answer from **TBO Ops Desk (automatic update)** appears at once:
     - Aisha owns it;
     - the refund of ₹1,16,400 is at *supplier approved*, 2 days late;
     - Aisha has been told, so there's no need to write again.
   - As **Aisha**, the answer is marked **Automatic · not a reply from us**. The case history now counts the agency chasing, and Aisha got one alert. "Most 'any update?' messages are answered in a second, and the agent still owes a real reply."
   - A real request ("change the dates") or a complaint is never answered automatically, and a ticket gets at most one automatic answer every 4 hours.
6. **Agency health.** As the lead, open **Accounts**. **Agency health** puts Skyline first: **At risk · 44, ▼ −17** against the 30 days before. The reasons:
   - repeat contacts and missed SLAs;
   - low ratings;
   - the broken promise and the late refund.

   "Call Skyline this week, before they move their bookings elsewhere." Agents see **Agency at risk ▼** on every Skyline ticket.

## 4. Journey B: routing by region, priority and availability, 1:15 ★

**Say:** "Today routing is hardcoded FIFO/LIFO triggers. Here every ticket goes to the best eligible agent, and the reason is on screen."

1. As the lead, open **Triage → Guest refused check-in: hotel says it is overbooked** (Globetrek, P1, TBOH 5520660).
2. **Ownership → See every agent's score:**
   - the formula with live weights, and one bar per agent;
   - **Priya** leads (India region + P1 skill); **Rohan** is in-region but not cleared for P1;
   - **Not eligible:** Omar *Unavailable*, Wei *Off shift*. Eligibility is checked before scoring, so it can't be outweighed.
3. **Auto-route** → **Priya**, *Why: India region · P1 skill · load 0/4*.
4. **Team** → mark Priya **Unavailable**. Back on the ticket, **Auto-route** → **Rohan**, *no P1 skill*. The timeline keeps both decisions. **Set Priya back to On shift** (segment 13 hands over to her).
5. Optional: on **Routing**, drag a weight. The what-if table shows who each urgent ticket would go to before anything is saved.

## 5. Multilingual desk, 0:45

**Say:** "TBO's agencies write in their own languages. Today a Spanish email waits for whoever reads Spanish."

1. As the lead, open Northwind's ticket on TBOH **6610808** (**Spanish** chip):
   - the request and every reply show the English under the original;
   - Clara doesn't speak Spanish, so the routing reason says *No Spanish speaker on shift; machine translation helps*;
   - her reply went out in Spanish, with her English kept beside it.
2. Sign in as **Globetrek** and raise a ticket in Hindi, e.g. title *होटल ने हमारी बुकिंग की पुष्टि नहीं की*, description *मेहमान परसों पहुँच रहे हैं और होटल के पास हमारी बुकिंग नहीं है।* It goes to **Rohan**, and the reason starts *speaks Hindi*.
3. **Team** shows each agent's languages (the lead edits them). With an AI provider, **Reply in Spanish** previews a reply before it is sent.

## 6. Journey C: a supplier thread survives a transfer, 1:15 ★

**Say:** "In today's tool, side-conversation recipients follow the ticket's group. Transfer the ticket and the next email goes to the wrong people. Here the recipients belong to the thread."

1. Sign in as **Aisha Khan** and open **Booking still on request, guest arrives tomorrow** (TBOH 4472610).
2. **Supplier and hotel** tab:
   - **Recipients:** BlueWave Beds (supplier) and Corniche Pearl Hotel (hotel), "owned by this thread, unchanged by transfers";
   - the timeline line *Transferred Omar → Aisha. 1 side conversation kept its recipients*.
3. **Transfer → Priya Nair**, then send a follow-up: **Delivered to BlueWave Beds, Reservations, Corniche Pearl Hotel, Front office**.

## 7. The supplier answers by magic link, 0:30

1. On the same tab, click **Copy reply link** for BlueWave Beds and open it in a private window: no sign-in, only this conversation, and no agency name.
2. **Confirm the booking**, enter `HCN-88231`, send.
3. Back on the ticket:
   - the reply shows *via supplier portal*;
   - the owner gets a *Supplier answered* alert;
   - booking 4472610 is now confirmed, and Skyline's view says so.

## 8. Journey D: travel clock and escalation, 1:30 ★

**Say:** "A Globetrek guest lands in three hours and the hotel says it has no booking."

1. Sign in as **Rohan Mehta** and open **SLA at risk → Hotel cannot find booking, guest arriving tonight** (TBOH 5520417).
   - **Travel clock:** about *1h left · at risk*, basis **check-in − 2h**.
   - "A generic P2 SLA would give us 8 hours: after the guest is standing at reception."
   - **Supplier and hotel** tab: Rohan wrote to the supplier's reservations desk 90 minutes ago and nobody answered. The guest arrives tonight, so after an hour the **supplier ladder** brought in their **Escalations** desk, wrote to both with the request repeated, and alerted Rohan. The line above the recipients says when it climbs to their account manager if they stay silent. "Nobody has to remember to chase the supplier's boss."
2. **Escalate to EM** → reason *Guest lands in 3h; supplier has not reconfirmed*. Ownership moves to **Daniel Ortiz** and the reason shows in red.
3. Sign in as **Daniel Ortiz**. The **Escalation queue** has:
   - this ticket;
   - Northwind's **Change guest name before the last cancellation date**, which was **auto-escalated by the SLA monitor** when its LCD − 2h deadline passed.

## 9. A fair clock: tiers, pause and holidays, 0:45

**Say:** "A platinum account shouldn't wait as long as a small agency, and a clock that runs while we wait for the agency, or over Christmas, punishes agents for things they can't control. But a guest's arrival waits for nobody."

1. As the lead, open **Accounts**:
   - Globetrek is **Platinum** (P2 in 4h), Skyline **Gold** (6h), the rest Silver (8h);
   - each tier shows whether its promise is kept.
   - Move Northwind to Platinum and its open tickets tighten at once. (Move it back.)
2. In **All open**, Lotus's late check-in request (TBOH 7731900) shows **Paused · 21h left**. It is pending on Lotus's answer and never shows as at risk while it waits. When Lotus replies, the deadline moves out by the time spent waiting. Click **Pending** on any ticket: it asks who we are waiting on. The agency pauses the clock; a supplier or another TBO team pauses it for a few hours at most (never for P1), so waiting on someone else can't hide a late ticket.
3. **SLA calendar** shows each region's holidays (Christmas, Boxing Day, Republic Day, UAE National Day…) and what a P3 raised now would get. P3 and P4 skip holidays; P1, P2 and check-in never do.

## 10. Disruption mode and Plan B: every guest rehoused, 1:30 ★

**Say:** "One hotel overbooks and three agencies write in within hours. Today three agents chase the same hotel and three agencies wait."

1. As the lead, open **Disruptions**: *Possible disruption: Problems at Marine Lights Hotel: 4 tickets from 3 agencies*.
2. **Declare incident**:
   - an Escalation Manager owns it;
   - every ticket joins;
   - each agency's case now says TBO is handling a wider disruption.
3. **Find rooms for everyone** (Plan B):
   - it holds the nearest equivalent free room for every affected booking: **Sea Breeze Residency, 4★, 0.5 km** for all four;
   - each is priced in rupees (hotels quoted in other currencies are converted);
   - the supplier is at fault, so TBO would cover any extra cost and claim it back from the supplier. Here the Sea Breeze costs less, so it shows **No extra cost**.

   **Confirm all 4 and tell the agencies**: four new bookings (8000001…), the old ones marked rebooked, and each agency gets the new booking in its case.
4. Write one update (*"Every affected guest is booked at the Sea Breeze, 5 minutes away, at TBO's cost"*) and **Send to 3 agencies**. Open the Skyline ticket: the new booking and the update are both there.
   - "A ticketing tool tracks the problem. This solved four stays in two clicks."
5. Plan B also works on a single ticket (the **Plan B: a room nearby** card on any staff ticket with a booking).
6. Don't resolve the incident during the demo: that also resolves Journey B's and D's tickets.

## 11. Journey E: insights and data, 1:00 ★

**Say:** "Agencies tell us what's broken every day. Today those signals are trapped in tickets, AI help costs extra, and exports stop at about 3,000 rows."

1. As the lead, open **Insights**:
   - KPI row: tickets this week vs last, repeat contacts, SLA missed, money at stake;
   - top row: **Inventory / rate mismatch ▲ Rising**;
   - **Emerging themes**: problems no theme covers yet, found in tickets the classifier couldn't place. This week: **Visa letter ▲ Rising** (none the week before). Over 30 days also *Rooming list* and *Loyalty points*. "The taxonomy doesn't have to know a problem exists for the desk to see it coming."
2. **Details**: the mined phrases and latest tickets. **Send to product backlog** → the theme shows **OPS-1**.
3. **Data export → Prepare export**: **about 50,000 rows ready**, and **Download** streams them in seconds.

## 12. Suppliers and satisfaction, 0:45

1. **Suppliers**: *On watch: Meridian Supply Co, Marine Lights Hotel*. **Why** on Meridian: its "hotel can't find booking" rate is about twice the desk's, and the score shows where the points went.
2. **Satisfaction**:
   - CSAT 82%, effort 3.8 of 5, by agent and by theme;
   - refund delay is the hardest theme;
   - every low score is listed with its comment.
3. **Playbooks**: for each theme, tickets that did every required step vs those that skipped some (time to resolve, SLA met, CSAT). The history is synthetic, so present this as how the measure works, not as a finding.

## 13. Close: partner API, shift handover, pilot gate and cost, 1:45 (★ pilot gate only)

1. **Partner API and webhooks** (0:45).
   - Sign in as **Lotus Trails** → **Developers** → **Create key**: shown once, and only a hash is kept.
   - **Use the test receiver** → **Send test**: the delivery shows *200*, and the receiver *signature valid*.
   - "Big agencies plug their booking engine straight in; the key sees only their own tickets."
2. **Shift handover** (0:30). As the lead, open **Shift handover** and pick **Rohan**.
   - The Hindi ticket from segment 5 is under **Act first** (*No reply sent to the agency yet*).
   - Choose **Priya**, tick **Reassign** and **Mark Rohan unavailable**, and **Hand over**: notes go on every ticket and Priya gets one alert.
   - "Nothing is dropped at shift change."
3. **Pilot gate** (0:30). **Pilot gate** shows *Go, 3 of 3 gates passing* (repeat contacts linked, time to owner, SLA breach rate against the baseline). **Running cost vs Zendesk**: 9 seats × ₹18,920 ($215) is about ₹1,70,280 a month, against OpsDesk's ~₹13,200 hosting plus measured AI tokens. Below it, **Cost of misses**: about ₹18.6 lakh in the last 30 days, mostly goodwill for missed SLAs and agent time on repeat contacts. "Every miss has a price; this is what OpsDesk is there to cut."
   - **Say:** "Pilot one desk for eight weeks; scale only if it beats Zendesk."

---

## Optional extras (about 30 seconds each)

- **Live updates:** two windows, the lead on **Escalations** and an agent on a ticket. Escalate in one; the other updates within a second (the **● Live** dot).
- **Email intake:** **Inbox → Deliver email** (Skyline refund preset). A ticket appears *via email*, with the TBOH found and the signature stripped. **Same email delivered twice** is recorded once.
- **Kill switches:** **Automations** pauses any automation with a reason, for example auto-routing, proactive cases, machine translation or the AI handover summary. Everyone sees a notice, and the change log keeps who and why.
- **Agency isolation:** as Skyline, search Globetrek's TBOH 5520417: it doesn't exist for them. This is enforced by Postgres row-level security, not just the UI.
- **Learned replies:** as the lead, **Templates → Learned from your best replies**: three replies agents keep typing by hand that agencies rate about 4.6 against their theme's 4.3, each used hundreds of times. **Add as template** and agents see it suggested on that theme; {tboh} and {hotel} fill in, [date] is left for them. The history's replies are synthetic.
- **Staffing forecast:** as the lead, **Team → Staffing forecast**: tickets expected per region per hour for the next 24 hours against who is on shift. Asia Pacific shows red while Wei is off shift, and India runs short around its busiest hours (Globetrek is the biggest account), for example *India is short 1 agent from 17:30 to 19:30 India time*. "Routing for tomorrow, not just today."
- **Group bookings:** as Wei or the lead, open #1011 *Wedding group GRP-7720: 2 of 8 rooms still on request*. The **Group booking** card shows all eight rooms: six confirmed, two waiting for the hotel. **Ask the hotel to reconfirm 2 unconfirmed rooms** sends one no-login link per room. A ticket Lotus raises about any other room of the group joins this case.
- **No double tickets:** the test suite fires the same ticket four times at once with one `Idempotency-Key` and gets one ticket.

## What each segment changes (reseed to run it again)

| Segment | Changes |
|---|---|
| 1 | a supplier-cancelled case on 5520999; booking 4472610 reconfirmed by the hotel |
| 2 | a new Skyline ticket on 4471882 |
| 3 | the playbook ticks, a reminder, the new ticket set to pending; an automatic answer on #1002 (the next one on that ticket waits 4 hours) |
| 4 | Priya unavailable (set her back), Journey B ticket routed |
| 5 | a Hindi ticket for Rohan |
| 6 | the Journey C ticket transferred |
| 7 | booking 4472610 confirmed |
| 8 | the Globetrek ticket escalated |
| 9 | the tier move, if not reverted |
| 10 | the Marine Lights incident; four guests rebooked at the Sea Breeze (its rooms are used up) |
| 13 | an API key and webhook for Lotus; Rohan unavailable and his tickets with Priya |

Run the reseed command at the top to start again.
