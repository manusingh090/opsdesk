# OpsDesk

**Context-first operations ticketing for TBO's B2B travel desk.** Team Cache Me, TBO Hackathon 2026 (Zendesk problem statement).

Travel agencies write to TBO's support desk about refunds, unconfirmed bookings and guests refused at check-in. In a normal ticketing tool, three messages about one refund become three tickets with three owners, and nobody remembers what was promised. **OpsDesk turns them into one case**, gives it to the right person with a visible reason, sets the deadline from the guest's travel dates, and shows the desk what keeps going wrong.

![A case in OpsDesk: the case history, the playbook, the money at stake and the travel clock](docs/images/ticket.png)

*The agent's screen for case #1002. Every name and figure in the demo is synthetic.*

**Judging? Start with the [one-page summary](docs/JUDGES.md).**

## Contents

1. [The problem and the idea](#the-problem-and-the-idea)
2. [Run it](#run-it)
3. [Take a tour](#take-a-tour)
4. [Who uses it, and which screens they get](#who-uses-it-and-which-screens-they-get)
5. [What it can do](#what-it-can-do)
6. [How it works](#how-it-works)
7. [Settings and optional services](#settings-and-optional-services)
8. [Using the API](#using-the-api)
9. [Develop and test](#develop-and-test)
10. [Security](#security)
11. [Assumptions and limits](#assumptions-and-limits)
12. [Troubleshooting](#troubleshooting)
13. [Further reading](#further-reading)

## The problem and the idea

The brief lists six gaps in how the desk works today. OpsDesk answers each one:

| Gap | Today | With OpsDesk |
|---|---|---|
| **P1 Context** | Every contact is a new ticket | Tickets on the same booking link into one case, with a history of what was promised, what is late and how the agency rated us |
| **P2 Routing** | Rigid rules, no reason given | A visible score picks the owner: region, priority skill, load, and who already owns the booking |
| **P3 Side conversations** | Supplier threads break when a ticket moves | Supplier and hotel threads belong to the case and keep their recipients through every transfer |
| **P4 Escalation** | One fixed timer per priority | The deadline follows the guest's check-in and the last cancellation date, and breaches escalate themselves |
| **P5 Insights** | Patterns stay buried in tickets | Weekly themes, rising and emerging problems, and a health score for each agency |
| **P6 Data** | Exports are capped | Every row streams out as CSV or NDJSON, and each agency sees only its own |

Some words you will meet:

| Term | Meaning |
|---|---|
| **TBOH** | TBO's booking reference, such as `4471882` |
| **LCD** | Last cancellation date: after it, cancelling costs money |
| **Case** | All the linked tickets about one booking |
| **Travel clock** | The deadline OpsDesk works out for a ticket |
| **EM** | Escalation Manager, who takes over tickets that are going wrong |
| **P1 to P4** | Ticket priority, P1 being the most urgent. In the tables about the brief, P1 to P6 are its six gaps |

## Run it

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) running, and git. Nothing else is needed: the app, its database and the demo data all run in containers.

### 1. Get the code

```powershell
git clone https://github.com/manusingh090/opsdesk.git
```

```powershell
cd opsdesk
```

### 2. Create your settings file

This copies `.env.example` to `.env` and replaces each `change-me` value with a random secret. It leaves an existing `.env` alone.

Windows (PowerShell):

```powershell
if (Test-Path .env) { "Keeping your existing .env" } else { Get-Content .env.example | ForEach-Object { if ($_ -match '^(\w+)=change-me') { $Matches[1] + '=' + [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N') } else { $_ } } | Set-Content .env -Encoding ascii }
```

macOS or Linux:

```sh
[ -f .env ] && echo "Keeping your existing .env" || while IFS= read -r line; do case "$line" in *=change-me*) echo "${line%%=*}=$(openssl rand -hex 32)";; *) printf '%s\n' "$line";; esac; done < .env.example > .env
```

### 3. Start it

```powershell
docker compose up -d --build
```

The first build downloads its images and packages, so it takes a few minutes. On first start the database sets itself up and loads a small demo: 4 agencies, their staff, 30 bookings and 11 tickets.

### 4. Load the full demo

This **wipes the database** and loads fresh demo data plus 50,000 past tickets, so the reports have something to show. It then checks each moment of the demo script and ends with "Ready for the demo". Allow about two minutes.

```powershell
.\scripts\demo-reset.ps1
```

On macOS or Linux, run `./scripts/demo-reset.sh`.

### 5. Open it

| Address | What it is |
|---|---|
| http://localhost:8080 | The app |
| http://localhost:8000/docs | Interactive API documentation |
| http://localhost:8080/api/health | A quick check that the API and database answer |

On the sign-in page, click an account to fill in its email, then type the password: `opsdesk-demo`, unless you changed `OPSDESK_DEMO_PASSWORD`.

| Role | Email | Who |
|---|---|---|
| Agency | `ops@skyline.demo` | Skyline Travels, Dubai |
| Agency | `desk@globetrek.demo` | Globetrek Holidays, Mumbai |
| Agency | `help@northwind.demo` | Northwind Journeys, London |
| Agency | `team@lotus.demo` | Lotus Trails, Singapore |
| Agent | `agent07@opsdesk.demo` | Aisha Khan, Middle East |
| Agent | `agent22@opsdesk.demo` | Priya Nair, Middle East and India |
| Agent | `agent03@opsdesk.demo` | Rohan Mehta, India |
| Agent | `agent11@opsdesk.demo` | Clara Jensen, Europe |
| Agent | `agent15@opsdesk.demo` | Wei Lim, Asia Pacific |
| Agent | `agent19@opsdesk.demo` | Omar Farouk, marked unavailable so routing skips him |
| Escalation Manager | `em.dubai@opsdesk.demo` | Layla Haddad, Middle East |
| Escalation Manager | `em.global@opsdesk.demo` | Daniel Ortiz, all other regions |
| Ops lead | `lead@opsdesk.demo` | Sara Kapoor |

### Everyday commands

| To do this | Run |
|---|---|
| Stop the app and keep its data | `docker compose stop` |
| Start it again | `docker compose up -d` |
| Update after pulling new code | `docker compose up -d --build` |
| See what the API is doing | `docker compose logs -f api` |
| Check the demo without reloading it | `docker compose exec api python -m app.demo check` |
| Go back to the small demo, without past tickets | `docker compose exec api python -m app.db.seed --reset` |
| Remove everything, **including the data** | `docker compose down -v` |

Demo times are relative to when the data was loaded. If deadlines all look overdue, load the demo again.

## Take a tour

This takes about ten minutes and shows the main ideas. Each browser tab keeps its own sign-in, so open one tab per person. Load the full demo first.

1. **One case, not three tickets.** As **Skyline** (`ops@skyline.demo`), choose **New ticket** and enter booking `4471882`. The hotel and dates fill themselves in. Describe a missing refund and send it. It becomes P1, because check-in is tomorrow.
2. **The agent already knows the story.** As **Aisha** (`agent07`), open that ticket from **My queue**. The **Case history** card shows three contacts over four days, our broken "within 48 hours" promise, the late refund and the poor rating, then says what the next reply must do.
3. **"Any update?" is answered at once.** As Skyline, open ticket **#1002** and write *Any update on our refund please?* OpsDesk replies with the real status, and Aisha still owes a proper reply.
4. **Routing explains itself.** As **Sara, the lead** (`lead`), open **Triage**, then *Guest refused check-in*. Choose **See every agent's score** to see who is eligible and why, then **Auto-route**.
5. **Supplier threads survive a transfer.** As Aisha, open *Booking still on request* (`4472610`) and its **Supplier and hotel** tab. Transfer the ticket to Priya: the conversation keeps its recipients.
6. **The clock follows the guest.** As **Rohan** (`agent03`), open **SLA at risk**, then *Hotel cannot find booking* (`5520417`). It is due two hours before check-in, not a fixed number of hours after it arrived. Choose **Escalate to EM**.
7. **Trouble is spotted early.** Open **Arrival radar** to see tonight's risky arrivals, already being checked with their hotels.
8. **The lead sees the pattern.** As Sara, open **Insights** for rising themes, **Accounts** for agency health, and **Pilot gate** for what missed deadlines cost.

![Arrival radar: guests arriving in the next 24 hours, ranked by risk, with the reasons](docs/images/arrival-radar.png)

For a presentation, follow the [demo script](docs/DEMO_SCRIPT.md), which has 5-minute, 8-minute and full versions.

## Who uses it, and which screens they get

| Role | What they do | Main screens |
|---|---|---|
| **Agency** | Raises tickets, follows bookings and refunds, rates the answer | Our tickets, New ticket, Track a booking, Export, Developers (API keys and webhooks) |
| **Agent** | Works tickets, talks to suppliers, hands over at the end of a shift | My queue, Focus mode, Triage, SLA at risk, Urgency board, Arrival radar, Disruptions, Promises, Shift handover, Suppliers, Playbooks |
| **Escalation Manager** | Takes over escalated tickets and runs disruptions | Briefing, Escalations, SLA at risk, All open, Urgency board, Disruptions, Arrival radar, and the lead's reports and settings screens |
| **Ops lead** | Runs the desk and tunes it | Briefing, all the queues, Insights, Pilot gate, Accounts, Satisfaction, Suppliers, Routing, SLA calendar, Automations, Templates, Playbooks, Team and Data export |

Suppliers, hotels and travellers need no account. They get signed links that expire: a supplier can answer a question, a hotel can reconfirm a booking, a traveller can follow a refund, and an agency that wrote by email can rate the answer.

Press `?` on any page for its keyboard shortcuts, or Ctrl+K (Cmd+K) to jump to a case.

## What it can do

### The core, from the brief

- **Link** tickets on the same booking automatically, and suggest links by agency and topic for a person to confirm.
- **Route** new tickets with a score anyone can inspect. A lead can change the weights and preview the effect before saving.
- **Set deadlines** from travel dates, warn when a ticket is at risk, and escalate breaches without waiting for a person.
- **Talk to suppliers and hotels** in side conversations that agencies never see.
- **Take tickets in** through the portal, by email, or through the partner API.
- **Report** on themes, and **export** everything.

### Beyond the brief: 27 more features

| | Feature | In one line |
|---|---|---|
| | **Spot trouble early** | |
| 1 | Proactive cases | Opens a case before the agency writes, when a booking is unconfirmed near check-in or a supplier cancels |
| 2 | Arrival radar | Ranks every arrival in the next 24 hours by risk, and asks hotels to reconfirm |
| 3 | Group bookings | Treats a wedding or conference block as one case, with every room's status |
| 4 | Money at stake | Shows what each problem puts at risk, in rupees |
| 5 | Disruption mode | Groups tickets about one hotel or supplier into an incident with one owner and shared updates |
| 6 | Plan B rebooking | Finds the three best equivalent rooms nearby, holds one and rebooks the guest |
| | **Nobody left waiting** | |
| 7 | Instant answers | Answers "any update?" at once with the case's real status |
| 8 | Resolution time | Tells agencies how long cases like theirs usually take |
| 9 | Self-service tracker | Lets agencies check a booking or refund without a ticket |
| 10 | Promise ledger | Tracks every "within 48 hours" we write, and warns before it is broken |
| 11 | Supplier portal | Lets suppliers answer from a link, with no account |
| 12 | Supplier escalation ladder | Brings in a supplier's next contact when the first stays silent |
| | **A fair clock and a smooth shift** | |
| 13 | Agency tiers | Gives Platinum and Gold agencies shorter deadlines |
| 14 | SLA pause and holidays | Stops the clock while the agency owes an answer, and skips holidays for routine tickets |
| 15 | Waits with a limit | Pauses only briefly for a supplier or another team, so a wait can't hide a late case |
| 16 | Shift handover | Writes up each open ticket's next step and reassigns them together |
| 17 | Staffing forecast | Predicts tickets per hour in each region and names the shortfalls |
| 18 | Resolution playbooks | Gives each kind of problem a checklist, and flags skipped steps |
| | **Reach every agency, learn from every ticket** | |
| 19 | Multilingual desk | Detects 12 languages and prefers an agent who speaks the one used; translates when AI is on |
| 20 | Partner API and webhooks | Lets an agency's own system raise and follow tickets |
| 21 | Agency health | Scores each account, with the reasons, and warns who is likely to leave |
| 22 | Satisfaction and effort | Asks three quick questions after each case; "not solved" reopens it |
| 23 | Supplier scorecard | Compares suppliers and hotels on failures, delays and reply times |
| 24 | Emerging themes | Finds new problems that fit no existing theme |
| 25 | Learned replies | Suggests templates from replies that agencies rated well |
| | **What it costs** | |
| 26 | Cost meter | Compares running costs with Zendesk's list price |
| 27 | Cost of misses | Puts a rupee figure on missed deadlines and broken promises |

![Agency health: each agency scored, with its trend and the reasons](docs/images/agency-health.png)

Everyday tools are there too: live updates, alerts, reminders, @mentions, reply templates, similar past tickets, ticket merging, an urgency board, a morning briefing and phone layouts. **[docs/FEATURES.md](docs/FEATURES.md) gives the exact rules behind every feature.**

## How it works

![OpsDesk system sketch: users, the React app, the FastAPI container, Postgres and OpenRouter](docs/system-sketch.svg)

Docker Compose runs three containers:

| Container | Built with | Job |
|---|---|---|
| `web` | React, TypeScript, Vite, nginx | Serves the screens and passes `/api` calls to the API |
| `api` | Python, FastAPI, SQLAlchemy | Holds all the rules, and runs the background jobs |
| `db` | Postgres 16 with pgvector | Stores everything, and enforces which agency sees what |

There is no separate cache, queue or worker. That keeps the project easy to run, and Postgres is enough at this size.

### What happens to a new ticket

```mermaid
flowchart TD
    A[Portal, email or partner API] --> B[Save the ticket]
    B --> C[Link it to other tickets on the booking]
    C --> D[Set the deadline from the travel clock]
    D --> E[Score the agents and pick an owner]
    E --> F[Read it: topic, urgency, language]
    F --> G[Agent works the case]
    G --> H{Deadline missed?}
    H -- No --> I[Resolved, then rated by the agency]
    H -- Yes --> J[Escalation Manager takes over]
    J --> I
    I --> K[Insights, agency health and export]
```

The ticket is saved first, on its own. If a later step fails, the agency still has its ticket, and a background job finishes the setup within about two minutes. Each step writes what it did, and why, on the ticket's timeline.

### The travel clock

```
deadline = the earliest of:
    created + target for the priority
    check-in − 2 hours
    last cancellation date − 2 hours
```

| Priority | Silver | Gold | Platinum |
|---|---|---|---|
| P1 | 4 h | 3 h | 2 h |
| P2 | 8 h | 6 h | 4 h |
| P3 | 24 h | 18 h | 12 h |
| P4 | 72 h | 54 h | 36 h |

- Agencies choose P2 to P4. A ticket within 24 hours of check-in or the LCD becomes P1 by itself.
- A ticket is **at risk** when 70% of its time is used or less than 2 hours are left. Past the deadline it is **breached**, and goes to the Escalation Manager with the fewest escalated tickets in that region.
- Waiting on the agency pauses the priority target. Waiting on a supplier or another team pauses it for at most 1 hour (P2), 4 hours (P3) or 8 hours (P4), and never for P1. Check-in and the LCD never pause.

### Routing

Agents who are unavailable, off shift or full are left out. Each of the others gets a score:

```
score = 0.35 × covers the region
      + 0.25 × cleared for the priority
      + 0.25 × free capacity
      + 0.15 × already owns a linked ticket
```

Two rules come before the score. An agent who already owns an open ticket on the booking keeps it, and a ticket in another language goes to someone who speaks it, when one is free. The full breakdown is saved on the ticket.

### Topics and insights

A small classifier sorts each ticket into one of eight topics: refund delay, cancellation, amendment, confirmation pending, payment, special request, rate mismatch, or hotel can't find booking. It trains in about a second when the API starts. Below 45% confidence it asks a person instead of guessing. Insights groups tickets by topic, and marks one as rising at 20 or more tickets and 25% growth.

### Background jobs

These run inside the API. **Automations** shows when each last ran.

| Job | How often |
|---|---|
| Webhooks | 5 seconds |
| Email outbox | 10 seconds |
| SLA monitor, reminders, mailbox reader (if set up) | 30 seconds |
| Unfinished ticket setup and reading, proactive cases, promises, surveys, supplier ladder, translation, similar tickets | 1 minute |
| Arrival radar | 2 minutes |
| Archive of cases closed over a year ago | 6 hours |

### Staying in control

A lead can pause any of 14 automations from the **Automations** page, giving a reason. Work then waits for a person, and the change is logged. AI is optional: when it is off, a built-in classifier and fixed rules do the reading, and every screen still works.

### Where things are

```
backend/app/
  main.py        starts the API: database setup, demo data, background jobs
  workers.py     the background jobs
  config.py      every setting, read from .env
  api/routes/    the endpoints, one file per area
  db/            tables, access rules, demo data
  tickets/       linking, routing, travel clock, escalation, and most features
  mail/          reading and sending email
  ai/            the classifier, AI calls, masking, drafts, translation
  reports/       insights, pilot gate, costs, agency health, suppliers
  platform/      kill switches, live updates, alerts, partner API, archive
backend/tests/   the backend tests
frontend/src/
  pages/         one file per screen
  components/    shared pieces
  api/           calls to the API
frontend/e2e/    the 5-minute demo as a browser test
scripts/         the demo reset
docs/            the documents listed under Further reading
```

The best place to start reading is `backend/app/tickets/pipeline.py`, which runs the steps in the diagram. The [system guide](docs/SYSTEM_GUIDE.md) then explains each part, with its weak spots.

## Settings and optional services

All settings live in `.env`, and `.env.example` explains each one. After a change, run `docker compose up -d` again.

| Setting | What it does | Default in `.env.example` |
|---|---|---|
| `OPSDESK_DB_ADMIN_PASSWORD`, `OPSDESK_DB_APP_PASSWORD` | Database passwords for setup and for the running app | Set your own |
| `OPSDESK_JWT_SECRET` | Signs sessions and public links; at least 32 characters | Set your own |
| `OPSDESK_DEMO_PASSWORD` | Password for every demo account; reload the demo after changing it | `opsdesk-demo` |
| `OPSDESK_DEMO_MODE` | Lists the demo accounts at sign-in and turns on demo tools | `true` |
| `OPSDESK_PUBLIC_BASE_URL` | The address used in links that are emailed | `http://localhost:8080` |
| `OPSDESK_SEED_HISTORY_TICKETS` | Past tickets to load when the database is empty | `0` |
| `OPSDESK_LLM_API_KEY`, `OPSDESK_LLM_MODEL` | Turns on AI through OpenRouter | Empty (off) |
| `OPSDESK_LLM_DAILY_BUDGET_USD` | Stops AI calls for the day at this spend | `2` |
| `OPSDESK_IMAP_*` | Reads a real support mailbox | Empty (off) |
| `OPSDESK_SMTP_*`, `OPSDESK_MAIL_SEND_MODE` | Emails replies to agencies: `off`, `redirect` (all to one test address) or `live` | `off` |
| `OPSDESK_INBOUND_SECRET` | Protects the webhook that an email provider calls | Set your own |

**Turning on AI** adds translation, reply drafts, summaries, closer reading of tickets, and matching past cases by meaning. [docs/HOSTING.md](docs/HOSTING.md) shows how, and how to share OpsDesk through a public link. **Before you share a link, read its checklist**: the demo password above is public.

## Using the API

Everything the screens do goes through the API. Try it at http://localhost:8000/docs.

An agency makes a key on its **Developers** page. The key is shown once, sees only that agency's tickets, and allows 120 requests a minute. To raise a ticket:

```powershell
$headers = @{ Authorization = "Bearer <your key>" }
$ticket = @{ title = "Refund not received"; description = "Cancelled last week, nothing credited yet."; tboh = "4471882"; priority = "P3" } | ConvertTo-Json
Invoke-RestMethod http://localhost:8080/api/tickets -Method Post -Headers $headers -ContentType "application/json" -Body $ticket
```

To list that agency's tickets:

```powershell
Invoke-RestMethod http://localhost:8080/api/tickets -Headers @{ Authorization = "Bearer <your key>" }
```

- **Safe retries:** send an `Idempotency-Key` header, and a repeated request creates one ticket, not two.
- **Webhooks:** OpsDesk can call your system on `ticket.created`, `ticket.status_changed`, `ticket.replied` and `ticket.updated`. Each call is signed in `X-OpsDesk-Signature`.
- **Exports:** `POST /api/exports` returns a download link that lasts 2 minutes. Pass `updated_since` to fetch only what changed.

## Develop and test

You need Python 3.12 with [uv](https://docs.astral.sh/uv/), Node 22, and a `.env` file from [Run it](#2-create-your-settings-file). The commands are for PowerShell.

Start the database, and stop the containers that would use the same ports:

```powershell
docker compose stop api web; docker compose up -d db
```

Start the API from the project folder:

```powershell
cd backend; uv venv --python 3.12 .venv; $env:UV_LINK_MODE="copy"; uv pip install --python .venv -r requirements-dev.txt; .venv\Scripts\python -m uvicorn app.main:app --reload --port 8000
```

Start the web app from the project folder, in a second terminal, then open http://localhost:5173:

```powershell
cd frontend; npm install; npm run dev
```

### Checks

| Check | Folder | Command |
|---|---|---|
| Backend tests | `backend` | `.venv\Scripts\python -m pytest -q tests` |
| Backend lint | `backend` | `.venv\Scripts\python -m ruff check app tests` |
| Backend types | `backend` | `.venv\Scripts\python -m mypy app` |
| Frontend lint | `frontend` | `npm run lint` |
| Frontend types and build | `frontend` | `npm run build` |

There are 458 backend tests. They use their own database, `opsdesk_test`, so they never touch your data. The 64 journey tests are skipped unless `OPSDESK_TEST_API` points at a running app with fresh demo data; they write to that app's database.

GitHub Actions runs all of this on every pull request and every push to `master`. It also starts the whole app with Docker Compose, runs the journey tests against it, and plays the 5-minute demo in a real browser.

## Security

- **Agencies are kept apart by the database.** The API connects as a limited user, and Postgres row-level security decides which rows each agency can read, so a bug in the app can't show one agency another's tickets.
- **Internal work stays internal.** Agencies never see internal notes, supplier conversations or routing reasons.
- **Sign-in** uses hashed passwords and slows down repeated wrong guesses.
- **Public links** are signed and expire. API keys are stored only as hashes.
- **AI calls are limited.** Email addresses, phone numbers and passport numbers are masked first; **guest names are not**. Calls stop at a daily spending cap, and drafts are never sent without a person.
- **Secrets** stay in `.env`, which git ignores. The database and API ports accept connections from your machine only.

[docs/FEATURES.md](docs/FEATURES.md#security) has the full list, including what is still open.

## Assumptions and limits

This was built in a 48-hour hackathon. What to know before relying on it:

- **Mocked:** the TBO Booking API, hotel room availability, agent shifts and the product backlog.
- **Synthetic:** the 50,000 past tickets. Reports on them show how a feature works, not a real finding.
- **Suppliers are not emailed.** Their messages are recorded, and agents share the reply link themselves.
- **Demo sign-in only.** Production would use TBO's identity provider.
- **Placeholder baseline:** the 21% Zendesk breach rate on the Pilot page is not measured yet.

Some simple choices were made on purpose:

| Choice | Why, and what would change |
|---|---|
| Postgres only, no cache or queue | Fewer parts to run, and enough at demo scale |
| Postgres NOTIFY for live updates | At scale, the same events would go through an outbox to Kafka |
| Links suggested by agency and topic, not by meaning | Rules are easy to explain; meaning is used to find similar past tickets |
| Fixed themes, plus emerging ones from recurring phrases | Fixed themes compare week to week. Adding one needs labelled examples and a retrained classifier |
| Agents' topic corrections are saved, not learned from yet | Retraining needs real tickets and a test set to prove it helps |

The [system guide](docs/SYSTEM_GUIDE.md) ranks what to fix before a pilot.

## Troubleshooting

| What you see | What to do |
|---|---|
| `failed to connect to the docker API` | Start Docker Desktop and wait until it says it is running |
| `copy .env.example to .env and set it` | Create the settings file: [step 2](#2-create-your-settings-file) |
| `port is already allocated` | Another program uses 8080, 8000 or 55432. Stop it, or change the first number of that port in `docker-compose.yml` |
| The page opens but sign-in fails right after starting | The API may still be loading. Wait until http://localhost:8080/api/health answers |
| The API stops at once | Run `docker compose logs api`. A common cause is an `OPSDESK_JWT_SECRET` under 32 characters |
| `password authentication failed for user "postgres"` | The database keeps the password it was created with. Restore the old one in `.env`, or erase the data with `docker compose down -v` and start again |
| The demo password is refused | Changing it in `.env` affects new data only. Restart, then load the demo again |
| `running scripts is disabled on this system` | Run `docker compose exec api python -m app.demo reset`, which does the same as the script |
| AI buttons are greyed out | That is normal without an AI key. To check a key, run `docker compose exec api python -m app.demo ai` |
| Insights and Export look nearly empty | Load the full demo: [step 4](#4-load-the-full-demo) |

## Further reading

| Document | Read it for |
|---|---|
| [One page for judges](docs/JUDGES.md) | The project in two minutes |
| [Demo script](docs/DEMO_SCRIPT.md) | Presenting it, step by step |
| [Pitch deck](docs/OpsDesk_Solution_v18.pptx) | The case for it, in 11 slides with speaker notes |
| [Features, assumptions and security](docs/FEATURES.md) | The exact rules behind every feature |
| [System guide](docs/SYSTEM_GUIDE.md) | How each part works inside, its weak spots and next steps |
| [Hosting](docs/HOSTING.md) | Turning on AI and sharing a public link |

## Licences

Every dependency allows commercial use: MIT, BSD, Apache-2.0 or the PostgreSQL licence, plus psycopg (LGPL-3.0). The bundled fonts (Source Sans 3, Source Serif 4 and Kalam) use the SIL Open Font License 1.1.
