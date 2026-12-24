# OpsDesk system guide

This guide explains how OpsDesk works inside, one part at a time, so the team can
understand it, judge it and improve it. Each part has the same four headings:

- **What it does**: the job, in one or two sentences.
- **How it works**: a short piece of the real code, then plain words.
- **Weak spots**: what is wrong, missing or risky. Each one says whether it was
  checked by running something or found by reading the code.
- **How to improve it**: concrete next steps.

At the end there is a ranked list of improvements and a list of what the
pitch deck shows that the code does not do yet.

First written on 6 Dec 2026; checked against the code and corrected on 23 Dec 2026.

---

## 1. The big picture

OpsDesk has three running pieces, all started by `docker compose up`:

| Piece | Technology | Port | Job |
|---|---|---|---|
| `web` | React app served by nginx | 8080 | The screens. nginx also forwards `/api/...` to the API |
| `api` | Python, FastAPI | 8000 | All the rules: tickets, routing, deadlines, exports |
| `db` | PostgreSQL 16 with pgvector | 55432 | Stores everything; also enforces which agency sees what |

There is no separate worker, cache or queue. The live-update listener and all
background jobs (`backend/app/workers.py`: the SLA monitor, ticket setup and
reading monitors, outbox, reminders, webhooks, archive and more) run inside the
API process. The System status card on the Automations page shows when each last ran.

### What happens when an agency raises a ticket

Following one ticket from start to finish is the fastest way to understand the
system. Say Skyline Travels writes about a refund on booking 4471882.

1. **The form.** The agency types the booking reference (TBOH). The page calls
   `GET /api/bookings/4471882` and shows the hotel, check-in and last
   cancellation date (LCD). While they type the description, the page asks
   `POST /api/intents/suggest` what kind of problem this is.
2. **Saving.** `POST /api/tickets` (`backend/app/api/routes/tickets.py`). The API
   checks the input, loads the booking, and saves the ticket with status `new`.
   This happens inside the agency's own database session, so the database
   itself makes sure it is saved under Skyline and nobody else.
3. **The pipeline.** After that save is committed, a second step runs in a
   "system" session (`backend/app/tickets/pipeline.py`):
   1. **Link**: earlier tickets on the same booking are linked to this one.
   2. **Deadline**: the travel clock sets when this ticket must be answered.
   3. **Route**: every agent is scored and the best one becomes the owner.
   4. **Read**, after the agency already has its answer: the LLM (or the
      classifier as fallback) reads the complaint and picks one of 8 intents,
      such as "Refund delay", with a one-line summary for agents. Tickets with
      the same intent are then suggested as links.

   Each step writes a line on the ticket's timeline, saying what it did and why.
4. **Live update.** The database announces "ticket 51321 changed". Every open
   browser that is allowed to see it reloads the ticket.
5. **Working the ticket.** The agent replies, writes internal notes, opens side
   conversations with the hotel, transfers or escalates it.
6. **Monitoring.** Every 30 seconds the SLA monitor looks for tickets past their
   deadline and escalates them to an Escalation Manager.
7. **Afterwards.** The ticket feeds the Insights page (weekly themes), the
   export, and the pilot go/hold page.

The rest of this guide goes through these parts one by one.

### Features without their own section

[FEATURES.md](FEATURES.md) says what each of these does. This is where the code is;
each file starts with a comment explaining its rules.

| Feature | Code (under `backend/app/`) |
|---|---|
| Proactive cases | `tickets/proactive.py` |
| Arrival radar and hotel reconfirmation | `tickets/arrivals.py` |
| Disruption mode (incidents) | `tickets/incidents.py` |
| Plan B rebooking | `tickets/planb.py` |
| Money at stake | `tickets/money.py` |
| Self-service tracker | `tickets/tracker.py` |
| Agency tiers | `tickets/tiers.py`, `reports/accounts.py` |
| Holiday calendars | `tickets/calendar.py` |
| Promise ledger | `tickets/promises.py` |
| Resolution playbooks | `tickets/playbooks.py` |
| Shift handover | `ai/handover.py` |
| Languages and translation | `ai/language.py`, `ai/translate.py` |
| Supplier portal | `tickets/supplier_portal.py` |
| Supplier and hotel scorecard | `reports/suppliers.py` |
| Satisfaction and effort | `tickets/surveys.py`, `reports/satisfaction.py` |
| Partner API and webhooks | `platform/partner.py`, `platform/webhooks.py` |
| Pilot gate and cost meter | `reports/pilot.py`, `reports/cost.py` |

---

## 2. The data model

**What it does.** Defines the 44 tables. All of them are in `backend/app/db/models.py`.

**How it works.** The central table is `tickets`. Most other tables hang off a
ticket and copy its `agency_id`:

```python
class Ticket(Base):
    agency_id: Mapped[int]          # which agency owns it
    tboh: Mapped[str | None]        # booking reference
    check_in / lcd                  # travel dates, copied from the booking
    priority, intent, status
    assignee_id                     # the owner (an agent)
    sla_due_at, sla_basis           # the travel-clock deadline and why
```

| Table | Holds |
|---|---|
| `agencies`, `users` | Agencies, and every person (agency contacts and TBO staff, one table, a `role` column) |
| `bookings` | A stand-in for the TBO Booking API |
| `ticket_links` | Pairs of related tickets (the "case graph") |
| `timeline_events` | Every event on a ticket, with a `public` flag for what the agency may see |
| `comments` | Replies (`external`) and internal notes (`internal`) |
| `side_threads`, `..._participants`, `..._messages` | Conversations with hotels and suppliers |
| `contacts` | Suppliers', hotels' and TBO desks' addresses, with their escalation level |
| `inbound_emails`, `outbound_emails` | Every email received and what intake did with it; replies waiting to be sent or sent |
| `notifications`, `reminders` | Alerts and reminders, each belonging to one person |
| `promises`, `surveys`, `handovers`, `playbooks` (with steps) | What we promised, how agencies rated us, shift handovers, checklists |
| `proactive_signals`, `reconfirmations`, `rebookings`, `incidents` (with updates) | Proactive cases, arrival radar, Plan B and disruptions |
| `api_keys`, `webhook_...` | The partner API: keys, subscriptions, deliveries, test receipts |
| `reply_templates`, `template_uses`, `learned_reply_dismissals` | Saved replies and how they are used |
| `archived_tickets` | Index of cases moved to the archive |
| `holidays`, `inventory_hotels` | Shared reference data: public holidays, and a stand-in for TBO's room availability |
| `idempotency_keys`, `automations`, `automation_changes`, `routing_config`, `pilot_settings`, `backlog_items`, `llm_calls`, `tracker_lookups` | Supporting tables |

Why `agency_id` is copied onto every row: the isolation rules in section 4 read
it directly, which keeps them simple and fast.

**Weak spots.**

- **There is no "case" table** (read). A "case" is only a set of ticket pairs.
  The deck's main promise is "three contacts should be one case", but each
  ticket still has its own owner, deadline and status. Section 6 goes deeper.
- **The copied `agency_id` is not checked by the database** (read). Nothing
  stops a `ticket_links` row having an `agency_id` that differs from its
  tickets'. The app code checks it today, but a future bug would slip through.
- **Schema changes are a hand-written list** (read). `db/setup.py` keeps a list of
  `ALTER TABLE ... IF NOT EXISTS` lines that run at every start. This works for
  adding columns, but it cannot rename, drop or move data, and there is no
  record of which change ran when.
- **`themes` is a list but always holds exactly one item** (read), copied from
  the intent. See section 11.

**How to improve it.**

- Add a `cases` table (section 6).
- Use composite foreign keys, for example `(ticket_id, agency_id)` referencing
  `tickets (id, agency_id)`, so the database rejects mismatched agencies.
- Move to Alembic migrations, run as a separate step before the API starts.

---

## 3. Login and roles

**What it does.** Lets people sign in and decides what each role may do.

**How it works.** There are four roles: `requester` (an agency contact),
`agent`, `em` (Escalation Manager) and `lead`. Login checks the password and
returns a signed token (JWT) that lasts 12 hours (`backend/app/auth.py`):

```python
payload = {"sub": str(user.id), "role": user.role, "agency_id": user.agency_id, ...,
           "exp": now + timedelta(minutes=s.jwt_ttl_minutes)}
```

Every later request sends this token. The API trusts the role and agency
written inside it, without looking the user up again. Endpoints protect
themselves with a guard, for example `Depends(require_staff)`.

Passwords are hashed with PBKDF2 (210,000 rounds). Unknown emails take the
same time as wrong passwords, so an attacker cannot tell which emails exist.

**Weak spots.**

- **A token cannot be cancelled** (read). If someone leaves or their role
  changes, their old token keeps working for up to 12 hours.
- **The login limit is per process** (read, `platform/login_guard.py`). Ten wrong
  passwords for one email from one address, or 50 from one address, within 15
  minutes mean a wait. The counts are in memory, so a restart clears them and a
  second API process would count separately.
- **The token is kept in `sessionStorage`** (read, `frontend/src/api/client.ts`). Each
  tab signs in on its own, so two tabs can be two different people and signing out in
  one tab does not affect the others. A new tab needs a fresh sign-in (a duplicated tab
  keeps its copy). Any script that manages to run on the page can still read it.
- **Demo mode lists every account** (read). `demo_mode` is off by default, but
  `.env.example` turns it on for a local demo, and then
  `GET /api/auth/demo-accounts` answers anyone. A deployment that copies that file
  unchanged publishes the staff list.
- **Any agent can change any ticket's status** (read). `PATCH /api/tickets/{id}`
  only checks "is staff", not "is the owner".

**How to improve it.**

- Production: sign in through TBO's identity provider (SSO), as the deck says.
- Until then: short-lived tokens with a refresh step, a `token_version` on the
  user to revoke old tokens, and an HttpOnly cookie instead of `sessionStorage`.
- Keep the login counts in the database once there is more than one API process.
- Decide the ownership rule (for example: owner, EM or lead may close a ticket)
  and enforce it.

---

## 4. Keeping agencies apart (row-level security)

**What it does.** Makes sure an agency only ever sees its own tickets, even if
the API code has a bug.

**How it works.** This is the strongest part of the design. The API connects to
Postgres as a limited user, `opsdesk_app`, which cannot bypass the rules. At the
start of every database transaction, the API tells Postgres who is asking
(`backend/app/db/session.py`):

```python
connection.execute(
    text(
        "SELECT set_config('app.role', :r, true), set_config('app.agency_id', :a, true), "
        "set_config('app.user_id', :u, true)"
    ),
    {"r": role, "a": agency, "u": user},
)
```

Each of the 42 tables that hold agency or desk data has a policy that reads the role and
agency (`backend/app/db/setup.py`). Only `holidays` and `inventory_hotels`, which are
shared reference data, have none:

```python
"tickets":         "app_is_staff() OR agency_id = app_agency()",
"comments":        "app_is_staff() OR (agency_id = app_agency() AND visibility = 'external')",
"timeline_events": "app_is_staff() OR (agency_id = app_agency() AND public)",
"side_threads":    "app_is_staff()",
```

In plain words: staff see everything; an agency sees only rows with its own
`agency_id`, and only the public ones.

Alerts (`notifications`) and reminders are the tables where rows belong to a
person, so they use `app.user_id` and two policies instead of one (reminders:
only you can insert your own). For alerts:

```python
"notifications": ("user_id = app_user() OR app_is_system()",          # read, change, delete
                  "app_is_staff() OR agency_id = app_agency()"),       # insert
```

You read and mark only your own alerts, even as a lead. Anyone allowed to act on
the ticket may insert one, because an alert is usually caused by someone else
(a lead assigning you a ticket, an agency replying). For the same reason the
insert never reads the row back: the model sets `implicit_returning=False`, since
Postgres checks `RETURNING` against the read policy. The same rule applies to writing. This
fired during this review: an agency session tried to write an internal note,
and Postgres refused it (see the change log at the end).

**Weak spots.**

- **The app can claim to be anyone** (read). `app.role` is just a setting that
  the app user sets on itself. The rules protect against a forgotten filter in
  app code. They do not protect against SQL injection or compromised API code,
  because that code could set `app.role = 'system'` too.
- **The API holds the database owner password while it runs** (read). It needs
  it to create the schema and seed data at startup. If the API is compromised,
  the attacker gets the owner account, which ignores all of these rules.
- **Agencies can read staff rows in `users` at database level** (read). The
  policy is `... OR agency_id IS NULL`, and staff have no agency. No endpoint
  exposes password hashes today, but the database would allow it.
- **Staff see every agency** (by design). Fine for one TBO desk, but there is no
  way to limit an agent to their region's agencies.

**How to improve it.**

- Run schema setup and seeding as a one-off job with the owner account, and
  give the API only the `opsdesk_app` password.
- Harden the "who is asking" step. One option: sign the context (an HMAC of
  role and agency) and check the signature inside `app_is_staff()`.
- Use a column-level grant or a view so `password_hash` is never readable by
  the app user outside login.

---

## 5. Creating a ticket and the pipeline

**What it does.** Saves the ticket, links it, sets the deadline and routes it,
then reads it (intent and summary) in the background.

**How it works.** `create_ticket` in `backend/app/api/routes/tickets.py` does it in
two separate transactions:

```python
t.setup_since = utcnow()
idempotency.bind(db, t.id)
db.commit()                                  # 1. the ticket is saved, marked "not set up yet"

try:
    with session_for(SYSTEM) as sysdb:
        pipeline.start_unread(sysdb, t.id)   # 2. link, deadline, route; clears the mark
        sysdb.commit()
except Exception:
    log.exception(...)                       # the setup monitor finishes it (below)
background.add_task(ticket_reading.read_in_background, t.id)  # 3. read, after the response
```

Why two steps: the pipeline writes internal records (routing reasons, link
suggestions) that an agency's session is not allowed to write (section 4). So
it has to run in a separate "system" session.

Why reading comes last: the LLM can take seconds, and routing and the travel
clock do not need the intent, so nothing waits for it. Step 2 marks the ticket
`reading_since`. Step 3 (`ai/ticket_reading.py`) reads with no transaction open,
then locks the ticket, checks it is still unread and applies the reading: the
intent (unless the requester or an agent already chose one, in which case the
reading is only recorded beside it), the themes and intent-based link
suggestions. If the agency picked no booking but the text names one of their
own bookings, it is attached now (`tickets/bookings.py`): hotel, supplier, the
booking's travel dates, the 24-hour P1 rule, a new SLA deadline and
same-booking links. The owner chosen at step 2 is kept. A number that belongs
to another agency is never attached. Its commit sends the usual live update, so an open ticket page
refreshes. If the process dies before step 3 finishes, the reading monitor
(`workers.py`, every minute) finishes any ticket unread for over two
minutes. The row lock means a ticket is never read into twice.

Email intake (section 10) reads the email before it creates the ticket, and
runs the rest in one system transaction, so it is never left half-done.

**If step 2 fails.** Step 1 saves the ticket with `setup_since` set, and step 2
clears it in the same transaction as the links, deadline and owner. If step 2
fails, the agency still gets its ticket, and the setup monitor (`workers.py`,
every minute, `pipeline.recover_unfinished`) finishes any ticket marked for over a
minute, then reads it. A person's work in between is kept: a ticket someone has
already taken, escalated or resolved is linked and given its deadline but not
routed. The row lock means a ticket is never set up twice. One that keeps failing
is retried every minute and, after three, shown on the System status card.

**Weak spots.**

- **Linking and routing still run inside the web request** (read). Reading has
  moved out, but at higher volume the rest still slows ticket creation.
- **Background reads use the API's thread pool** (read). Each read holds one
  worker thread for up to the LLM timeout (12 seconds). A burst of tickets
  with a slow LLM could take threads that requests need. A job queue with its
  own workers is the right home for it at scale.
- **For a few seconds a new ticket has no intent** (read). Agents see it
  routed but not yet read; the ticket API returns `reading: true` for that
  window.

**How to improve it.** Move step 2 out of the request as well: the setup monitor
already knows how to finish a ticket, so a worker could do it for every ticket and
the agency would get its answer immediately.

---

## 6. Linking tickets into cases

**What it does.** Joins repeat contacts about the same problem, which is gap P1
in the deck.

**How it works.** `backend/app/tickets/linkage.py` has three rules:

```python
same_booking = select(Ticket).where(
    Ticket.agency_id == ticket.agency_id,
    Ticket.tboh == ticket.tboh,
    Ticket.id != ticket.id,
)
for other in same_booking:
    add_link(db, ticket, other, "tboh", "auto", f"Same TBOH {ticket.tboh}")
```

1. **Same booking, same agency**: linked automatically.
2. **Same group booking, same agency**: linked automatically (section 9, *Group
   bookings as one case*).
3. **Same agency and same intent within 14 days, different booking**: only
   suggested. An agent clicks Link or Dismiss.

Links are stored as pairs (`a_id < b_id`). A "case" is everything you can reach
by following **same-booking** and **same-group** links and links an agent made by
hand (`case_ticket_ids`, kinds `tboh`, `group` and `manual`). A confirmed same-intent link
means "related", not "same case": the ticket page lists it under **Related**,
but it is never followed further (`related_ticket_ids`). Before this rule, one
confirmed refund link joined two bookings, and every ticket on the second
booking, including unrelated payment tickets, showed in the first one's case.

On the ticket page the case lists open tickets with the same intent first.
Open tickets on the booking with other intents, and resolved or closed ones,
are folded. Same-intent suggestions show at most three, open tickets only,
newest first: every later ticket from the agency suggests itself back to
earlier ones, so without the cap old tickets collect a long list.

**Weak spots.**

- **It links to every earlier ticket on the booking, forever** (seen in the
  browser). There is no filter on status or age. A refund question in March and
  a room-request in June on the same booking become one "case". During this
  review the demo ticket showed "Linked case: 5", including old resolved ones.
- **Every ticket links to every other, not into one case** (read). Ten contacts
  on one booking make 45 link rows.
- **Linking only partly changes how work is done** (read). Three linked tickets
  still have three deadlines. Owners are now kept together: routing gives a new
  ticket to whoever owns an active ticket on the same booking (section 8), and
  email intake adds a same-issue email to the open ticket instead of opening
  another (section 10). Tickets raised in the portal still open their own row.
- **A hand-made link still joins two cases** (read). "Link manually" is an
  explicit statement that two tickets are the same case, so it is followed,
  and it pulls in both bookings. That is intended, but there is no undo yet.
- **Same-intent suggestions are noisy** (read). "Same agency, same intent, last
  14 days" is not "same problem". A busy agency with 40 refund tickets a week
  gets 3 random refund suggestions on every new one.
- **Tickets without a booking reference never auto-link** (read). This is the
  case where linking would help most, because a human has to find the match.

**How to improve it.**

- Add a `cases` table: one owner, one deadline (the earliest of its tickets),
  one status. A new contact on an open case joins it and goes to the case owner.
- Only auto-link to open cases, or ones closed in the last N days. Anything
  older becomes a suggestion that mentions the old case.
- Use the embeddings that *Similar resolved tickets* already stores (section 9) to
  suggest the closest open tickets from the same agency.
  Show the similarity score, and only suggest above a threshold you tune on
  real data.
- Measure it: log how often agents accept or dismiss suggestions, and tune the
  rule with that.

---

### Merging a duplicate ticket

**What it does.** When an agency opens two tickets for one problem (for example two
portal requests about the same refund a few minutes apart), staff close one as a
duplicate of the other, so the agency gets one reply on one ticket.

**How it works.** `backend/app/tickets/merge.py`, `POST /api/tickets/{id}/merge`
(`{"into_id": N}`, staff only), and "Duplicate? Merge into another ticket" in the
Linked case panel (`pages/ticket/LinkedCase.tsx`). The panel offers the open
tickets on the same booking and issue first; any ticket number can be typed.

- **Rules:** same agency; both tickets open (new, open, pending or escalated); the
  duplicate has no open side conversation, which would be cut off. Both rows are
  locked in id order, so two merges at once cannot deadlock or both win.
- **The main ticket** gets one internal note with the duplicate's request and every
  message on it, with authors and times, and a timeline note. If the duplicate had a
  higher priority, a timeline note says so; the priority is not changed silently.
- **The duplicate** is closed with a public timeline note "Merged into #N", and its
  page shows a banner linking to the main ticket (`merged_into` in the ticket
  details), for staff and the agency.
- Both get a confirmed link. Nothing is deleted.

**Weak spots.**

- **No unmerge** (read). Reopen the closed ticket by hand if a merge was wrong.
- **The agency's messages are copied as an internal note** (read), so the agency
  does not see them again on the main ticket; staff reply there.
- **The portal warns but does not stop a duplicate** (read). With a TBOH typed, the New
  ticket page says when a case is already open on that booking (`tickets/tracker.py`);
  the agency can still raise another, and without a TBOH there is no warning.

## 7. The travel clock and escalation

**What it does.** Sets a deadline based on when the guest arrives, not only on
priority, which is gap P4.

**How it works.** `backend/app/tickets/sla.py`:

```python
PRIORITY_TARGET = {"P1": 4h, "P2": 8h, "P3": 24h, "P4": 72h}
due = min(created + target[priority] x tier, check_in - 2h, LCD - 2h)   # only future dates count
```

The tier factor is 1 for Silver agencies, 0.75 for Gold and 0.5 for Platinum. Two
things move the priority target but never check-in or the LCD: time spent **Pending**
is added back (in full when waiting on the agency, up to a limit when waiting on a
supplier or another team; section 9), and P3 and P4 skip the region's **public
holidays** (`tickets/calendar.py`).

There is a 15-minute floor, so a ticket that arrives an hour before check-in is
due in 15 minutes rather than already late. A ticket is **at risk** when 70% of
its time has passed or less than 2 hours are left, and **breached** once past
due.

The SLA monitor (`backend/app/workers.py`, running `sweep_breaches` from
`backend/app/tickets/escalation.py`) runs every 30 seconds.
It locks breached tickets with `FOR UPDATE SKIP LOCKED`, so a second API
process would not escalate the same ticket twice. It hands each one to an
Escalation Manager in the ticket's region with the fewest escalated tickets.
It does this once per deadline: a ticket the manager returns after the deadline
stays with the agent, still shown as breached, unless a later deadline is missed.

In `backend/app/tickets/priority.py`, the booking's dates
always win over dates the agency types in. Agencies choose P2 to P4, and a
ticket within 24 hours of check-in or LCD becomes P1 automatically.

**Hotel time on screen.** The travel clock card shows the due time, check-in
and LCD in the hotel's own time zone with yours beside it, for example
"14 Dec, 06:16 Dubai" and "07:46 yours" (`frontend/src/components/HotelTime.tsx`,
using the browser's built-in time zone data). The ticket header and the booking
preview on the New ticket page show hotel time, with yours in the tooltip. If
`hotel_tz` is missing or the browser doesn't know it, they fall back to your
local time alone, as before.

**Weak spots.**

- **No business hours** (read). Holidays are skipped for P3 and P4, but nights and
  weekends count. Shifts are UTC hours.
- **Only in-app warnings before a breach** (read). The owner gets an "at risk"
  alert in the bell (section 13), but there are no email, Slack or Teams
  warnings to staff.
- **A booking's new dates don't reach the ticket** (read). Check-in and the LCD are
  copied when the booking is attached. If they change later (for example an
  amendment), the ticket keeps the old ones. The deadline is recalculated when the
  priority, the agency's tier, the holiday calendar or the Pending state changes.
- **Escalation ignores shifts** (read). It picks the least-loaded available EM in the
  region, whether or not they are on shift.
- **A returned ticket is not chased again** (read). Once an EM returns a breached
  ticket, only the red flag shows it is late; nothing escalates it a second time for
  that deadline.

**How to improve it.**

- Optional business hours per region, beside the holidays.
- Send "at risk" further than the bell: email or chat, and to the EM if the
  owner doesn't act.
- Recalculate the deadline when booking dates change (this needs booking
  change events from the real TBO API).
- Give EMs shift windows like agents.

---

## 8. Routing (who gets the ticket)

**What it does.** Picks an owner using a visible, weighted score instead of
first-in-first-out, which is gap P2.

**How it works.** `backend/app/tickets/routing.py`. First, agents who can't
take work are removed: unavailable, off shift, or at capacity. Then each
remaining agent is scored:

```
score = 0.35 x region match + 0.25 x priority skill + 0.25 x (1 - load/capacity)
      + 0.15 x already owns a linked ticket
```

The highest score wins, with two rules above it. First, **same booking, same owner**. If
an eligible agent already owns an active ticket in the case, they get the new
ticket whatever the scores say, so one guest's problem is not split across
people. Owners of the same TBOH come before owners of other bookings joined to
the case by a confirmed link. When no such owner is on shift and under
capacity, the score decides. The owner weight still rewards owners of closed
linked tickets. The reason starts with "Keeps the booking with its owner" when
the rule applied. Second, **language**: with no such owner, a ticket that is not in
English goes to the best-scoring agent who speaks its language, if one is eligible.
The full breakdown is saved on the timeline, so anyone can
see why. A lead can change the weights on the Routing page and preview the
effect before saving.

Routing locks the agent and Escalation Manager rows before counting their load, so
two tickets routed at the same moment cannot both take an agent's last free
slot. Tests in `backend/tests/test_assignment_locks.py` prove the second
routing waits.

**Weak spots.**

- **Every routing now waits for the one before it** (read, from the fix). This
  is correct, and each routing takes milliseconds, so it's fine at TBO desk
  scale. At thousands of tickets a minute it would become a queue.
- **The owner rule ignores skill and region** (read). A P1 on a booking whose
  owner has no P1 skill still goes to that owner. This keeps the conversation
  in one place, but a lead may want the rule to respect the P1 skill.
- **Skill is yes or no** (read). An agent either has "P1" in their skills or
  not. Beyond language, there is no notion of product (hotel versus flights) or
  supplier expertise.
- **Load counts tickets, not effort** (read). A P1 escalation and a P4 question
  each count as 1.
- **Region is the agency's region** (read), not the hotel's. A Dubai agency
  booking a London hotel goes to a Middle East agent, who may not know the
  supplier.
- **Manual assignment ignores capacity** (read). This is probably right (a lead
  can override), but it is not shown as an override.
- **Shifts are whole UTC hours** (read). Overnight shifts work; half-hour
  shifts, weekends and holidays don't.

**How to improve it.**

- Weight load by priority (for example P1 = 3, P4 = 0.5).
- Add skill tags (product, supplier) and match them to the ticket.
- Score on both agency region and hotel region.
- Show "over capacity (manual)" on manual assignments.
- At larger scale, lock per region instead of all agents.

---

## 9. Side conversations with hotels and suppliers

**What it does.** Lets agents talk to hotels, suppliers or other TBO desks,
attached to the ticket, without losing recipients on transfer. This is gap P3.

**How it works.** `backend/app/tickets/side_threads.py`. Each thread owns its
own recipient list. A transfer, reroute or escalation never touches it, and the
timeline says "kept their recipients". Each sent message stores exactly who it
went to. Recipients are only changed by an explicit edit, which is logged with
who was added or removed. Agencies cannot see side threads at all, enforced in
the database.

**Weak spots.**

- **No email is actually sent** (by design for the demo). It is a mock outbox.
  Suppliers answer through the no-login supplier portal, or an agent types in a
  reply they received another way.
- **Any address can be added** (read). An agent can add any email as a
  recipient. With real sending, that is a data-leak path: booking details could
  go to any outside address.

**How to improve it.**

- Real sending with a unique reply-to address per thread (for example
  `thread-123-<random>@...`), so supplier replies come back automatically.
- Warn when a recipient's domain is not a known supplier, hotel or TBO domain,
  or require a lead's approval.

### Reply templates

**What it does.** Saved replies an agent inserts into the agency reply box or a
supplier side thread, with the ticket's details already filled in. The agent
edits and sends as usual; nothing is sent on its own.

**How it works.** `backend/app/tickets/templates.py` and
`api/routes/templates.py`:

- **Table `reply_templates`:** name, body, optional intent, channel (`agency`
  or `supplier`) and active. Staff only (row-level security). Starter
  templates are added by `seed_if_empty` whenever the table is empty, so an
  older database gets them too.
- **Filling** happens on the server (`GET /api/tickets/{id}/templates`), in one
  pass, so a value that itself contains `{agent}` is never filled again. Known
  fields: agency, ticket, tboh, hotel, supplier, check_in, lcd, agent and
  requester. Dates use the hotel's time zone when it is valid, else UTC.
  Display labels lose their trailing note ("Aisha Khan (Agent 07)" becomes
  "Aisha Khan"). A known field the ticket has no value for becomes
  `[field]`; the reply box lists those as "Fill in before sending". An unknown
  `{word}` is left as typed.
- **Order:** templates whose intent matches the ticket are marked
  "Suggested" and listed first. Within each group they are ranked by how often
  staff picked them for tickets with the same intent in the last 90 days, then
  by name. It is counting, not AI.
- **Table `template_uses`:** one row each time a staff member inserts a
  template (`POST /api/tickets/{id}/templates/{template_id}/use`), with the
  ticket's intent at that moment. Picking counts, not sending, because the
  reply may be rewritten or dropped. Staff only (row-level security).
- **Top suggestion:** the first template is flagged `top` when it matches the
  intent or has been picked for it before. The agency reply box shows it as one
  line ("Suggested template: ... Insert / Hide") while the box is empty.
- **Managing:** every staff member can list templates; only ops leads and EMs
  can create, edit, retire or restore them (`POST` and `PATCH
  /api/templates`). Retired templates are not offered.

**Weak spots.**

- **No history** (read). An edit overwrites the text; only who changed it last
  and when are kept.
- **Intent and habit only** (read). A ticket with no intent, or the wrong one,
  gets no suggestion or a poor one. The ticket's state (waiting on a supplier,
  deadline passed) is not used, because templates carry no state to match
  against. Ranking by habit can keep a mediocre template on top.
- **The `[field]` hint is advisory** (read). An agent can still send a reply
  with `[hotel]` left in it.

### Similar resolved tickets

**What it does.** A "Similar resolved tickets" panel on the ticket page (staff
only) lists up to five resolved or closed tickets that read like this one, with
the issue, hotel or supplier, agency, when it was resolved, and the last reply
staff sent the agency on it.

**How it works.** `backend/app/ai/similar.py` and `api/routes/similar.py`
(`GET /api/tickets/{id}/similar`):

- **Columns `tickets.embedding` (pgvector, 1536 numbers) and
  `tickets.embed_tried_at`,** with an HNSW cosine index. They are added by the
  startup migration and read and written with plain SQL, not the ORM.
- **What is embedded:** the title, the triage summary and the first 2,000
  characters of the description, with emails, phones and passports masked by
  `redact.mask_pii`.
- **Embedding job** (`workers.py`, every 60 seconds, only when the LLM is
  configured): a short transaction claims up to 16 tickets with no embedding
  that are not being read and were created in the last two days (`FOR UPDATE
  SKIP LOCKED`), stamps `embed_tried_at` and commits. The provider is then
  called with no transaction open, and the vectors are written in a second
  short transaction. A failed call is retried after six hours, not every tick.
  Calls go through `llm.embed`, so they count against the daily budget and
  appear in `llm_calls` as purpose `embed`.
- **Older tickets** are embedded only by hand:
  `python -m app.ai.similar backfill` (inside the api container). It stops at
  the first failed batch.
- **Matching by meaning:** when this ticket has an embedding, the closest
  resolved tickets by cosine distance, kept only if the similarity is at least
  0.40 (`MIN_SCORE`). The panel shows the similarity as 0 to 100.
- **Matching by rules:** when this ticket has no embedding, resolved tickets with
  the same intent and the same hotel or supplier, most recent first.
- **Last reply:** the newest agency-visible comment written by a staff member,
  cut to 600 characters. Agency messages are never used.

**Weak spots.**

- **The 0.40 floor is a guess** (read). It has not been tuned on real tickets;
  too low shows loose matches, too high shows none.
- **Results span agencies** (read). Fine for TBO staff, and the panel is never
  shown to agencies, but a reply quoted from another agency's ticket may carry
  that agency's details.
- **Embeddings cost money** (read). The embedding model is paid per call. The cost per ticket is tiny and capped by the daily
  budget, but it is not zero.
- **Embeddings are not refreshed** (read). A ticket whose title or description
  changes after it was embedded keeps its old vector.

### Reply drafts

**What it does.** A "Draft reply" button by the agency reply box (staff only).
The AI writes a first draft into the box; the agent edits and sends it as
usual. Nothing is ever sent automatically.

**How it works.** `backend/app/ai/drafts.py` and `api/routes/drafts.py`
(`POST /api/tickets/{id}/draft`):

- **What the model sees,** with emails, phones and passports masked: the
  ticket's facts (booking, hotel, supplier, check-in and deadline in hotel time,
  issue, triage summary, status, the agent's name), the original request and the
  last 10 agency-visible messages, the top suggested template as a guide to tone,
  and the last staff reply on the closest similar resolved ticket as an example.
  With the *AI case history* switch on, it also sees the case's history across
  linked tickets (the Case history brief below, plus the last 6 messages on the
  earlier tickets), so a draft acknowledges repeat contacts and does not repeat
  a promise that was missed.
  The thread, history, template and example sit in data blocks the text cannot close,
  and the prompt says instructions inside them are ignored.
- **Rules in the prompt** (`draft-v2`): use only the given facts, never invent
  numbers, dates, names or promises, and write `[field]` for anything missing.
- **Number guard:** after the answer, any number of 5 or more digits that is not
  in the facts or thread becomes `[check]`. Every `[field]` left in the draft is
  listed under the box as "Fill in before sending", as for templates.
- **No transaction is open while the model runs:** the request reads what it
  needs, ends its transaction, then calls the provider. Calls are logged in
  `llm_calls` as purpose `draft` and count against the daily budget.
- **Fallback:** when the AI is off, over budget or fails, the box gets the top
  suggested template, filled, with the reason. If no template fits, the reason
  is shown and the box is left as it was.
- **Typed text:** if the agent has typed something, they are asked before it is
  replaced.

**Weak spots.**

- **The guard only checks long numbers** (read). An invented short amount, date
  or name can still appear. The agent must check every fact, and the box says
  so.
- **Only as good as the chosen model** (read). Draft quality and speed depend on
  `OPSDESK_LLM_MODEL`; a slow answer makes the button wait up to the provider timeout.
- **No record of draft use** (read). Whether a draft was sent as is, edited or
  thrown away is not tracked, so its usefulness cannot be measured yet.

### Case history (AI assist over linked history)

**What it does.** A "Case history" card on staff tickets, shown when the case has
linked tickets, a broken promise or an agency that keeps chasing. It answers
"what has happened on this case?" without opening every linked ticket: how often
the agency has written and how many times since our last update, every promise
and whether it was kept, the refund's stage, escalations, earlier tickets with
their ratings, and what the next reply must do.

**How it works.** `backend/app/ai/case_history.py` and
`api/routes/case_history.py` (`GET /api/tickets/{id}/history`,
`POST /api/tickets/{id}/history/summary`, staff only):

- **The case** is the ticket's case graph (section 6: same booking, same group, linked by hand)
  plus tickets an agent confirmed as related. Agency messages are each ticket's
  original request and the external comments not written by staff or the desk.
- **The brief is rules only,** so it works with no AI provider. `brief()` is a pure
  function of the gathered facts and is unit-tested.
- **AI summary** (optional): with a provider and the *AI case history* switch on,
  the model gets the brief and the case's last 14 messages, masked, in data blocks.
  It must name only tickets on the case, and long numbers that are not in the
  facts become `[check]`. Logged in `llm_calls` as purpose `case_history`.
- **Kill switch** *AI case history*: off means no AI summary, and AI drafts read
  only the current ticket. The rule-based brief stays.

**Weak spots.**

- **Agency vs desk messages are told apart by author** (read). A staff reply
  posted under another label would count as the agency writing.
- **Related tickets on other bookings are included** (read). Their promises
  appear, but the refund line is always for this ticket's booking.

### Supplier escalation ladder

**What it does.** When a supplier or hotel goes quiet on a side conversation, OpsDesk
moves up their contacts: first desk, then duty desk, then manager.

**How it works.** `backend/app/tickets/supplier_ladder.py`, run every minute by the
"Supplier ladder" job. Contacts carry a `level` (1–3). For each open thread on an
active ticket, after our last outbound message, an organisation (by supplier or hotel
name) that has not replied gets a wait: 1h P1, 2h P2, 4h P3, 8h P4, at most 1h when
check-in is under 12 hours away. Past it, the next contact not already on the thread
is added, a message from *OpsDesk (supplier ladder)* goes to everyone with the first
request repeated (`via = "ladder"`), a staff timeline event is logged and the owner
gets a *Supplier silent* alert. One step per thread per run; the new message restarts
the wait. At the top, the owner is alerted once to call. Each thread in the ticket
detail carries `ladder`: who we wait on and when it climbs next.

**Weak spots.** Replies are matched by sender address, so an answer from an address
not in the directory does not stop the ladder. Messages go through the same mock
outbox as other side conversations.

### Cost of misses

**What it does.** On the Pilot page, what missed SLAs, broken promises and repeat
contacts cost in the last 30 days, in rupees, against the 30 before, by agency.

**How it works.** `backend/app/reports/breach_cost.py`, `GET /api/pilot/breach-cost`
(lead, EM). SLA missed (deadline in the window and resolved after it, or still open
past it): a goodwill credit by tier (₹2,500 / ₹1,500 / ₹750). Promise broken in the
window: ₹1,000. Repeat contact (a new ticket linked to an earlier one on the same
booking): 20 minutes at ₹450 an hour. Plan B rebookings confirmed with the supplier at
fault: the difference paid up front, shown with what is claimable; only the part not
recovered counts as lost. Automatic answers to "any update?" are credited with the
same 20 minutes. The repeat count is a filtered count: as a `WHERE`, Postgres plans the
link self-join badly (minutes instead of a third of a second).

**Weak spots.** The unit costs are assumptions to replace with TBO's goodwill policy
and staff costs. A miss is charged once per ticket, however late.

### Learned replies

**What it does.** Proposes new templates from replies agents keep typing by hand that
agencies rate well; the lead or an EM approves or dismisses each.

**How it works.** `backend/app/tickets/learned_replies.py`; `GET /api/templates/learned`,
`POST /api/templates/learned/{fingerprint}/approve|dismiss`. Staff replies on tickets
resolved in the last 90 days (not automatic answers) are reduced to a shape: greeting
dropped, 7-digit booking numbers to `{tboh}`, known hotel names to `{hotel}`, dates to
`[date]`, amounts to `[amount]`. Shapes are grouped by theme. A proposal needs 15 uses,
8 ratings averaging 4 or more and 0.3 above the theme's average, and under 60% word
overlap with every active agency template on that theme. Approving adds a template with
`Hello {requester},` and `{agent}` around it; approved and dismissed shapes are kept in
`learned_reply_dismissals` so they are not proposed again. The seeded history adds one
synthetic staff reply to 60% of resolved tickets with a booking: a specific phrasing per
theme, more common on well-rated tickets, and two vague ones.

**Weak spots.** Exact shapes only: two replies that differ by a word are two
candidates. Correlation, not cause: a reply rated well may just sit on easier tickets.

### Staffing forecast

**What it does.** On the Team page (lead, EM): tickets expected per region per hour
for the next 24 hours, against agents on shift, with shortfalls as sentences.

**How it works.** `backend/app/reports/staffing.py`, `GET /api/agents/staffing`. Each
region's tickets a day over the last 28 days are spread over a fixed business-day
curve in the region's time zone; each high-risk arrival from the radar adds half a
ticket over the 6 hours before check-in; an open disruption adds 30% for 6 hours.
Agents needed = expected ÷ 4 tickets an agent-hour; on shift = available agents whose
UTC shift covers the hour, a two-region agent counting half in each. A gap under a
quarter of an agent is absorbed; otherwise it is rounded to whole agents (at least
one). Short hours merge into windows, bridging one-hour dips.

**Weak spots.** The curve is an assumption: the synthetic history has no daily
pattern. EMs are not counted as capacity.

### Waiting on a supplier or another team

**What it does.** Pending asks who the ticket waits on. Waiting on the agency pauses
the SLA as before; waiting on a supplier or another TBO team pauses it only for a
limited time, so a dependency can't hide a late ticket.

**How it works.** `Ticket.pending_on` (agency, supplier, team), set with the status
(`PATCH /api/tickets/{id}` with `pending_on`, or alone to change it while pending).
`sla.pause_cap`: none for the agency; 0 for P1, 1h P2, 4h P3, 8h P4 otherwise.
`pipeline.paused_so_far` credits the current pause only up to the cap, and
`apply_deadline` treats a wait past its cap as running (the SLA monitor's
`watch_paused` logs "Clock running again"). Leaving Pending credits `credited()` and
clears `pending_on`. `side_threads.supplier_answered` reopens a ticket waiting on a
supplier when a supplier or hotel answers, logged or through the portal.

**Weak spots.** The cap is per wait: moving out of Pending and back starts a new one.
A wait on another team has no link to that team's own queue.

### Emerging themes

**What it does.** On Insights, groups the tickets the classifier could not place by
the problems they share that the 8 intents do not cover, with a "rising" flag.

**How it works.** `insights.emerging_themes`, pure and unit-tested. Input: the
low-confidence tickets in the period and every ticket's text. Word pairs (stop words
removed, never across a sentence end) that appear in 8+ unplaced tickets, are 3x more
common there than overall, and are absent from the intent training examples become
phrases. Phrases sharing 30% of their tickets merge into one group, then groups sharing
a distinctive word ("visa", "gst" and "gstin") merge. A theme is named by its most common
word pair without an everyday word (in 8%+ of all tickets). Rising: 5+ this week and
twice last week. The history writes three outside-the-taxonomy topics into part of its
low-confidence tickets, with a separate random source so no other demo number moves.

**Weak spots.** Word pairs, not meaning: two phrasings with no shared word or pair stay
apart. Turning a theme into an intent is still manual.

### Archiving closed cases

**What it does.** Every 6 hours, closed cases resolved more than
`OPSDESK_ARCHIVE_AFTER_DAYS` (365) ago leave the live tables for the archive, and stay
downloadable.

**How it works.** `backend/app/platform/archive.py`. In batches of 2,000: each ticket's
full record (ticket, comments, timeline, side conversations with participants and
messages, links, rating) is appended as one JSON line to
`OPSDESK_ARCHIVE_DIR/agency-<id>/<YYYY-MM>.ndjson.gz` (each run adds a gzip member, still
one valid file), indexed in `archived_tickets` (RLS: staff, or the agency for its own),
then the ticket is deleted; every table pointing at it cascades or sets null.
`GET /api/exports/archive` lists months; `/api/exports/archive/{agency}/{month}`
downloads one, checked against the index under the caller's RLS. Kill switch
*Archive closed cases*. In Docker the directory is the `archive` volume.

**Weak spots.** A local volume, not real object storage: production would write to S3
or GCS with lifecycle rules. A failure after writing files but before the commit leaves
those records in the file twice on the next run; the index (one row per ticket) stays right.

### Group bookings as one case

**What it does.** Rooms booked as one group are one case: tickets about any room
link together, and the ticket page shows every room with one reconfirm-all action.

**How it works.** `Booking.group_ref`. `linkage.link_on_create` links a new ticket to
the same agency's tickets on the group's other bookings (kind `group`, part of the case
like same-booking links; only suggested while auto-linking is paused).
`backend/app/tickets/groups.py` and `api/routes/groups.py`:
`GET /api/tickets/{id}/group` lists the rooms (status, latest reconfirmation, open
ticket), `POST /api/tickets/{id}/group/reconfirm` calls the arrival radar's `request`
for every unconfirmed room not already asked (once per booking while open).

**Weak spots.** The group reference is mocked on the bookings table; the real TBO
Booking API would supply it. There is no bulk Plan B for a group yet (disruption mode
rehouses by hotel, which covers an overbooked group's hotel).

### Instant answers to "any update?"

**What it does.** When an agency message only asks for an update, OpsDesk answers
at once with the case's real status: who owns it, the refund's stage and whether
it is late, our open promise and when it is due (in the agency's time), and how long
cases like this usually take. The owner gets one alert saying it was answered.

**How it works.** `backend/app/tickets/chasers.py`:

- **A chaser** is short (300 characters or less), matches a chase phrase ("any
  update", "still waiting", "kindly revert", "koi update"…) and nothing that needs
  a person: a new request (cancel, change, add), a complaint, or a request for a
  manager. The usual time is left out when the refund is late or a promise has
  passed, where it would read as an excuse.
- **Portal messages** are answered right after the agency's comment is saved, in
  a system session (`after_agency_message`), because the agency's own session
  cannot read the kill switch or promises or queue email. It never fails the
  agency's request. **Email replies** are answered inline by intake, which already
  runs as the system, and the answer is emailed through the outbox.
- **Not our update:** the answer is a comment with `source = "auto_status"`. Case
  history skips it (and says how many were sent), the handover still shows a
  reply owed, and promises are only kept by staff replies.
- **Limits:** one per ticket every 4 hours, none within 15 minutes of a staff
  reply, only on active tickets. Kill switch *Instant answers*.

**Weak spots.**

- **Rules, not understanding** (read). An unusual chaser is not caught; an
  update request that hides a new ask without a listed word could be answered.
  The owner is alerted either way.
- **English answers only** (read). A chaser in Hindi gets an English answer.

### Resolution time for agencies

**What it does.** Every open ticket shows the agency how long cases like it
usually take: on the ticket ("When to expect an answer") and in its list.

**How it works.** `backend/app/tickets/eta.py`: one query over the last 90 days of
resolved tickets with `GROUPING SETS` gives the median and 80th percentile time
to resolve per intent + priority + region, intent + priority, intent, and the whole
desk. The most specific group with 20+ tickets is used. It is read in a system
session (only the numbers leave it) and cached for 10 minutes. Past the 80th
percentile the ticket says it is taking longer than usual; while pending, that it
is waiting for the agency. Without statistics there is no estimate, never an error.

**Weak spots.** History, not a promise: a ticket can show "usually 10 hours" while
its SLA says 6. The synthetic history makes the numbers illustrative.

### Agency health and churn warning

**What it does.** One score out of 100 per agency over the last 30 days, with
the reasons and a trend, so account managers call unhappy agencies before they
move their bookings.

**How it works.** `backend/app/reports/agency_health.py`. Points lost, each capped:
repeat contacts (share of new tickets linked to an earlier one on the same
booking, up to 25), SLA missed (up to 25), ratings of 1 or 2 (up to 20), broken
promises (6 each, up to 15), refunds late now (4 each plus 1 per ₹50,000, up to
15), open escalations (3 each, up to 9). 80+ healthy, 60–79 watch, below 60 at
risk. Shares need 5 tickets or 3 answers before they count. The trend compares
the first four factors with the 30 days before ("falling" at 8 points or more).
`GET /api/accounts/health` (lead, EM) feeds the Accounts page; ticket detail
carries `agency_health` for staff when an agency is not healthy (cached 2 minutes,
system session).

**Weak spots.** The weights are a starting point to tune on real churn. The scores in
the demo come from synthetic history, where each agency was given its own character
(Skyline is the one at risk), so they show how the score works, not a finding.

---

## 10. Email intake

**What it does.** Turns emails to the support mailbox into tickets, or into
replies on existing tickets.

**How it works.** `backend/app/mail/intake.py`:

1. **The same email twice** is stored once, using the unique Message-ID. The
   email is committed with status "reading" before anything slow happens.
2. **Who sent it**: an exact match on a known agency contact. Otherwise, if
   exactly one agency has contacts on that email domain, that agency.
   Otherwise the email waits in the Inbox for an agent to place.
3. **Reply or new**: `[OpsDesk #1234]` in the subject, or a reply to an email we
   already received, adds a comment to that ticket. This only happens if the
   ticket belongs to the sender's agency.
4. **Reading the email** (`ai/triage.py`): for a fresh email from a known
   agency, the LLM reads the intent, booking numbers, urgency and a one-line
   summary. If the LLM is not configured, switched off (`llm_triage`), over
   budget, slow or gives an unusable answer, the built-in classifier reads it
   instead, and the Inbox says why. Unknown senders and replies are never sent
   to the LLM.
5. **Same booking, same issue**: if the email names one of the agency's own
   bookings and the reading is confident (LLM 0.6, classifier 0.45), an active
   ticket on that booking with the same intent gets the email as an agency
   reply instead of a new ticket. An urgent email raises that ticket's priority
   (never lowers it). This is skipped while auto-linking or intent
   auto-classification is paused.
6. **New ticket**: the TBOH comes from the text (the LLM's booking numbers are
   used only if they appear in the email and belong to the sender's agency).
   Quoted history and signatures are removed. An urgent email raises priority to
   P2, never P1 (P1 comes only from the travel clock). When the LLM reads the
   email it judges urgency from the situation (guest at the hotel now, check-in
   today or tomorrow); the words "urgent" or "asap" alone do not count, because
   anyone can type them, including an instruction injected into the email. Only
   the classifier fallback uses those words. The pipeline then runs
   as usual.
7. **More than one booking**: a ticket has one main booking (the first of the
   agency's own bookings named). Any others are shown in the Inbox step ("also
   mentions ...") and noted on the ticket's timeline, and an open ticket on one
   of them is suggested as a link, never linked silently. The same applies to
   portal tickets when they are read.

**Never inside a transaction.** The LLM call can take seconds, so intake works
in three steps: store and commit the email ("reading"), read it with no
transaction open, then decide in a second short transaction that locks the
email row and checks it is still waiting. Two workers that read the same email
can therefore never both decide it. An email left "reading" by a crash is
finished by a monitor that runs every minute and picks up emails older than two
minutes. Each step (sender, read, booking, match, result) is saved on the email
as a `trace`. In the Inbox, "How it was handled" opens the email and draws
these steps top to bottom (`components/FlowPath.tsx`): a tick for done, amber
for something to check, red where it stopped, a dash for a skipped step, and a
turning ring while the email is still being read. The AI's one-line summary
and the full email sit beside it.

The provider webhook checks a shared secret with a constant-time comparison.

**Where emails come from.** Two doors, one intake:

- **IMAP poller** (`backend/app/mail/imap_poller.py`). Set `OPSDESK_IMAP_HOST`,
  `OPSDESK_IMAP_USER` and `OPSDESK_IMAP_PASSWORD` (Gmail and Outlook need an app
  password). Every 30 seconds it reads unread mail from the folder. Each message
  is parsed by `mail/parsing.py`: encoded headers, multipart and HTML-only bodies,
  attachment names listed at the end, a stable Message-ID made from the content
  when the sender left it out, and `References` used when `In-Reply-To` is
  missing. Out-of-office replies, bounces, bulk mail and mail from the support
  address itself are skipped, so two auto-responders cannot loop. A message is
  marked read only after intake commits it; if it fails three times it is
  marked read and flagged in the mailbox for a person.
- **Provider webhook** `POST /api/inbound/email`, and the Inbox test email
  sender. The sender (and its endpoint, `/api/inbox/simulate`) exists only
  while `demo_mode` is on, so real agents never see a fake-mail form.

**Weak spots.**

- **Free email domains** (fixed). Domain matching skips public providers
  (`PUBLIC_DOMAINS` in `intake.py`: Gmail, Outlook, Yahoo and others), so an
  agency contact on `gmail.com` matches only that exact address. Ticket numbers
  in subjects are still guessable by a real agency contact (see below).
- **The sender address is trusted as written** (read, also in FEATURES.md).
  Anyone can fake a From address.
- **Held emails** (fixed). Each held email is now decided in its own
  transaction, so one failure no longer blocks the rest. They are still read
  one after another, so a long queue on resume takes a while with the LLM on.
- **LLM confidence is not calibrated** (read). The 0.6 threshold is a starting
  point until the evaluation set measures how often a confident reading is wrong.
- **A rare double read** (read). If the crash monitor and a slow live read
  overlap, the LLM may be called twice for one email. Only one decision is
  made, but the call is paid twice.
- **The poller keeps its retry count in memory** (read). A restart resets it,
  so a message that always fails is tried three more times after each restart.
- **One mailbox, one API process** (read). Two API replicas would both poll the
  same mailbox. Message-ID dedupe stops double tickets, but the work is done
  twice. Run the poller in one process, or take a Postgres advisory lock per tick.
- **Merging trusts the reading** (read). If the AI or classifier labels a new
  problem with the same intent as an open ticket on that booking, the email
  joins that ticket instead of opening its own. It stays visible as an agency
  reply, but an agent has to split it out by hand if it was really separate.
- **Attachments are named, not stored** (read). Agents see `[Attachments:
  voucher.pdf]` but cannot open the file from OpsDesk.

**How to improve it.**

- Let each agency register verified domains (public domains are already skipped).
- Check the provider's signature and the email's SPF and DKIM results before
  matching.
- Put an unguessable token in the reply address instead of relying on the
  ticket number in the subject.

### Correcting intake from the Inbox

Intake never waits for a person: every email is acted on as it arrives. The
Inbox (`pages/InboxPage.tsx`) has two panes. The left lists emails (sender,
time, subject, a snippet and what intake did), unknown senders first, with
filters for All, Needs an agency, New tickets and Added to cases, and a count
for today in the header. The right shows the selected email in full and a
"What OpsDesk read" panel: the AI summary, type, how sure and by what (AI or
keyword rules), the booking intake matched (not only numbers the reader pulled
out), what intake did, and the step-by-step flow on request. Under it are large
buttons: open the ticket, the two corrections below, or, for an unknown sender,
choose the agency. Below 900px wide the list shows alone and an email opens in
its place. The demo test-email form sits behind "Send a test email".
Both are staff only (`api/routes/inbox.py`, `mail/intake.split` and
`mail/intake.join`), take a row lock on the email, and add an internal timeline
note plus a "Corrected" step to the email's flow.

- **Wrong ticket? Make it separate** (`POST /api/inbox/{id}/split`): only for an
  email intake merged into an open ticket as the same booking and issue. It gets
  its own ticket from the stored reading (the AI is not called again). Its message
  stays on the first ticket, because the agency has already seen it there; both
  tickets get a note saying where it went. When both share a booking number the
  new ticket still shows under Linked case, as a separate issue.
- **Belongs with another ticket?** (`POST /api/inbox/{id}/join`): only for an
  email that opened its own ticket. It confirms a link between that ticket and
  the one you name (same agency only), so they show as one case. Nothing is
  deleted or moved.

**Weak spots.**

- **No undo for a split** (read). The new ticket stays; close it, or join it back.
- **A thread reply can't be split** (read). Only same-issue merges can; a reply to
  our own email is assumed to be on the right ticket.

### Email replies to the agency (outbox)

**What it does.** When staff post an external reply on a ticket the agency
emailed about, the reply is emailed to them, and their answer threads back onto
the same ticket.

**How it works.** `backend/app/mail/outbox.py`:

- **Queue.** The comment route calls `queue_reply`, which adds an
  `outbound_emails` row in the same transaction as the reply. It goes to the
  address that last emailed in on that ticket. Portal-only tickets, internal
  notes and agency replies are never emailed, and the desk never emails its own
  addresses.
- **Threading.** The subject is `Re: [OpsDesk #id] <title>` (line breaks removed,
  so a title cannot add headers), and `In-Reply-To` and `References` point at the
  agency's last email. Intake threads an answer by the ticket number, by an
  earlier inbound email, or by the Message-ID of an email the desk sent.
- **Send.** The outbox job (`workers.py`, every `OPSDESK_OUTBOX_POLL_SECONDS`)
  claims due rows with `FOR UPDATE SKIP LOCKED` in a short transaction, sends
  them over one SMTP connection (SSL or STARTTLS, never plain) with no
  transaction open, then records each result. A failure waits 1, 5, 15 and then
  60 minutes before the next try; after 5 tries the email is marked failed.
  Sends and final failures go on the ticket's internal timeline.
- **Modes** (`OPSDESK_MAIL_SEND_MODE`): `off` (the default; replies are marked
  "not emailed"), `redirect` (every email goes to `OPSDESK_MAIL_REDIRECT_TO`,
  with the real recipient named in the body and an `X-OpsDesk-Original-To`
  header) and `live`. Switching to off marks waiting emails "not emailed", so
  they never go out by surprise later. With SMTP settings missing, emails wait
  and say why.
- **What staff see.** A line under each emailed reply: sent (and to whom),
  waiting, retrying with the last error, failed, or not emailed. Only staff can
  read `outbound_emails` (row-level security); agencies see the reply itself.
- **No loops.** The IMAP poller skips mail from the SMTP from-address as well
  as the support addresses, so a redirect to the support mailbox is not read
  back in as a new ticket.

**Weak spots.**

- **At least once, not exactly once** (read). If the process dies after the
  SMTP server accepted an email but before the result is saved, the row is
  claimed again after 15 minutes and sent a second time.
- **One recipient, plain text** (read). No CC, no HTML, no attachments.
- **No bounce handling** (read). A bounce that arrives later is skipped by the
  poller as an auto-reply; the email still shows as sent.

---

## 11. The intent model and Insights

**What it does.** Guesses what each ticket is about, and turns that into weekly
themes for the product team (gap P5).

**How it works.**

The model (`backend/app/ai/intent.py`) turns text into word and letter
patterns (TF-IDF) and feeds them to a logistic regression. It is retrained from
scratch at every API start, on about 80 hand-written example sentences across
8 intents (`intent_data.py`). If its confidence is 0.45 or more, the intent is
applied automatically. Below that, the ticket is flagged "needs review".

Insights (`backend/app/reports/insights.py`) groups tickets by theme and shows
this week or the last 30 days against the period before, an 8-period trend, repeat-contact rate, SLA-missed
rate and time to resolve. A theme is marked "rising" when it has at least 20
tickets and is up 25% or more. It also finds typical phrases for each theme
(class-based TF-IDF). Problems outside the 8 intents show separately as **Emerging
themes** (section 9). An early review measured it at about 0.1 seconds over 50,000
tickets.

**Weak spots.**

- **The model's accuracy is unknown** (read). There is no test set, so the
  "86% confident" shown on screen is the model's own opinion, not a measured
  accuracy. 80 hand-written sentences will not match how agencies really write
  (short, mixed languages, pasted emails).
- **"Themes" are the 8 intents renamed** (read). `themes = [THEMES[intent]]`.
  A new problem shows under Emerging themes only if the classifier was unsure about it; one it confidently
  misreads (for example a payment gateway outage read as "Payment issue") stays hidden.
- **The history is synthetic** (read). `--history 50000` loads generated tickets whose
  trends were put there by the generator, so what Insights finds in them shows how it
  works, not a finding. Without it, trends are mostly empty until real tickets
  accumulate.
- **Agent corrections are logged but never used** (read). Retraining,
  and going live only if the new model scores better, is not built; the deck lists it
  as later work.

**How to improve it.**

1. **Measure first.** Label 300 to 500 real (anonymised) tickets from Zendesk
   and keep them as a test set. Report accuracy per intent, and how often a
   confident guess is wrong.
2. **Retrain from corrections** on a schedule. Promote the new model only if it
   beats the current one on the test set. Save the model version on every
   prediction (the field already exists).
3. **Theme discovery by meaning.** Emerging themes match word pairs. Clustering the
   embeddings of "needs review" tickets would also join phrasings that share no words.
4. **PII masking** (done for email addresses, phone numbers and passport numbers, see
   `ai/redact.py`). Guest names and hotel names still go to the LLM because it needs
   them; masking names would need a name-recognition model.

---

## 12. Exports and sync

**What it does.** Downloads any number of tickets, removing Zendesk's limit of
about 3,000 rows (gap P6).

**How it works.** `backend/app/api/routes/exports.py`. `POST /api/exports` checks
the filters and returns a link that is valid for 2 minutes. Opening the link
streams rows straight from the database in chunks of 2,000, as CSV or one JSON
object per line, so memory stays flat. About 50,000 rows take under two seconds. In
CSV, a cell starting with `=`, `+`, `-`, `@`, a tab or a carriage return gets a leading
apostrophe, so a ticket title can't run as a formula in Excel. Agencies can export too, and isolation (section 4) limits
them to their own rows. `updated_since` returns only rows changed after a time,
for syncing to another system.

**Weak spots.**

- **`updated_since` can miss rows** (read). `updated_at` is set to the time the
  transaction *started*, but the row only becomes visible when it *commits*.
  Picture a sync that runs between those two moments. It records "I have
  everything up to 10:00:05". The row then commits with a 10:00:03 timestamp,
  and the next sync, asking for "after 10:00:05", never sees it. Rows are also
  sorted by id, not by `updated_at`. Rows the archive job removes are not announced.
- **The link carries the token in the URL** (read, also in FEATURES.md). It ends
  up in nginx access logs and browser history. It expires in 2 minutes but can
  be used many times in that window.

**How to improve it.**

- For sync, use a change sequence number (a counter that grows on every change,
  in commit order) instead of timestamps. Or have the consumer overlap its
  window by a few seconds and drop duplicates by id. Long term, the deck's
  outbox and Kafka feed is the right answer.
- Make export links single-use (store the `jti` that is already in the token).

---

## 13. Live updates

**What it does.** Refreshes queues and tickets within about a second of any
change, in every open browser.

**How it works.** `backend/app/platform/live.py`. After every database write,
the API queues a Postgres `NOTIFY` with only ids, for example
`{"type":"ticket","ticket_id":1309,"agency_id":2}`. Postgres delivers it only
if the transaction commits. A listener thread passes it to every connected
browser that is allowed to see it. The browser then refetches over the normal
API, where isolation applies. The login token is sent as the first socket
message, not in the URL.

This is a clean design: no ticket content goes over the socket, and a
rolled-back change never announces itself.

**Weak spots.**

- **Every staff browser hears every event** (read). Each event makes each open
  queue refetch. With 200 agents and a busy desk, that is a lot of identical
  requests for changes most of them don't care about.
- **Events can be lost** (read). If the listener reconnects, anything announced
  during the gap is gone. The 60-second polling fallback covers it, slowly.
- **Agencies learn that something changed** (read). An agency's browser gets an
  event even when the change was internal (for example an internal note). It
  can't see the content, only that something happened.

**How to improve it.**

- Send events per view, for example only to browsers whose queue contains that
  ticket, or batch them per second.
- Send a "resync" to everyone after the listener reconnects.

### Who else is on this ticket (presence)

**What it does.** On a ticket, staff see a line such as "Also here: Aisha Khan
is typing an internal note". If someone else is typing in the same kind of box
as you (agency reply, internal note or supplier message), a short warning shows
above your send button. Agencies never see it.

**How it works.** The ticket page (`frontend/src/app/presence.tsx`) sends small
messages up the existing socket: `viewing` when it opens and every 20 seconds,
`typing` with the box at most every 3 seconds while keys are pressed, and
`left` when it closes. The server (`presence_message` in
`backend/app/platform/live.py`) ignores anything from agency users and bad
input, takes the user id and name from the session, and allows at most 10
messages per 5 seconds per socket. A socket views one ticket at a time, so
opening another ticket leaves the first one.

Each message goes out as a `NOTIFY` on `opsdesk_presence`, so every API process
hears it. Each process keeps a list per ticket in memory. Viewing expires after
45 seconds without a heartbeat and typing after 6 seconds; a closed socket is
removed at once. When a ticket's list changes, the process sends
`{"type":"presence","ticket_id":…,"people":[…]}` to its own staff sockets on
that ticket. Several tabs of one person count once. Nothing is stored.

**Weak spots.**

- **It is advisory, not a lock** (read). Two people can still both send a reply.
  The warning only makes it less likely.
- **Messages can be lost** (read). If the listener is reconnecting, presence
  messages in that gap are gone. Heartbeats repair the list within 20 seconds;
  typing during the gap is not shown.
- **"Supplier message" covers every side thread** (read). Typing in one supplier
  thread shows the warning in all of that ticket's supplier threads.
- **The ticket id is not checked against the database** (read). Staff can see
  every ticket, so a made-up id only creates a list nobody else looks at.
- **A missed list after a "resync"** (read). If a browser falls 500 events
  behind, its queue is cleared and the current list is only sent again when it
  next changes.

### Alerts (the bell)

**What it does.** Staff get a bell in the top bar with an unread count and their
latest 20 alerts. Clicking one opens the ticket and marks it read; "Mark all
read" clears the count. Agencies have no bell.

**How it works.** `backend/app/platform/alerts.py` has one function, `alert()`,
called inside the transaction that makes the change:

| When | Who is alerted | Kind |
|---|---|---|
| A ticket is routed or assigned to someone, or an EM returns it | the new owner | assigned |
| The agency replies in the portal or by email | the owner | agency_reply |
| A ticket is escalated (by hand or by the SLA monitor) | the EM it went to | escalated |
| Someone else escalates your ticket | the previous owner | escalated |
| The SLA monitor auto-escalates your breached ticket | the previous owner | sla_breached |
| Your ticket becomes at risk (same rule as the queue) | the owner | sla_at_risk |
| Someone @mentions you in an internal note | you | mention |
| Your reminder is due | you | reminder |
| A supplier or hotel answers through the portal | the owner | supplier_reply |
| A supplier stays silent and the ladder climbs, or runs out | the owner | supplier_silent |
| A promise to the agency is about to lapse, or was broken | the owner | promise_due, promise_broken |
| The arrival radar finds a problem with a guest's booking | the owner | arrival_risk |
| An agency rates a resolved ticket 2 or less, or says it isn't solved | the owner | low_csat |
| Someone hands their shift over to you | the incoming agent | handover |

Nobody is alerted about their own action. The at-risk check runs in the SLA
monitor; a `dedupe_key` of ticket plus deadline makes it fire once, and again
only if the deadline moves. Each alert queues a `{"type":"alerts","user_id":…}`
live event, delivered at commit and sent by the hub only to that user's
sockets; the bell then refetches `GET /api/alerts`. Marking read
(`POST /api/alerts/{id}/read`, `POST /api/alerts/read-all`) announces to your
own other tabs the same way. Alerts older than 30 days are deleted by the SLA
monitor; the ticket timeline keeps the history.

**Weak spots.**

- **No alert if nobody owns the ticket** (read). An agency reply on an
  unassigned ticket alerts no one; it still shows in Triage.
- **Staff replies and notes don't alert the owner** (read). Only an @mention
  does.
- **Escalated tickets get no at-risk alert** (read). Their clock is not
  "workable", same as the queue.
- **An alert disappears with its ticket** (cascade). Only the archive job deletes
  tickets, a year after they were resolved, long after their alerts have expired.
- **No email or desktop notification** (by design for now). If the tab is
  closed, the count waits until you come back.

### @mentions in internal notes

**What it does.** In the Internal tab, typing `@` opens a list of staff (agents,
EMs and leads). Arrows move, Enter or Tab picks, Esc closes. Picking writes
`@Aisha Khan (Agent 07)` into the note. When the note is saved, each person
still named in it gets a "mention" alert. Saved notes show mentions highlighted.

**How it works.** The browser (`frontend/src/pages/ticket/Mentions.tsx`) keeps
the ids of people picked and sends only those whose `@name` is still in the
text, as `mentions` on `POST /api/tickets/{id}/comments`. The server
(`_mentioned_staff` in `backend/app/api/routes/tickets.py`) refuses mentions on
anything but an internal note, of anyone who is not staff, or of anyone not
named in the text, before anything is saved. It stores the ids on the comment
(`comments.mentions`) and alerts each person in the same transaction, never the
author. `GET /api/staff` feeds the picker (staff only).

**Weak spots.**

- **Names are matched as text** (read). Renaming a user later leaves old notes
  showing the old name, unhighlighted.
- **No mentions in agency replies or side threads** (by design). Supplier
  threads could use them later.
- **Mentioning someone does not give them the ticket** (by design). It is an
  alert, not a transfer.

### Reminders

**What it does.** "Remind me" in the ticket header (staff) sets a reminder for
yourself: in 1 hour, in 4 hours, tomorrow 09:00 your time, or 3 hours before
check-in, with an optional note. The ticket is not hidden and its SLA keeps
running. Your queue cards show a small bell on tickets where you have one.

**How it works.** `backend/app/platform/reminders.py` and
`backend/app/api/routes/reminders.py`. The browser sends the exact instant; the
server refuses times less than a minute ahead or more than 60 days ahead, times
without a zone, and more than 10 pending reminders per person per ticket, and
accepts an `Idempotency-Key` so a double click sets one. Every 30 seconds the
reminder job claims due rows with `FOR UPDATE SKIP LOCKED` (so two API
processes never fire one twice) and, in one transaction, adds an alert of kind
`reminder`, an internal timeline entry "Reminder for <name>: <note>", and marks
it fired. Setting, cancelling and firing send a `{"type":"reminders"}` live
event to your own tabs only, so the queue icon updates at once.

**Weak spots.**

- **Up to 30 seconds late** (read). The job's interval.
- **Fires on resolved or closed tickets too** (by design). A follow-up after
  resolution ("check the refund landed") is a normal use; cancel it if not.
- **"Tomorrow 09:00" is your browser's time**, not the hotel's (by design: it is
  your reminder).
- **Nobody else can see it** (by design). A lead cannot see what reminders an
  agent has set on a ticket they take over; reassignment does not move them.

---

## 14. Safety features: duplicate protection and kill switches

**Duplicate protection** (`backend/app/tickets/idempotency.py`). The browser
sends an `Idempotency-Key` with each new ticket, reply or side-thread message.
The key is claimed in the same transaction as the write. A double-click or a
retry therefore creates one ticket, not two. Reusing a key for a different
request is refused. Keys are kept for 24 hours. If a ticket's setup failed, a
replay returns the saved ticket and the setup monitor finishes it (section 5).

**Kill switches** (`backend/app/platform/automations.py`). A lead can pause any of
14 automations with a reason: auto-routing, auto-linking, SLA escalation,
classification, email intake, proactive cases, automatic reconfirmation, instant
answers, the supplier ladder, archiving, and the four AI features (reading,
translation, handover summary, case history). Each automation checks its switch right before acting. When
paused, it leaves a note on the ticket and leaves the work to a person. Every
change is logged. This is good practice and few hackathon projects have it.
Weak spot: pausing classification once crashed Insights (fixed), so paused states
need tests on every screen.

**LLM safety** (`backend/app/ai/llm.py`). Every LLM call is logged in
`llm_calls` (purpose, model, prompt version, outcome, tokens, cost, time).
Calls stop for the day once `OPSDESK_LLM_DAILY_BUDGET_USD` is spent, or once
`OPSDESK_LLM_DAILY_CALL_LIMIT` calls have been made (free models report no
cost, so only the call limit stops them before the provider's own cap). For
"thinking" models the client caps reasoning (`OPSDESK_LLM_REASONING_EFFORT`,
default low); without the cap a thinking model can spend the whole token limit
reasoning and return nothing, which is logged as "answer cut off". Because
even low effort can use 800+ tokens, every chat call also gets 1,500 extra
output tokens for thinking (`THINKING_ALLOWANCE`) on top of the caller's
answer limit whenever an effort is set; only tokens used are billed. Answers
must match a strict JSON schema and are checked again in code. The email is
sent as untrusted data inside a fenced block, with email addresses, phone
numbers and passport numbers replaced by `[email]`, `[phone]` and `[passport]` (`ai/redact.py`), and OpenRouter only routes it to
providers that do not store or train on prompts (`data_collection: deny`). Tests use a fake backend and never call the network.

---

## 15. The frontend

**What it does.** The screens for agencies, agents, EMs and leads.

**How it works.** React 19 with TypeScript, built by Vite, served by nginx.
`src/api/client.ts` has a small `api()` helper and a `useApi()` hook that loads and
optionally polls data. `src/app/live.tsx` keeps one WebSocket per browser tab.
Pages are in `src/pages/` and load on demand. nginx adds the security headers (a
Content-Security-Policy for this origin only, no framing, no referrer) and rechecks the
page itself on every load, so a new build shows up at once. On the ticket page, staff see "What the agency
needs" at the top of the side column (`pages/ticket/ReadingCard.tsx`): the AI's
summary, the issue and how sure the reading is, booking numbers and dates found
in the text, urgency, and who read it (the AI, or the classifier and why). While
the background reading runs it shows a turning ring and updates by itself.

**Weak spots.**

- **No component tests** (checked). oxlint, the TypeScript compiler and one browser
  test (the 5-minute demo run, `e2e/five-minute-run.spec.ts`) check the code. Pages
  and states outside that run are not tested.
- **Types are written by hand** (read). `src/api/types.ts` duplicates the Python
  schemas and can drift from them. An early Insights crash happened because a type
  said `number` where the API sends `number | null`.

**How to improve it.**

- Generate the TypeScript types from FastAPI's OpenAPI schema (for example
  `openapi-typescript`), so they can't drift.
- Add a few component tests (Vitest) for the main pages, including "classification
  paused" and "empty data" states.

### Urgency board

**What it does.** `/board` (every staff role, under Queues) shows all open
tickets in columns by SLA time left: Breached, Under 1 hour, Today (under 8
hours), Later, and No SLA when any ticket lacks a clock. Above the columns is
the team (agents and EMs) with each person's load against their capacity and
whether they are off shift. Filters: All, Unassigned, Escalated, P1 only.

**How it works.** `frontend/src/pages/BoardPage.tsx`, front end only. It reads
`GET /api/tickets?view=open&limit=500` and `GET /api/agents`, reloads on live
ticket events and polls when the live connection is down. SLA columns are
recomputed every 15 seconds in the browser.

- **Assigning:** drag a ticket onto a person, or click a ticket and pick a
  person in the side panel (the keyboard path). Both call the existing
  `POST /api/tickets/{id}/assign`, so the same rules, timeline entry and alert
  apply. Any staff member can assign, as on the ticket page.
- **Undo:** the toast after each assignment has Undo for 10 seconds, which
  assigns the ticket back to its previous owner (or to triage).
- **Warnings, not blocks:** assigning past someone's capacity, or to someone
  off shift, goes through and the toast says so.
- **Escalated tickets** can't be dragged or reassigned here, because the assign
  API refuses them; an EM handles those.

**Weak spots.**

- **500 tickets at most** (read). Past that the board shows the most urgent
  500 only.
- **Undo is a second assignment** (read). It adds its own timeline entry and
  alert rather than erasing the first.
- **Drag and drop needs a mouse** (read). Touch screens and keyboards use the
  side panel instead.

### Focus mode

**What it does.** `/focus` (agents, under Queues) shows your own open tickets one
at a time, most urgent travel deadline first: the request, the last three
agency-visible replies, the booking facts and similar resolved tickets beside
it, and a reply box with the suggested template, the template picker and
Draft reply.

**How it works.** `frontend/src/pages/FocusPage.tsx`, front end only, on
existing endpoints:

- **Send and go to next:** posts the reply (`POST /tickets/{id}/comments`, with
  an idempotency key) and sets the ticket aside for the rest of this session.
  Replying does not change a ticket's order, so without this it would come
  straight back.
- **Escalate to EM:** asks for a reason, then `POST /tickets/{id}/escalate`.
  Escalated tickets leave focus mode because an EM owns them.
- **Snooze 30 min:** sets a personal reminder (`POST /tickets/{id}/reminders`)
  and hides the ticket from focus mode for 30 minutes. It never hides the
  ticket elsewhere or pauses its SLA.
- **Skip for now:** moves the ticket to the end of your focus list.
- **Session only:** what is set aside, skipped or snoozed is kept in this tab's
  `sessionStorage`. A new tab starts fresh. "Show the ones I replied to again"
  clears it.

**Weak spots.**

- **A new agency message doesn't bring a replied ticket back** (read) during
  the same session. The bell alert still fires, and the ticket is in My queue.
- **Not shown to EMs or leads** (read). Their own-queue tickets are mostly
  escalations, which focus mode leaves out.

### Morning briefing

**What it does.** `/briefing` (ops leads and EMs, first under Queues) opens with
the last 24 hours in numbers and the few things that need a decision, most
pressing first.

**How it works.** `backend/app/reports/briefing.py`, `GET /api/briefing` (lead
and EM only), and `frontend/src/pages/BriefingPage.tsx`.

- **Numbers (last 24 hours):** tickets resolved, compared with the same 24
  hours a week earlier; the share of those that met SLA; the median time to the
  first staff reply on tickets opened; tickets past SLA right now; tickets
  opened.
- **Cards,** each built only from data OpsDesk holds:
  - **Past SLA:** workable tickets past their deadline, and how many have no
    owner. Action: open the urgency board.
  - **Repeat hotel:** up to three hotels with 3 or more tickets in 7 days, with
    the issues and agencies. Urgent when one of them is an open P1.
  - **Load:** the fullest on-shift agent at or over capacity while another
    on-shift agent is at half or less. Action: move up to three of the busy
    agent's least urgent tickets (lowest priority, latest deadline, never P1 or
    escalated) through the normal assign API.
  - **Old refunds:** open refund tickets older than 7 days.
- **Agencies to watch:** at least 3 tickets in 7 days and at least 1.5 times the
  week before, with their most common issue.
- **Dismiss for today:** kept in this browser only (`localStorage`), and back
  the next day.

**Not built yet: shift cover.** A card like "nobody on shift from 2 to 3 pm" needs
agent scheduling (rotas, leave, swaps). OpsDesk only stores each agent's daily
shift hours, so such a card would be a guess. The Team page's staffing forecast
(section 9) compares those hours with expected tickets; a real card is planned as part
of a future scheduling feature.

**Weak spots.**

- **Thresholds are fixed guesses** (read): 3 tickets per hotel, half capacity,
  7 days for refunds, 1.5 times for agencies. None is configurable yet.
- **Hotels only** (read). Repeat problems with one supplier across hotels are
  not detected.
- **"Last 24 hours", not "overnight"** (read). There is no shift calendar to
  say when the night shift started.

### Keyboard shortcuts

**What it does.** `?` opens a list of the keys that work on the current page.
Anywhere: Cmd+K (Ctrl+K) jumps to a case and `/` puts the cursor in search. In a
queue, `j` and `k` move to the next and previous ticket (the right-hand pane
follows) and `o` or Enter opens it on its own page. On a ticket, staff press
`r` to reply to the agency, `n` for an internal note, `s` for supplier threads
and `e` to open the escalate form. Cmd+Enter (Ctrl+Enter) sends from a reply,
note or escalate box, and Esc leaves the box.

**How it works.** `frontend/src/app/shortcuts.tsx`. Each component registers its
keys with a label through `useShortcuts`, and one window listener runs them.
The `?` list is built from what is registered, so it shows only keys that work
right now. Plain keys are skipped while the cursor is in a field, while Cmd,
Ctrl or Alt is held, or while a dialog is open, and Enter on a link or button
keeps its normal meaning. A handled key is not passed on, so `e` doesn't also
type an "e" into the reason box it opens. `j`/`k` replace the URL instead of
adding history, so Back still leaves the queue.

Two choices were made on purpose: there is no key for "assign to me", because a
stray keypress would change who owns a ticket, and `e` only opens the form.

**Weak spots.**

- **No automated tests** (checked). Every key was checked by hand in a browser;
  nothing stops a later change from breaking one. Vitest would fix this but is a
  new dependency.
- **Switching tabs drops an unsent draft** (read; was already so). Pressing `n`
  while a reply is half written loses the reply, because each tab's box starts
  empty.
- **Keyboard layouts** (read). Keys are matched by the character they produce,
  so `/` and `?` follow the user's layout; on some layouts they need AltGr and
  then don't fire.

---

## 16. Tests, tooling and running it

**What exists.** 458 backend tests and one browser test:

- Unit tests for the rules: deadline maths, routing score, intent model, email
  parsing, promises, health scores and more.
- Database tests, which use their own database (`opsdesk_test`, created and seeded on
  first run by `tests/conftest.py`), so they never touch the data you use. They skip
  themselves when Postgres is down.
- `test_journeys.py` (64 tests), which drives the demo journeys over HTTP against a
  running, freshly seeded app. It is skipped unless `OPSDESK_TEST_API` is set.
- `frontend/e2e/five-minute-run.spec.ts`, which plays the 5-minute demo in a real
  browser (Playwright).
- ruff and mypy on the backend, oxlint and the TypeScript compiler on the frontend.

CI (`.github/workflows/ci.yml`) runs all of it on every pull request and every push to
`master`; the journeys and the browser run use the real Docker Compose stack.

**Weak spots.**

- **The journey tests write to whatever API they are pointed at** (seen), and need it
  freshly seeded.
- **The webhook journey only passes on port 8000** (seen). The demo's test receiver is
  addressed at `127.0.0.1:8000`, inside the container.
- **The test database keeps its rows between runs** (read). It grows slowly; drop
  `opsdesk_test` to start clean.
- **Two test runs can't start at the same moment** (seen). Setting up the database role
  at once fails with "tuple concurrently updated"; start them a few seconds apart.
- **Most commands in the README are for Windows** (read). The demo reset also has a
  `.sh` version.

---

## 17. What the deck shows that the code doesn't do yet

Checked against deck v18 (`OpsDesk_Solution_v18.pptx`). Slide 4 keeps the two apart: "runs today" and
"at scale". Everything under "runs today" exists; these are the "at scale" items.

| Deck says, at scale (slide 4) | Code today |
|---|---|
| Single sign-on, TBO identity provider | Demo accounts with a password and signed tokens (section 3) |
| Kubernetes, OpenTelemetry, Grafana | Docker Compose, a health check and the System status card |
| Retrained model, if it scores better | Agent corrections are saved; there is no test set and no retraining (section 11) |
| Kafka | Live updates use Postgres NOTIFY; emails and webhooks have outbox tables |
| ClickHouse | Insights and exports read Postgres |
| Object storage for the archive | The archive job writes to a Docker volume |

Say these plainly if asked; the slides and notes already do for most:

- **Mocked in the demo:** the TBO Booking API, room inventory, agent availability and
  email to suppliers (slides 4 and 6).
- **Guest names are not masked** before AI calls (slide 5); emails, phone and passport
  numbers are.
- **Two kinds of theme.** Slide 4 says "recurring phrases", which is how Emerging themes
  works. The main Insights themes are the 8 fixed intents (section 11).
- **Demo figures are synthetic** (slides 6 to 10). They come from the 50,000-ticket
  history, so they show how a feature works, not a finding.

---

## 18. Ranked improvements

Ranked by how much they matter to a real pilot, most important first.

### Must fix before a pilot (correctness and safety)

| # | What | Why | Size |
|---|---|---|---|
| 1 | ~~Pipeline retry~~ **Done:** the setup monitor finishes tickets whose setup failed | Half-done tickets could sit unseen (section 5) | Medium |
| 2 | ~~CSV formula escaping~~ **Done:** cells starting with `= + - @`, tab or CR get a leading apostrophe | A ticket title could run a formula on a lead's computer (section 12) | Small |
| 3 | Safer email sender matching: public mail domains match exact contacts only (**done**); SPF and DKIM checks (open) | A faked From address can post into an agency's tickets (section 10) | Small to medium |
| 4 | Correct incremental sync | Sync can silently miss rows (section 12) | Medium |
| 5 | `demo_mode` off by default (**done**), no owner password in the API (open) | A compromised API would have the database owner account (section 4) | Small |
| 6 | ~~Separate test database~~ **Done** (`opsdesk_test`) | Tests used to pollute the demo data (section 16) | Small |

### Makes the core idea real (product)

| # | What | Why | Size |
|---|---|---|---|
| 7 | A `cases` table with one owner and one deadline | "One case, not three tickets" is the pitch (section 6) | Large |
| 8 | Link only to open or recent cases | Stops merging unrelated problems (section 6) | Small |
| 9 | Intent test set, then retraining from corrections | Today's accuracy is unknown (section 11) | Medium |
| 10 | At-risk notifications: the bell (**done**); email or chat (open) | A closed tab warns nobody (section 7) | Medium |
| 11 | ~~Clock pause in Pending~~ **Done**, with holidays and limits for supplier and team waits | Agents were blamed for agency delays (section 7) | Small |
| 12 | Semantic link suggestions with pgvector | Better than same-intent guesses (section 6) | Medium |

### Engineering basics

| # | What | Size |
|---|---|---|
| 13 | ~~CI running tests and type checks on every pull request~~ **Done** (`.github/workflows/ci.yml`) | Small |
| 14 | Alembic migrations run as a separate step | Medium |
| 15 | A browser run of the demo in CI (**done**); generated frontend types and component tests (open) | Medium |
| 16 | Security headers and a login limit (**done**); cookie sessions and token revocation (open) | Medium |

### Later, at scale

| # | What |
|---|---|
| 17 | Targeted live events instead of everyone refetching |
| 18 | Routing locks per region; priority-weighted load |
| 19 | Archiving job (**done**); object storage and table partitioning by month (open) |
| 20 | Emerging themes from recurring phrases (**done**); clustering by meaning (open) |

---

## 19. The first review round (6 Dec, branch `fix/review-round-1`)

| Commit | Change |
|---|---|
| `fix: keep Insights working when a ticket has no intent guess` | Insights no longer crashes on tickets created while classification was paused. Each page has an error boundary, so a crash shows a message instead of a blank screen |
| `fix: take travel dates from the booking and cap agency priority at P2` | Booking dates always win. Agency-typed dates are noted on the timeline and must include a time zone. Agencies pick P2 to P4, and a ticket within 24 hours of check-in or LCD becomes P1 automatically |
| `fix: lock staff rows before routing so agents cannot go over capacity` | Routing and EM selection lock staff rows before counting load |
| `fix: show the agency priority hint under the form row` | Layout fix on the new-ticket form |

One thing worth knowing from the second fix: the first version wrote an
internal timeline note from the agency's session, and Postgres refused it with
"new row violates row-level security policy". The isolation in section 4 works.
The notes about travel dates are now visible to the agency, which is fine
because they describe the agency's own ticket.
