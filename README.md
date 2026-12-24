# OpsDesk

**Context-first operations ticketing for TBO's B2B travel desk.** Team Cache Me, TBO Hackathon 2026 (Zendesk problem statement).

Three contacts about one refund should be one case, not three tickets. OpsDesk links tickets by agency, booking reference (TBOH) and intent; routes them with a visible reason; sets deadlines from the guest's check-in and the last cancellation date (LCD); and makes escalation to an Escalation Manager a first-class action.

**Judging? Start with [docs/JUDGES.md](docs/JUDGES.md)**: the problem, what's different and how to see it in 5 minutes, on one page.

## Quick start

Needs Docker Desktop. Copy the settings file, then replace every `change-me` value in `.env`:

```powershell
Copy-Item .env.example .env
```

```powershell
docker compose up -d --build
```

Load the demo (about two minutes). This **wipes the database** and reseeds it with fresh timestamps and 50,000 past tickets, then checks every moment of the demo script:

```powershell
.\scripts\demo-reset.ps1
```

On macOS or Linux, use `cp` and `./scripts/demo-reset.sh`. Then open http://localhost:8080. The API docs are at http://localhost:8000/docs.

Every screen works without an AI key. To turn on translation, reply drafts and summaries, or to share a public link, see [docs/HOSTING.md](docs/HOSTING.md).

## Demo accounts

The password is `opsdesk-demo` (`OPSDESK_DEMO_PASSWORD` in `.env`). The login page lists every account; these are the main ones:

| Role | Email | Who |
|---|---|---|
| Agency | `ops@skyline.demo` | Skyline Travels, Dubai |
| Agency | `desk@globetrek.demo` | Globetrek Holidays, Mumbai |
| Ops agent | `agent07@opsdesk.demo` | Aisha Khan, Middle East |
| Ops agent | `agent03@opsdesk.demo` | Rohan Mehta, India |
| Escalation Manager | `em.global@opsdesk.demo` | Daniel Ortiz |
| Ops lead | `lead@opsdesk.demo` | Sara Kapoor |

## What it does

| The brief | OpsDesk |
|---|---|
| **P1 Context** | Tickets on the same booking link into one case, with a history of what was promised, what is late and how the agency rated us |
| **P2 Routing** | A visible score picks the owner: region, priority skill, load, and who already owns the booking |
| **P3 Side conversations** | Supplier and hotel threads stay with the case through every transfer; suppliers answer from a no-login link |
| **P4 Escalation** | Deadlines follow check-in and the LCD, and breaches escalate themselves |
| **P5 Insights** | Weekly themes, rising and emerging problems, and a health score for each agency |
| **P6 Data** | Uncapped export and sync, with agencies kept apart by Postgres row-level security |

There are 27 more features beyond the brief, including proactive cases, an arrival radar, Plan B rebooking and instant answers to "any update?". [docs/FEATURES.md](docs/FEATURES.md) describes every one, with the full assumptions and security notes.

## Architecture

![OpsDesk system sketch: users, the React app, the FastAPI container, Postgres and OpenRouter](docs/system-sketch.svg)

React and TypeScript, FastAPI, and Postgres 16 with pgvector, run by Docker Compose. Background jobs run inside the API process, so there is no separate worker, cache or queue. If AI is on, email addresses and phone and passport numbers are masked before any text is sent to it; guest names are not.

Some choices were made on purpose for a 48-hour build:

| Choice | Why, and what would change |
|---|---|
| Postgres only, no cache or queue | One less moving part, and enough at demo scale |
| Postgres NOTIFY for live updates | At scale, the same events would go through an outbox to Kafka |
| Links suggested by agency and intent, not by meaning | Rules are easy to explain; embeddings are used to find similar resolved tickets |
| Fixed themes, plus emerging ones found from recurring phrases | Fixed themes compare week to week. Adding one needs labelled examples and a retrained classifier |
| Agents' intent corrections are logged, not learned from yet | Retraining needs real tickets and a test set to prove it helps |

## Assumptions

- The TBO Booking API, room inventory and agent shifts are mocked, and the ticket history is synthetic.
- Sign-in uses demo accounts. Production would use TBO's identity provider.
- Messages to suppliers are recorded but not emailed. Replies to agencies are emailed once SMTP is set up.
- The Zendesk breach rate on the Pilot page (21%) is a placeholder until it is measured in the pilot.

## Development

Needs Python 3.12 with uv, and Node 22. Run the database in Docker, then the API and the web app, each in its own terminal:

```powershell
docker compose up -d db
```

```powershell
cd backend; uv venv .venv; $env:UV_LINK_MODE="copy"; uv pip install --python .venv -r requirements-dev.txt; .venv\Scripts\python -m uvicorn app.main:app --reload --port 8000
```

```powershell
cd frontend; npm install; npm run dev
```

Then open http://localhost:5173. To run the backend tests, which use their own database:

```powershell
cd backend; .venv\Scripts\python -m pytest -q tests
```

CI runs lint, type checks, all 458 backend tests, and the 5-minute demo in a real browser on every pull request and every push to `master`.

| Folder | Contents |
|---|---|
| `backend/app/` | The API: `api` (routes), `db`, `tickets`, `mail`, `ai`, `reports`, `platform` |
| `backend/tests/` | Unit, database and journey tests |
| `frontend/src/` | The React app: `pages`, `components`, `api`, `app` |
| `frontend/e2e/` | The 5-minute demo as a browser test |

## Documents

- [One page for judges](docs/JUDGES.md)
- [Demo script](docs/DEMO_SCRIPT.md): the 5-minute, 8-minute and full runs
- [Pitch deck](docs/OpsDesk_Solution_v18.pptx): 11 slides, with speaker notes
- [Features, assumptions and security](docs/FEATURES.md)
- [System guide](docs/SYSTEM_GUIDE.md): how it works inside, weak spots and next steps
- [Hosting](docs/HOSTING.md): turning on AI and sharing a public link

## Licences

Every dependency allows commercial use: MIT, BSD, Apache-2.0 or the PostgreSQL licence, plus psycopg (LGPL-3.0). The bundled fonts (Source Sans 3, Source Serif 4, Kalam) use the SIL Open Font License 1.1.
