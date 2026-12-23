# OpsDesk

**Context-first operations ticketing for TBO's B2B travel desk.** Team Cache Me, TBO Hackathon 2026 (Zendesk problem statement).

Three contacts about one refund should be one case, not three tickets. OpsDesk links tickets by agency, TBOH and intent; routes them with a visible reason; sets SLAs from check-in and LCD; and escalates to Escalation Managers as a first-class action.

**Judging? Start with [docs/JUDGES.md](docs/JUDGES.md)**: the problem, what's different, how to see it in 5 minutes, and how we know it works, on one page.

> Status: Journeys **A** (context & linkage), **B** (routing), **C** (side conversations), **D** (travel-aware SLA & escalation) and **E** (insights & data) work end to end.

## Quick start

Needs Docker Desktop.

```powershell
Copy-Item .env.example .env   # then replace every change-me value
```

```powershell
docker compose up -d --build
```

Open http://localhost:8080. The API is on http://localhost:8000 (OpenAPI docs at `/docs`).

The database seeds itself on first start with the demo agencies, staff, 30 bookings and 11 demo tickets, covering each journey (listed at the top of `backend/app/db/seed.py`). Six bookings have no ticket, for raising your own. To reset the demo (timestamps are relative to "now", so reseed before presenting):

```powershell
docker compose exec api python -m app.db.seed --reset
```

By default there is no bulk history, so Insights, export and the pilot gate show only the demo tickets plus what you create. For the Insights / export part of the demo (Journey E), add 50,000 resolved tickets from the last 180 days, loaded with COPY in about 6 seconds. The demo tickets stay the same:

```powershell
docker compose exec api python -m app.db.seed --reset --history 50000
```

(or set `OPSDESK_SEED_HISTORY_TICKETS=50000` in `.env` to load it on every fresh start).

Before a demo, `.\scripts\demo-reset.ps1` (or `./scripts/demo-reset.sh`) does the reseed with history, waits for the background jobs and checks every moment of the demo script against the running app, ending with "Ready for the demo" or a ✗ line naming what is missing.

The history is synthetic but each agency has its own character, so the accounts don't look alike: Skyline (Dubai) is refund-heavy, chased often and slipping lately (at risk in Agency health); Globetrek (Mumbai, Platinum) is the biggest account and well served; Northwind (London) is mostly amendments and invoices with middling service; Lotus (Singapore) is a smaller account of special requests, served well. Marine Lights Hotel is a problem hotel: guests are not found there twice as often, and its deadlines slip whoever the agency is.

## Demo accounts

Every account uses the password in `OPSDESK_DEMO_PASSWORD` (default in `.env.example`: `opsdesk-demo`). The login page lists them when demo mode is on (`OPSDESK_DEMO_MODE=true`, as in `.env.example`).

| Role | Email | Notes |
|---|---|---|
| Agency | `ops@skyline.demo` | Skyline Travels, Dubai (Journey A) |
| Agency | `desk@globetrek.demo` | Globetrek Holidays, Mumbai |
| Agency | `help@northwind.demo` | Northwind Journeys, London |
| Agency | `team@lotus.demo` | Lotus Trails, Singapore |
| Ops agent | `agent07@opsdesk.demo` | Aisha Khan, Middle East, all priorities |
| Ops agent | `agent22@opsdesk.demo` | Priya Nair, Middle East + India, capacity 4 |
| Ops agent | `agent19@opsdesk.demo` | Omar Farouk, marked unavailable (routing skips him) |
| Ops agent | `agent03@opsdesk.demo` | Rohan Mehta, India (Journey D) |
| Ops agent | `agent11@opsdesk.demo` | Clara Jensen, Europe |
| Ops agent | `agent15@opsdesk.demo` | Wei Lim, Asia Pacific |
| Escalation Manager | `em.dubai@opsdesk.demo` | Layla Haddad, Middle East |
| Escalation Manager | `em.global@opsdesk.demo` | Daniel Ortiz, India / Europe / APAC / Americas |
| Ops lead | `lead@opsdesk.demo` | Sara Kapoor |

Demo script: [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md), with a 5-minute run in the brief's order (linkage → routing → side conversation → escalate → insights) told as one agency's bad week, an 8-minute cut and the full 16-minute run. How the system works inside, its weak spots and ranked improvements: [docs/SYSTEM_GUIDE.md](docs/SYSTEM_GUIDE.md). Turning on the AI and sharing a public link: [docs/HOSTING.md](docs/HOSTING.md).

Pitch deck: [docs/OpsDesk_Solution_v18.pptx](docs/OpsDesk_Solution_v18.pptx) (11 slides, with speaker notes):

| Slides | Content |
|---|---|
| 1 | The idea: three contacts, one case |
| 2 | The six gaps in Zendesk today, and how OpsDesk closes each |
| 3 | The agent's screen for case #1002, and the travel clock |
| 4 | Architecture and guardrails: what runs today, what comes at scale |
| 5 | The five journeys, assumptions and scope |
| 6–9 | Features 1 to 25 beyond the brief, with screens from the running app |
| 10 | Cost against Zendesk, and the cost of misses (features 26 and 27) |
| 11 | The pilot ask |

The demo script says when to show each slide. It also says which slides to use if the live app is unavailable.

## Feature checklist (mapped to the brief)

| Brief | Feature | Status |
|---|---|---|
| **P1 / MVP-1** | Tickets with title, description, agency, TBOH, priority, intent, check-in, LCD | ✅ |
| P1 | TBOH lookup enriches hotel, supplier, check-in, LCD, hotel time zone (mock TBO Booking API) | ✅ |
| P1 | Money at stake: bookings carry a value and currency; every ticket shows what its problem puts at risk (refund owed, amount that becomes non-refundable at the LCD with its deadline, the guest's stay before check-in) or just the booking value. Everything is in rupees: agencies are billed in INR, amounts are written the Indian way (₹1,16,400), and a booking or partner hotel in another currency (AED, GBP, SGD, USD, EUR) is converted at demo rates. Queues can sort by money at stake and Insights shows open value per theme | ✅ |
| P1 | Proactive cases: a watcher reads the bookings every minute and opens a case before the agency writes, when a booking is still on request within 24h of check-in or the supplier cancels it. One case per booking and rule, only when nobody is already working the booking; it goes through the normal pipeline and posts a message the agency sees in the case ("Opened by OpsDesk"). Kill switch: *Proactive cases*. A demo-only Booking feed page simulates the booking system's status reports | ✅ (agency sees it in the portal; emailing it is a follow-up) |
| P1 / P4 | Booking dates win: when a ticket has a TBOH, its check-in and LCD come from the booking, never from what the agency sends. Without a booking, agency dates are used and noted on the timeline (they must carry a time zone) | ✅ |
| P4 | Agencies pick P2 to P4. A ticket within 24h of check-in or LCD becomes P1 automatically (noted on the timeline); agents can set any priority later | ✅ |
| P1 | Exact TBOH match within an agency → auto-linked; linked case shown on the ticket. A case is one booking: confirmed same-intent links show as **Related** and never chain other bookings in | ✅ |
| P1 | Same agency + intent within 14 days → *suggested* link; agent confirms or dismisses | ✅ |
| P1 | Intent taxonomy (8 intents): manual select + ML auto-suggest (live while typing) | ✅ |
| P1 | Status flow New → Open → Pending → Resolved → Closed, Escalated branch | ✅ |
| P1 | Activity timeline: status, assignment, links, intent, SLA, escalations | ✅ |
| **P2 / MVP-2** | Assign / reassign / unassign; auto-route on create and on demand | ✅ |
| P2 | Routing on region + priority skill + load + linked-case owner, gated by shift window (time-based), availability and capacity | ✅ |
| P2 | Routing reason and score on the ticket; the full per-agent breakdown is saved on the timeline at decision time | ✅ |
| P2 | "See every agent's score": live breakdown per term (stacked bar + table), with the reason each ineligible agent was skipped | ✅ |
| P2 | Follow-the-sun: when a region is off shift, tickets go to the best out-of-region agent instead of waiting | ✅ |
| P2 | Routing page: lead tunes the weights, previews who the 25 most urgent open tickets would go to, then saves (logged with name and time) | ✅ |
| P2 | Views: triage, my queue, by region, by intent, linked case, at risk | ✅ |
| P2 | Merge a duplicate ticket (staff): closes it with a public "Merged into #N" note and a banner, copies its request and messages to the main ticket as an internal note, same agency and open tickets only | ✅ |
| P2 | Team page: toggle availability and watch routing change | ✅ |
| **P3 / MVP-3** | Internal notes vs external replies (DB-enforced: agencies never receive internal notes) | ✅ |
| P3 | Side conversations with an explicit recipient list (supplier, hotel, agency, TBO desk), not tied to the ticket's owner or group | ✅ |
| P3 | Recipients survive transfer, reroute, escalation and de-escalation; each transfer logs "kept their recipients" on the timeline | ✅ |
| P3 | Every outbound message stores who it was delivered to; recipient edits are explicit and logged with added/removed | ✅ |
| P3 | Recipient suggestions from the booking's supplier and hotel, the regional TBO desk and the agency; any address can be added | ✅ |
| P3 | Supplier replies logged against a recipient; threads close and reopen | ✅ (logged by an agent, or sent by the supplier through the no-login portal; reading them from email is next) |
| P3 | Supplier and hotel scorecard (Workspace → Suppliers): per supplier and hotel over 30 or 90 days, the hotel-can't-find and not-confirmed rates (against the desk rate), SLA breaches, supplier cancellations caught by the proactive watch, median side-conversation reply time and replies still waiting, and open money at stake. A 0–100 reliability score shows the points lost per factor; under 70 on 20+ tickets is flagged *Watch*. Each ticket shows its supplier's and hotel's record | ✅ |
| P2 | Transfer to a named agent (shows region, load, availability) | ✅ |
| P2 | Routing and Escalation Manager picks lock the staff rows before counting load, so two tickets routed at once cannot both take an agent's last slot | ✅ |
| **P4 / MVP-4** | Travel clock: `due = min(created + target[priority], check-in − 2h, LCD − 2h)` | ✅ |
| P4 | At-risk (70% elapsed or < 2h left) and breached flags in every queue, live countdown | ✅ |
| P4 | One-click escalate to an Escalation Manager (region-matched, least loaded); EM queue; return to agent | ✅ |
| P4 | SLA monitor auto-escalates breaches every 30s, once per deadline: a ticket the EM returns after its deadline stays with the agent, still flagged as breached | ✅ |
| P4 | Disruption mode: open supplier-side problem tickets from the last 48h are grouped by hotel (3+ tickets, 2+ agencies) and supplier (4+); each group is suggested as an incident. A lead or Escalation Manager declares it: an Escalation Manager owns it, every ticket joins (and later ones on arrival), each agency is told TBO is handling a wider disruption, one update reaches every affected agency (emailed to those who wrote in by email), and resolving can resolve every member ticket. Agents keep their tickets | ✅ |
| P2 | Self-service tracker: agencies check a booking or refund themselves (Track page, and on New ticket as soon as the TBOH is typed): the refund's four stages, expected date, whether it is late, and plain advice on whether a ticket is needed. A signed read-only link (14 days) lets the agency share status with its traveller without amounts, supplier or cases. Lookups not followed by a ticket within a day are counted as tickets avoided. When the booking system moves a refund, open tickets on that booking are told; a refund a day past its date opens a proactive case | ✅ |
| P2 | Multilingual desk: the language of every ticket and reply is detected offline at intake (12 languages, including romanised Hindi). Routing prefers the best-scoring agent who speaks it (owners of the same case still come first) and the reason says so; with no speaker on shift it says that too. With an AI provider, agents see an English translation under the original and can preview a reply in the agency's language before sending (the English is kept beside it; agencies never see the translations). Personal details are masked first, and a "Machine translation" kill switch stops it. The lead sets each agent's languages on the Team page | ✅ |
| P4 | Agency tiers and account-aware SLAs: each agency is Platinum, Gold or Silver, and the tier scales the priority targets (P2: 4h, 6h, 8h); the travel clock still caps every deadline. Queues sort by the SLA, so bigger accounts surface sooner. The Accounts page shows each tier's promise and whether it is kept (SLA met %, at risk, breached, open booking value); the lead moves an agency between tiers and its open tickets get the new deadline at once, noted on their timelines. Agencies see their own service level when they raise a ticket | ✅ |
| P2 | Partner API and webhooks: an agency creates API keys on its Developers page (shown once, stored as a hash, revocable, 120 requests a minute). A key acts as the agency, so row-level security limits it exactly like the portal, and it cannot manage keys or webhooks. Webhooks send every change the agency can see (`ticket.created`, `ticket.status_changed`, `ticket.replied`, `ticket.updated`) as signed JSON (`X-OpsDesk-Signature`, HMAC-SHA256 with a timestamp). They are queued in the same transaction as the change and retried 5 times; https only, never to internal addresses. In demo mode a built-in test receiver checks the signatures | ✅ |
| P3 | Supplier portal by magic link: the agent copies a reply link for a supplier or hotel on a side conversation. They open it with no account and see only that conversation (no agency name, no ticket). They can reply, or in one click confirm (with the confirmation number), say they cannot honour the booking, or ask for more time. The answer lands in the thread tagged *via supplier portal* and the owner is alerted. A confirmation also marks an unconfirmed booking confirmed and tells the agency. Links are signed, last 7 days, die when the person is removed, and can be withdrawn. The thread shows whether the link was opened | ✅ |
| P2 | Satisfaction and effort: when a ticket is resolved the agency answers three one-click questions: satisfaction (1–5), how easy it was (1–5), and whether it is really solved. "No" reopens the ticket at once, and a score of 2 or less alerts the owner. Portal users answer on the ticket; agencies that wrote in by email get a signed no-login link through the outbox. The Satisfaction page (lead and EM) shows CSAT (share of 4s and 5s), effort, response rate and not-solved rate, by agent and by theme, with every low score and its comment. History comes with answers that are worse when the SLA was missed | ✅ |
| P4 | SLA pause and holiday calendars: while a ticket is Pending (waiting on the agency) its priority clock is paused. It shows *Paused · Xh left*, is skipped by the at-risk and breach checks, and the time pending is added back when it leaves Pending. Check-in and the LCD never pause, and the SLA monitor restarts the clock if one of them becomes what decides the deadline. P3 and P4 targets skip each region's public holidays (local midnight to midnight); P1 and P2 run every day. The lead keeps the calendar on the SLA calendar page, which previews the deadline a ticket raised now would get, and each change recalculates that region's open P3/P4 tickets | ✅ |
| P2 | Shift handover: a brief of an agent's open tickets, grouped Act first, Waiting on others, Watch. For each ticket it gives the next step OpsDesk can see (agency replied and needs an answer, waiting on the agency, waiting on or answered by a supplier, escalated, nothing sent yet) and what is urgent (SLA at risk or breached, check-in within 24h, P1, a reminder due soon). It is built by rules from OpsDesk's own data. With an AI provider and its own kill switch, a short summary is written from those facts: masked, ticket numbers checked, editable. Handing over writes an internal note on every ticket and can reassign them and mark the agent unavailable; the incoming agent gets one alert. Leads and EMs can hand over for anyone | ✅ |
| P3 | Resolution playbooks: each theme has a checklist on its tickets (staff only). Required steps are the ones that, skipped, bring the agency back; some act in one click (fill the named reply template, set a reminder, move to Pending). Resolving with required steps open asks first and is written on the timeline. Leads edit the playbooks, and the Playbooks page compares tickets that did every required step with those that did not: time to resolve, SLA met, CSAT and not solved (history is synthetic) | ✅ |
| P1 | Promise ledger: staff replies to agencies are read for time commitments ("within 2 working days", "in 3 hours", "by tomorrow", "by Friday", "by 15 Dec") in a sentence that commits to something. Each becomes a promise due in the agency's time zone; working days skip weekends and the region's holidays. The owner is alerted before it lapses. At due time it is kept if the agency was updated since, otherwise broken (alert and timeline). Shown on the ticket, a Promises page with each agent's kept rate, and the shift handover | ✅ |
| P4 | Arrival radar: every arrival in the next 24h ranked by risk (unconfirmed, supplier cancelled, open disruption, hotel or supplier on the scorecard watch list, other open problems at the hotel, a case open, arriving within 6h). Hotels reconfirm through a signed no-login link with their confirmation number; a reported problem, or silence 4h before check-in (never under an hour after asking), opens a proactive case. With the "Automatic reconfirmation" switch, high-risk hotels are asked automatically | ✅ |
| P4 | Plan B rebooking: for a guest refused or a booking lost, the 3 best equivalent rooms nearby from availability (a mock of TBO's inventory: same city, same or better stars, by distance and price difference in the agency's currency). Hold for 2h, then confirm: a new booking for the same dates, the old one marked rebooked, the agency told. If the supplier is at fault TBO covers the difference and records a claim against the supplier. In a disruption, "Find rooms for everyone" rehouses every affected guest at once | ✅ |
| P1 | Instant answers to "any update?": when an agency message only asks for an update (short, a chase phrase, no new request, complaint or ask for a manager), OpsDesk answers at once, in the portal or by email, with the case's real status: who owns it, the refund's stage and whether it is late, our open promise and when it is due in the agency's time, and how long cases like this usually take. The owner gets one alert. The answer is marked *Automatic · not a reply from us*, so case history still counts the chase, the handover still says a reply is owed and no promise is kept by it. At most one per ticket every 4 hours, none within 15 minutes of a staff reply. Kill switch: *Instant answers* | ✅ |
| P1 | Resolution time for agencies: every open ticket shows how long cases like it usually take (median and 80th percentile of the last 90 days of resolved tickets, for the most specific group with 20+ cases: intent, priority and region, then broader), on the ticket and in the agency's list: *usually resolved in ~10h*, *longer than usual* or *waiting for your reply*. History, not a promise | ✅ |
| P5 | Agency health and churn warning: one score out of 100 per agency over 30 days from repeat contacts, SLA missed, low ratings, broken promises, refunds late now and open escalations (each capped); healthy, watch or at risk, with the reasons and a trend against the 30 days before. Leads and EMs see the ranked list on Accounts (*1 to call this week*); agents see *Agency at risk* on that agency's tickets | ✅ |
| P3 | Supplier escalation ladder: each supplier and hotel has a ladder of contacts (first desk, duty desk, manager). When one does not answer a side conversation in time after our last message (1h for P1, 2h P2, 4h P3, 8h P4, at most 1h when check-in is under 12h away), OpsDesk adds their next contact to the thread, writes to everyone with the request repeated, logs it and alerts the owner; at the top it tells the owner to call. The thread shows who we are waiting on and when the ladder climbs next. Kill switch: *Supplier escalation ladder* | ✅ |
| Pilot | Cost of misses: on the Pilot page, what the last 30 days of misses cost in rupees, against the 30 before: goodwill credits for SLAs missed (by tier) and broken promises, agent time spent on repeat contacts, and Plan B differences paid up front for suppliers at fault (shown as recoverable). Instant answers are credited with the agent time they saved. By agency, with every assumption listed on the page | ✅ |
| P5 | Learned replies: replies agents keep typing by hand that agencies rate well become template proposals. Over 90 days, staff replies on resolved tickets are reduced to their shape ({tboh}, {hotel}, [date], [amount]); a shape on one theme used 15+ times, with 8+ ratings averaging 4+ and 0.3 above the theme, and not already covered by a template, is proposed on the Templates page (lead, EM). **Add as template** or **Dismiss**; nothing changes until a person approves. The history includes synthetic agent replies for this | ✅ |
| P2 | Staffing forecast: on the Team page (lead, EM), tickets expected per region per hour for the next 24 hours (the region's last 28 days spread over a business-day curve in local time, plus high-risk arrivals and open disruptions) against agents on shift (an agent covering two regions counts half in each, at 4 tickets an agent-hour). Shortfalls read as sentences: *Asia Pacific is short 1 agent from 06:00 to 15:00 Singapore time*. Assumptions are listed on the card | ✅ |
| P4 | Waiting on a supplier or another team: **Pending** asks who the ticket waits on. The agency pauses the SLA without limit (as before); a supplier or another TBO team pauses it for at most 1h (P2), 4h (P3) or 8h (P4) and never for P1, after which the SLA monitor restarts the clock and logs why. A supplier's answer on a side conversation (logged or through the portal) moves a ticket waiting on a supplier back to Open. The handover says who a pending ticket waits on and whether its clock still runs | ✅ |
| P5 | Emerging themes: on Insights, tickets the classifier could not place are grouped by word pairs that recur among them, are rare elsewhere and are not used by the intent taxonomy (pairs never span sentences; groups that share tickets or a distinctive word merge). Each theme shows its tickets, sample tickets and whether it is rising this week. The seeded history includes three such topics: rooming lists, loyalty points and, new this week, visa letters | ✅ |
| P1 | Group bookings as one case: bookings sharing a group reference (a wedding, a conference block) are one case. A ticket about any room links to the group's other tickets automatically (*Same group booking GRP-7720*), and staff see a **Group booking** card with every room's status and whether the hotel was asked to reconfirm it. **Ask the hotel to reconfirm N unconfirmed rooms** sends the arrival radar's no-login link for each, once. Seeded: Lotus's wedding block GRP-7720, 8 rooms at Marina Bay Lotus tomorrow, two on request (#1011) | ✅ |
| UX | Phones: under 768px the sidebar becomes a slide-over menu (button in the top bar), the ticket list and a case show one at a time, the ticket page runs in one column, and wide tables scroll inside their cards. Every agency page (Our tickets, a ticket, Track, New ticket, Export, Developers) fits 375px with no sideways scrolling | ✅ |
| **P5 / MVP-5** | Theme on every ticket (from intent; re-tagged when an agent corrects the intent) | ✅ |
| P5 | Insights view: top themes this week or 30 days, change vs the previous period, 8-period trend, share, repeat-contact rate, SLA-missed rate, median resolve time, agencies affected | ✅ |
| P5 | "Rising" flag (≥ 20 tickets and ≥ +25%); phrases mined from ticket text per theme (class-based TF-IDF, no LLM); sample tickets | ✅ |
| P5 | Suggested link to product: send a theme to the product backlog (mock tracker, `OPS-<n>`), shown against the theme | ✅ |
| P5 | "Needs a theme": low-confidence classifications surfaced as candidates for new themes | ✅ |
| P5 | Agent intent corrections logged (`intent_corrected`) as retraining data | ✅ logged; retraining job not built |
| P5 | AI assist over linked history (stretch): a **Case history** card on staff tickets reads every linked ticket (same booking and confirmed related) and says how often the agency has written and how many times since our last update, every promise and whether it was kept, the refund's stage, escalations and earlier ratings, then what the next reply must do. Built by rules, so it works without an AI provider; with one, **AI summary** rewrites it from every message on the case (masked, ticket numbers checked, unknown long numbers replaced with [check]) and **Draft reply** reads the same history. Kill switch: *AI case history* | ✅ |
| **P6 / MVP-6** | Durable Postgres storage; refresh never wipes the queue | ✅ |
| P6 | Uncapped export: CSV or NDJSON, streamed from a server-side cursor (with the optional history: about 50,000 rows, 14.6 MB in ~1.6s) | ✅ |
| P6 | Export filters: created range, status, priority, region, intent; signed 2-minute download link, usable from scripts | ✅ |
| P6 | Incremental sync: `updated_since` returns only rows changed after a cursor | ✅ (polling; event stream at scale) |
| P6 | Agencies can export their own tickets; row-level security keeps it to their rows | ✅ |
| P6 | Retention and archiving: closed cases resolved more than 12 months ago (`OPSDESK_ARCHIVE_AFTER_DAYS`) are moved every 6 hours to the archive, one gzipped NDJSON file per agency and month (a Docker volume standing in for object storage), with the full record (ticket, comments, timeline, side conversations, links, rating). An index keeps them findable and the Export page lists archived months to download; an agency sees only its own. Kill switch: *Archive closed cases*. The demo history is 180 days old, so nothing is archived in the demo | ✅ |
| P6 | Live updates: queues, tickets, counts and the team page refresh within about a second of any change, over WebSocket (Postgres LISTEN/NOTIFY); polling every 60s as a fallback | ✅ |
| P6 | Presence: a ticket shows which other staff have it open and who is typing (agency reply, internal note or supplier message), and warns above the send button when someone else is typing in the same kind of box. Staff only; nothing is stored | ✅ |
| P6 | Alerts: a bell in the top bar (staff) with an unread count and the latest 20 alerts. You are alerted when someone @mentions you in an internal note, when a ticket is assigned or routed to you or returned to you by an EM, when the agency replies on your ticket (portal or email), when your ticket becomes at risk (once per deadline) or breaches and is auto-escalated, and, as an EM, when a ticket is escalated to you. Never about your own action. Each person can read only their own alerts (row-level security on the user id); the count updates live; alerts are kept 30 days | ✅ |
| P6 | Reminders: **Remind me** on a ticket (staff) with In 1 hour, In 4 hours, Tomorrow 09:00 and 3h before check-in, plus an optional note. Only you see your reminders; the ticket stays in its queue and its SLA keeps running. A bell icon on your queue cards marks tickets with a pending reminder. When due, a background job (every 30s, safe on several API processes) turns it into an alert and an internal timeline entry. Cancel any time before it fires | ✅ |
| P6 | @mentions in internal notes: typing `@` opens a staff picker (arrows, Enter or Tab to pick, Esc to close); the person is written into the note as `@Name` and gets a "mention" alert. The server accepts mentions only on internal notes, only of real staff, and only when each one is still named in the text; agency replies never carry them. Mentions are highlighted in the note | ✅ |
| P6 | Idempotent writes: `Idempotency-Key` on ticket create, replies and side-conversation messages; retries and double-clicks act once | ✅ |
| Pilot | Pilot gate page: repeat contacts linked into one case, median time to owner, SLA breach rate vs baseline, each with an 8-period trend and a go/hold verdict; targets and baseline editable by the lead | ✅ |
| Pilot | Cost meter vs Zendesk on the Pilot page: this month's real AI token spend (from the LLM call log, projected to a full month) plus a hosting estimate, against Zendesk's list price for the same staff seats ($215, about ₹18,920: Suite Professional + Copilot + Workforce Engagement), all shown in rupees; saving, cost per seat and per ticket. Both prices are settings (`OPSDESK_COST_*`) | ✅ |
| Ticket page | Header with the TBOH, agency, hotel and check-in, chips for intent (with **Change**), priority and travel clock, **Transfer** and **Escalate to EM** buttons, and a status row (New, Open, Pending, Resolved, Closed; only moves the API allows are clickable; **Pending** asks who we are waiting on: the agency, a supplier or another TBO team). Below: the request, then **Agency**, **Supplier and hotel** (side conversations) and **Internal** tabs; on the right, the travel clock with a bar of time used (due time, check-in and LCD in the hotel's time zone, with yours beside it), the owner and why, and the linked case | ✅ |
| Queues | Split view: the ticket list on the left, the selected case on the right (kept in the URL as `?t=<id>`, with a **Full page** link). Quick filters **All**, **P1** and **At risk**, more under **Filters**; the top-bar search fills `?q=`. One card per booking: active tickets from one agency on the same TBOH collapse under the most urgent one, with a "+N on this booking" toggle to show the rest. Below 900px wide the list and the case take turns | ✅ |
| Queues | Urgency board (`/board`, staff): open tickets in columns by SLA time left (breached, under 1 hour, today, later), the team's load against capacity above them, and drag a ticket onto a person (or use the side panel) to assign it, with Undo. Over-capacity and off-shift assignments are allowed with a warning; escalated tickets stay with the EM | ✅ |
| Queues | Focus mode (`/focus`, agents): your open tickets one at a time, most urgent first, with the thread, booking facts, similar tickets, suggested template and Draft reply. Send and go to next, escalate, snooze 30 minutes (a reminder; the SLA keeps running) or skip | ✅ |
| Queues | Morning briefing (`/briefing`, leads and EMs): the last 24 hours in numbers (resolved, met SLA, median first reply, past SLA now) and decision cards built from real data: tickets past SLA, a hotel with repeat tickets, an overloaded agent with a one-click move of their least urgent tickets to someone with room, and refunds open over 7 days. Agencies to watch. Shift cover is left for a future scheduling feature | ✅ |
| Screens | Light sidebar with **Queues**, **Workspace** and **Admin** sections, a **Jump to case** box (Cmd+K or Ctrl+K) and a top bar with the page title, live status, search, the alerts bell (staff) and **New ticket**. Agents get My queue, Triage and SLA at risk (Inbox only while emails wait); leads and EMs keep their queues up top, Insights and Pilot gate under Workspace, and fold Export, Routing, Automations and Team under **Admin**. Queues and an agency's ticket list hide resolved and closed tickets unless **Include resolved and closed** is ticked (`active_only` on `GET /api/tickets`) | ✅ |
| Keyboard | `?` lists the shortcuts for the page you are on. Anywhere: Cmd+K (Ctrl+K) jump to a case, `/` search. Queue: `j`/`k` next and previous ticket, `o` or Enter open it on its own page. Ticket (staff): `r` reply to the agency, `n` internal note, `s` supplier threads, `e` open the escalate form (a reason and a click are still needed). Cmd+Enter (Ctrl+Enter) sends from a reply or note box and Esc leaves it. Letter keys never fire while typing in a field | ✅ |
| Intake | Email intake: emails to the support mailbox become tickets (TBOH pulled from the text, quotes and signatures stripped, an urgent situation raises priority, judged by the AI or, when it is off, by urgent wording) or replies on the right ticket (`[OpsDesk #id]` or In-Reply-To); a fresh email on the same booking and issue as an open ticket joins that ticket instead of opening a duplicate | ✅ |
| Intake | Same email delivered twice is recorded once (unique Message-ID); unknown senders wait in the Inbox for an agent to place; replies never cross agencies | ✅ |
| Intake | Provider webhook `POST /api/inbound/email` (shared secret) plus an Inbox page; its test email sender shows only in demo mode (`OPSDESK_DEMO_MODE`), and its endpoint is switched off outside it | ✅ |
| Intake | IMAP poller reads a real support mailbox (Gmail, Outlook, any IMAP) every 30s: MIME parsing (encoded headers, HTML-only mail, attachments listed), out-of-office/bounce/bulk mail skipped, marked read only after intake commits, failing messages flagged after 3 tries | ✅ (set `OPSDESK_IMAP_*` in `.env`) |
| Intake | LLM reads each fresh email (intent, booking numbers, urgency, summary) outside any transaction, and each portal ticket in the background after it is routed (attaching a booking named in the text when the agency gave none, and noting any further bookings), with the classifier as fallback; each call logged with cost, daily budget, kill switch; contact details masked first; the Inbox shows each email's handling as a step-by-step path and the ticket page a "What the agency needs" card for staff | ✅ (set `OPSDESK_LLM_*` in `.env`; without it the classifier is used) |
| Email | Inbox in two panes (email list, and the selected email with its corrections). Inbox corrections (staff): each email shows what OpsDesk read (issue, confidence, matched booking, urgency). Intake still acts without waiting; afterwards an email merged into the wrong ticket can be split into its own, and an email's new ticket can be joined to another as one case | ✅ |
| Replies | Staff replies on a ticket the agency emailed about are emailed back over SMTP from an outbox (queued with the reply, sent by a background job, retried 5 times), threaded with `[OpsDesk #id]` and In-Reply-To so the answer lands on the same ticket; staff see each reply's delivery status. Modes: off (default), redirect (all mail to one test address), live | ✅ (set `OPSDESK_SMTP_*` and `OPSDESK_MAIL_SEND_MODE` in `.env`) |
| Replies | AI reply drafts (staff): "Draft reply" writes a first draft into the agency reply box from the ticket's facts, the thread, the top template and the closest similar resolved ticket, with personal details masked. Missing facts appear as `[field]`, and long numbers not on the ticket become `[check]`. Never sent automatically; falls back to the top template when the AI is off or fails | ✅ |
| Replies | Similar resolved tickets on the ticket page (staff): up to five resolved tickets that read like this one, matched by meaning (pgvector embeddings of the masked title, summary and description, made by a background job for new tickets) or, without an embedding, by the same issue at the same hotel or supplier; each shows the last reply staff sent. Older tickets: `python -m app.ai.similar backfill` | ✅ |
| Replies | Reply templates: agents insert a saved reply into the agency or supplier reply box with the ticket's details filled in (`{agency}`, `{ticket}`, `{tboh}`, `{hotel}`, `{supplier}`, `{check_in}`, `{lcd}`, `{agent}`, `{requester}`; dates in hotel time), then edit before sending. A field the ticket has no value for shows as `[field]` with a "fill in before sending" hint. Templates for the ticket's issue are listed first, ranked by how often staff picked them for that issue in the last 90 days, and the top one is offered above the empty reply box. Ops leads and EMs manage them on the Templates page; six starters are added to an empty table | ✅ |
| Safety | Kill switch for each of 14 automations (routing, linking, SLA escalation, classification, email intake, proactive cases, instant answers, the AI features and more): lead pauses with a reason, work waits for a person, each skipped step is noted on the ticket, every change is logged | ✅ |
| **MVP-7** | Roles: requester, agent, Escalation Manager, lead | ✅ |
| MVP-7 | Strict agency isolation in Postgres row-level security (FORCE RLS), not just app code | ✅ |

## Architecture

![OpsDesk system sketch: users, the React app, the FastAPI container, Postgres and OpenRouter](docs/system-sketch.svg)

Colours in the sketch: blue runs in the browser, green is the API container (Python), yellow is the AI reading path, grey is data and outside services. Everything in the green box is one FastAPI process; the background jobs (SLA monitor, ticket setup and reading monitors, IMAP poller, email outbox) run inside it. Only masked complaint text goes to OpenRouter, with `data_collection: deny`.

- **Least privilege.** The API connects as `opsdesk_app` (no superuser, no BYPASSRLS). At the start of every transaction it sets `app.role` and `app.agency_id`; policies on the 42 tables that hold agency or desk data read them (public holidays and the mock hotel inventory are shared reference data and have none). With no context, the role sees no agency's data. The owner account is only used for schema setup and seeding.
- **Agency-visible vs internal.** Agencies see only public timeline events and external replies, enforced by the same policies. Routing reasons are internal.
- **The pipeline runs in a system context** after the agency's insert commits, because it writes internal records (routing reasons, link suggestions). Every pipeline query filters on the ticket's own agency, and links refuse to cross agencies.
- **Routing is a transparent weighted score, not a model:** `0.35·region + 0.25·priority skill + 0.25·(1 − load/cap) + 0.15·owns linked case` by default, over agents who are available, inside their shift window and under capacity. One rule sits above the score: an eligible agent who owns an active ticket on the same booking gets the new one, so a guest's problem stays with one person. An ops lead can retune the weights on the Routing page (stored in `routing_config`, normalised to sum to 1).
- **Live updates are transactional.** After every database flush the API queues a `NOTIFY` on the same connection, so Postgres delivers it only if the transaction commits. A listener thread fans events out to WebSocket clients. Events carry ids only (`{"type":"ticket","ticket_id":…,"agency_id":…}`); the browser refetches over REST, so row-level security still decides what it sees, and the hub sends agencies only their own tickets' events. The session token is sent as the first socket message, never in the URL.
- **Alerts are rows, written in the same transaction as their cause** (`platform/alerts.py`), so a rolled-back change never alerts. Each one also queues a `{"type":"alerts","user_id":…}` event that the hub sends only to that user's sockets. The SLA monitor adds the time-based "at risk" alerts, deduplicated by ticket and deadline.
- **Presence uses the same socket.** Staff browsers send `viewing` (every 20s), `typing` (at most every 3s) and `left` for one ticket at a time. The server adds the user from the session, fans the message out on a second channel (`opsdesk_presence`) so every API process hears it, and keeps a short-lived list per ticket in memory (viewing expires after 45s, typing after 6s, a closed socket is dropped at once). Only staff on that ticket get the list, and only when it changes. Agency sockets can't send or receive presence.
- **No half-done tickets.** A portal ticket is saved first, marked as not set up yet, then linked, given its deadline and routed in a second transaction that clears the mark. If that fails, the agency still gets its ticket and a monitor finishes it within about two minutes, keeping anything staff did meanwhile. One that keeps failing shows on the System status card.
- **Kill switch.** Each automation reads its switch (`automations` table) right before it acts. Paused auto-routing leaves new tickets in Triage and disables the Auto-route button; paused auto-linking turns same-booking matches into suggestions; paused SLA escalation stops the monitor (breaches stay flagged); paused classification leaves the intent for an agent; paused AI reading sends every email to the classifier instead; paused email intake holds emails and processes them on resume. Changes need a reason and land in `automation_changes`.
- **Email intake** finds the agency from the sender (an exact agency contact, else the agency's domain) and never guesses: unknown senders are held for an agent. A TBOH is only used if it belongs to that agency, and a reply only threads onto a ticket of the same agency. A fresh email about the same booking and the same intent as an active ticket is added to that ticket (and an urgent email raises its priority) rather than creating another one; this stops while auto-linking or classification is paused.
- **Idempotency** keys are claimed with `INSERT … ON CONFLICT DO NOTHING` in the same transaction as the write. A concurrent duplicate waits on the unique index, then replays the first result (`200` + `Idempotent-Replayed: true`). Reusing a key for a different request is refused. Keys expire after 24 hours.
- **Intent model** trains in under a second at startup on synthetic labelled examples (`backend/app/ai/intent_data.py`). It is applied automatically at confidence ≥ 0.45; below that the ticket is flagged "needs review".

### Design choices (on purpose, for the 48-hour build)

What was considered, or would come at scale, against what runs today. Slide 4 of the deck shows the same split.

| Considered | Now | Why |
|---|---|---|
| Valkey for cache / queues | Postgres only | One less moving part; Postgres handles the load at demo scale |
| pgvector semantic link suggestions | Embeddings find similar resolved tickets; link suggestions use agency + intent | Rules are explainable and enough for Journey A |
| Kafka outbox at scale | Postgres NOTIFY | Same event contract; swap the transport when one Postgres is no longer enough |
| Themes as weekly clusters | Themes come from the intent taxonomy, each with its top phrases mined from ticket text (class-based TF-IDF). New themes are found separately: **Emerging themes** on Insights groups the tickets the classifier could not place by recurring phrases the taxonomy does not use | Fixed themes stay comparable week to week and explain themselves; emerging themes surface what the taxonomy misses without reshuffling it. Adding one as a theme still needs labelled examples and a retrain |
| Agent corrections retrain intent and themes, only if an evaluation beats the current model | Each correction is logged as `intent_corrected`, with the old intent, the new intent and the model's confidence. The model trains at startup on synthetic examples | A retrain needs real labelled tickets and a held-out test set to show it beats the current model. The correction log is that training data |

## Assumptions

- Demo login with signed JWTs; production would use TBO's identity provider.
- Single TBO organisation; agencies isolated from each other by RLS.
- Agent availability and shift windows (UTC) are simulated; availability is editable on the Team page. The seed sets Wei Lim's APAC shift to start 3 hours after seeding, so he is off shift during a demo.
- Agent "ranking" in the brief is modelled as priority skill (which agents are cleared for P1, P2, …).
- Intent model is lightweight ML on synthetic data; corrections are captured for retraining.
- TBO Booking API is mocked by the `bookings` table.
- Email: the sender address is trusted as given. Production would verify the provider's signature and DKIM/SPF before matching a sender to an agency.
- Pilot baseline: the Zendesk breach rate (21%) is illustrative until it is measured in pilot week 1; the lead can edit it. Repeat-contact linking is 100% by design for tickets that carry a TBOH; the page reports tickets without one separately.
- The SLA clock pauses fully while a ticket is Pending on the agency. Pending on a supplier or another TBO team pauses it for at most 1h (P2), 4h (P3) or 8h (P4) per wait, and never for P1; past that it runs again while still pending. Check-in and the LCD never pause.
- Regional calendars are simulated: each region starts with its main public holidays (for example Republic Day in India, UAE National Day in the Middle East, Christmas in Europe), and the lead edits them on the SLA calendar page. A region is one time zone (Middle East = Dubai, Asia Pacific = Singapore, …). Production would load holidays per country from a calendar feed.
- Side conversations use a mock outbox: messages are recorded with their recipients but no email leaves the system (replies to agencies do go out by email; see Replies above). Suppliers and hotels answer through the no-login supplier portal (a signed link per recipient), or an agent logs a reply they received another way. Production would also read replies from the reply-to mailbox. Side conversations are internal to TBO; agencies don't see them in the portal.
- Retention: Postgres is the system of record; closed cases stay hot for 12 months, then the archiving job moves them to object storage (here a Docker volume) and they stay downloadable from the Export page.
- Export links carry a signed token in the URL (valid 2 minutes, export-only, refused as a session). Production would also make them single-use.

## Security basics

- No secrets in code: all come from `.env` (git-ignored). `.env.example` has placeholders only.
- Input validated by Pydantic (lengths, TBOH format, known intents, enum values).
- Passwords hashed with PBKDF2-SHA256 (210k iterations); constant-time comparison; same work for unknown emails.
- Password guessing is slowed: 10 wrong passwords for one email from one address, or 50 from one address across emails, within 15 minutes give a 429 with `Retry-After`. Only failures count, so normal sign-ins are never limited and a stranger's guesses don't lock the real user out.
- Role checks on every write endpoint, plus database-level isolation.
- API container runs as a non-root user. Postgres and the API's own port listen on this machine only (`127.0.0.1`); everyone else reaches the app through nginx on 8080.
- nginx sends a strict Content-Security-Policy (this origin only, no framing), `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer`, so the public link tokens (tracker, survey, supplier reply, hotel reconfirmation) never leak in a Referer header.
- Every public link is HMAC-signed with an expiry and checked in constant time. Webhook addresses must be public https, checked when registered and again before each send (a name re-pointed at an internal address is refused).
- Demo helpers are off unless switched on: the demo-account list on the login page and the Inbox test-email sender need `OPSDESK_DEMO_MODE=true`. `.env.example` turns it on for a local demo; leave it unset or `false` on anything other people can reach.
- CSV exports neutralise spreadsheet formulas: a cell starting with `=`, `+`, `-`, `@`, a tab or a carriage return gets a leading apostrophe, so a ticket titled `=HYPERLINK(…)` can't run as a formula on the lead's computer. NDJSON exports keep values exactly as stored.
- Still open (see `docs/SYSTEM_GUIDE.md`, section 18): the API container also holds the database owner password, used for schema setup and seeding.

## Tests

```powershell
cd backend; .venv\Scripts\python -m pytest -q tests
```

Unit tests cover the travel clock, routing score, intent classifier, recipient validation, phrase mining, export-token scoping, the LLM client and triage (with a fake LLM, no network). Tests that need Postgres use their own database, `opsdesk_test` on the compose server, created and seeded on first run (`tests/conftest.py`), so running them never adds tickets to the data you use. `tests/test_intake_llm.py` checks there that the LLM is never called inside a transaction and that two workers never decide one email twice. `tests/test_templates.py` checks how template fields are filled, who can see and change templates, and that picked templates rank first without passing an intent match. `tests/test_briefing.py` checks which tickets the load card moves (least urgent, never P1 or escalated, limited by room), that only leads and EMs get the briefing, card order, and the repeat-hotel card. `tests/test_inbox_fixes.py` checks splitting an email off a merged ticket (once only, same-issue merges only), joining its ticket to another (not itself, not another agency's), that agencies cannot correct, and the reading shown per email. `tests/test_merge.py` checks merging (messages copied, duplicate closed, link confirmed), what the agency sees, refusals (twice, itself, another agency, a missing ticket, an open side conversation, agencies) and the priority warning. `tests/test_drafts.py` checks the number guard, that a draft uses the ticket and thread with no transaction open while the model runs, the template fallback when the AI fails or is off, and that agencies cannot draft. `tests/test_similar.py` checks matching by meaning with its floor, the rules fallback, that only staff replies are quoted, that agencies cannot ask, and that the embedding job stores vectors, backs off after a failure and does nothing without an LLM. `tests/test_alerts.py` checks who is alerted and when (assignment, agency reply, escalation, breach, at risk once), that a rolled-back change leaves no alert, that each person reads and marks only their own alerts, the bell API, and that the live event reaches only its owner. `tests/test_reminders.py` checks setting, limits and validation, that nobody else can read, cancel or set your reminders, that a due reminder fires once as an alert and an internal timeline entry, that a cancelled one never fires, and that a reminder locked by another worker is skipped. `tests/test_mentions.py` checks that mentioned staff are alerted once per note and never for themselves, and that mentions on agency replies, of non-staff, or not named in the text are refused with nothing saved. `tests/test_presence.py` checks who-is-here: message checks, expiry, that only staff on the ticket get the list, the WebSocket route with two users, and the NOTIFY fan-out. `tests/test_outbox.py` checks outbound email with a fake SMTP server: threading headers, redirect mode, retries, and that two workers never send one email twice. `tests/test_journeys.py` drives Journeys A, C, D and E, agency isolation (including exports), and hiding internal notes and side conversations from agencies, over HTTP. Set `OPSDESK_TEST_API` to a freshly seeded API, for example `http://localhost:8080`; these go through that API, so they write to whatever database it uses.

### CI

`.github/workflows/ci.yml` runs on every pull request and every push to `master`: ruff and mypy plus the backend suite against a Postgres service, oxlint plus the frontend type-check and build, and then, against the real Docker Compose stack, the demo journeys end to end (`tests/test_journeys.py` through nginx) and the 5-minute demo run in a real browser (`frontend/e2e`, Playwright). Each run uses throwaway secrets it generates itself, so the repository needs no secrets.

## Local development (without the API container)

```powershell
docker compose up -d db
```

```powershell
cd backend; uv venv .venv; $env:UV_LINK_MODE="copy"; uv pip install --python .venv -r requirements-dev.txt; .venv\Scripts\python -m uvicorn app.main:app --reload --port 8000
```

```powershell
cd frontend; npm install; npm run dev
```

Then open http://localhost:5173. (`UV_LINK_MODE=copy` is needed when the repo is inside OneDrive.) The dev server sends `/api` to `http://localhost:8000`; set `OPSDESK_API_PROXY` to point it at another API, for example a second one on a test database.

## Project layout

```
backend/app/
  main.py            FastAPI app and startup (database setup, seed, background workers)
  workers.py         background jobs: SLA monitor, ticket setup and reading monitors, outbox, reminders,
                     proactive watch, arrival radar, supplier ladder, webhooks, archive and more
  demo.py            demo reset and checks (scripts/demo-reset)
  config.py          settings from OPSDESK_* environment variables
  auth.py            demo login, JWT, role guards, RLS-scoped DB session
  api/               HTTP layer: routes/ (one file per area), request and response schemas, serializers
  db/                session, ORM models, setup (tables, app role, grants, RLS, migrations), seed
  tickets/           ticket lifecycle: factory, pipeline, bookings, priority rules, linkage, routing, travel clock (sla),
                     escalation, timeline, side threads, reply templates, idempotency; and the features built on
                     them: proactive cases, arrival radar, incidents, Plan B, promises, playbooks, surveys, tracker
  mail/              email intake, IMAP poller, MIME parsing, outbox (replies emailed to agencies)
  ai/                LLM client, triage (reading a complaint), background ticket reading, PII masking,
                     intent classifier and its training data, translation, drafts, case history, shift handover
  reports/           insights, pilot gates and costs, agency health, suppliers, satisfaction, staffing, briefing
  platform/          kill switches (automations), live updates (LISTEN/NOTIFY), alerts, reminders, partner API
                     keys and webhooks, archive, login limits
frontend/src/
  main.tsx, App.tsx  entry point and routes
  api/               client.ts (fetch helper, useApi hook, auth token) and types.ts (API shapes)
  app/               auth (signed-in user) and live (WebSocket updates)
  pages/             one file per page; ticket/ holds the ticket page split by section (header, travel
                     clock, owner, linked case, conversation tabs, side threads, timeline)
  components/        shared pieces: Layout, RoutingBreakdown, charts (stat tile, sparkline), icons, UI
frontend/e2e/        the 5-minute demo run in a real browser (Playwright)
```

## Licences

All dependencies allow commercial use: React, React Router, Vite (MIT); TypeScript (Apache-2.0); FastAPI, Pydantic, SQLAlchemy, PyJWT, Uvicorn (MIT / BSD); psycopg (LGPL-3.0); scikit-learn (BSD-3); PostgreSQL (PostgreSQL licence); pgvector (PostgreSQL licence); nginx (BSD-2). The app bundles Source Sans 3 and Source Serif 4, and the architecture sketch embeds the Kalam font (all SIL Open Font License 1.1).
