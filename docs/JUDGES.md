# OpsDesk in one page

**Team Cache Me · TBO Hackathon 2026 · Challenge 1 (Zendesk problem statement)**

## The problem

TBO's B2B desk runs on a ticketing tool that treats every contact as a new ticket. An agency
that writes three times about one refund becomes three tickets, three agents and no memory: the
promise made in the first one is forgotten by the third, and the account quietly walks away.

## What OpsDesk does differently

| The brief's gap | What OpsDesk does |
|---|---|
| **P1 Context** | Tickets link themselves by agency and booking (TBOH) into one case. The agent sees a *case history* read from every linked ticket: what we promised, what's late, how they rated us, and what this reply must do. |
| **P2 Routing** | Every route has a visible score (region, P1 skill, free capacity, already owns the booking). Unavailable and off-shift agents are never eligible. |
| **P3 Side conversations** | Supplier and hotel threads belong to the case, so a transfer keeps them. Suppliers answer from a no-login link. |
| **P4 Escalation** | The SLA comes from the guest's check-in and the cancellation deadline, not a fixed P2 timer. Escalation to an Escalation Manager is a first-class action, and the SLA monitor escalates breaches itself. |
| **P5 Insights** | Themes are mined from the ticket text weekly, with rising and emerging themes flagged. Agency health scores each account, and the cost of misses puts a rupee figure on it. |
| **P6 Data** | Export streams every row (50,000 in seconds). Agencies are isolated by Postgres row-level security, not just app code. |

Beyond the brief there are 27 more features, including instant answers to "any update?", an
arrival radar that asks risky hotels to reconfirm, a Plan B rebooking flow and a partner API
with signed webhooks. They're on slides 6 to 10 of the deck and in the [feature list](FEATURES.md).

## See it in 5 minutes

```powershell
Copy-Item .env.example .env       # then replace every change-me value
docker compose up -d --build
.\scripts\demo-reset.ps1          # loads the demo, waits for background jobs, checks 12 demo moments
```

Open http://localhost:8080 and follow [the 5-minute run](DEMO_SCRIPT.md#the-5-minute-run). It
tells one agency's bad week: Skyline's third ticket becomes one case, their "any update?" is
answered in a second, and the lead sees Skyline at risk and what it costs. Demo accounts are
listed on the sign-in page.

## How we know it works

- **458 backend tests** (unit, Postgres and HTTP journeys) and **the 5-minute run in a real
  browser** (Playwright), on every push in CI against the real Docker Compose stack.
- **Lint and types:** ruff and mypy on the backend, oxlint and TypeScript on the frontend.
- **Security:** row-level security per agency, signed and expiring public links, limits on
  wrong passwords, a strict content security policy, and a dependency audit with no known issues.
- **Accessibility:** WCAG AA contrast on every page, a visible keyboard focus ring, labelled
  controls, and 44 px touch targets on phones.
- **Runs without AI.** Every screen works with no AI key, and the built-in classifier reads
  emails. With a key ([HOSTING.md](HOSTING.md)), translation, drafts and summaries switch on,
  with a daily spending cap.

## Stack

FastAPI · SQLAlchemy · Postgres 16 with pgvector and row-level security · React + TypeScript +
Vite · Docker Compose. It costs about ₹13,200 a month to host, against about ₹1,70,280 for the
same nine Zendesk seats (the Pilot page shows the working).

## Where to look next

- [Pitch deck](OpsDesk_Solution_v18.pptx): 11 slides, with speaker notes
- [Demo script](DEMO_SCRIPT.md): the 5-minute run, an 8-minute cut and the full run
- [System guide](SYSTEM_GUIDE.md): how it works inside, weak spots, ranked improvements
- [Features](FEATURES.md): every feature in detail, assumptions and security
