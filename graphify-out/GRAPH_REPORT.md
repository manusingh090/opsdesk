# Graph Report - tbo  (2026-12-05)

## Corpus Check
- 45 files · ~17,764 words
- Verdict: corpus is large enough that graph structure adds value.

## Summary
- 377 nodes · 1056 edges · 14 communities
- Extraction: 89% EXTRACTED · 11% INFERRED · 0% AMBIGUOUS · INFERRED: 112 edges (avg confidence: 0.94)
- Token cost: 0 input · 0 output

## Community Hubs (Navigation)
- TicketPage.tsx
- app/auth.py
- tickets.py
- schemas.py
- seed.py
- core.py
- package.json
- linkage.py
- OpsDesk
- routing.py
- sla.py
- compilerOptions
- test_journeys.py

## God Nodes (most connected - your core abstractions)
1. `Ticket` - 36 edges
2. `Principal` - 32 edges
3. `utcnow()` - 24 edges
4. `add_event()` - 24 edges
5. `User` - 23 edges
6. `detail()` - 20 edges
7. `get_settings()` - 18 edges
8. `seed()` - 18 edges
9. `_detail()` - 16 edges
10. `TicketDetail` - 16 edges

## Surprising Connections (you probably didn't know these)
- `Principal` --uses--> `RlsContext`  [INFERRED]
  backend/app/auth.py → backend/app/db.py
- `me()` --uses--> `Principal`  [INFERRED]
  backend/app/routers/auth.py → backend/app/auth.py
- `agencies()` --uses--> `Principal`  [INFERRED]
  backend/app/routers/core.py → backend/app/auth.py
- `agents()` --uses--> `Principal`  [INFERRED]
  backend/app/routers/core.py → backend/app/auth.py
- `get_booking()` --uses--> `Principal`  [INFERRED]
  backend/app/routers/core.py → backend/app/auth.py

## Import Cycles
- None detected.

## Communities (14 total, 0 thin omitted)

### Community 0 - "TicketPage.tsx"
Cohesion: 0.09
Nodes (53): api(), ApiError, errorMessage(), tokenStore, useApi(), App(), AppRoutes(), HOME (+45 more)

### Community 1 - "app/auth.py"
Cohesion: 0.08
Nodes (43): get_db(), get_principal(), issue_token(), Session, Demo authentication (signed JWT) and role checks. Demo login is an accepted…, Session scoped to the caller by Postgres row-level security., _unb64(), verify_password() (+35 more)

### Community 2 - "tickets.py"
Cohesion: 0.16
Nodes (40): Any, Principal, require_roles(), utcnow(), Ticket, TimelineEvent, act_on_link(), add_comment() (+32 more)

### Community 3 - "schemas.py"
Cohesion: 0.12
Nodes (30): AgentPatch, AssignIn, CommentIn, CommentOut, DeescalateIn, DemoAccount, EscalateIn, EventOut (+22 more)

### Community 4 - "seed.py"
Cohesion: 0.17
Nodes (25): _b64(), hash_password(), admin_session(), Owner session (bypasses RLS). Only for schema setup and seeding., Agency, Base, Booking, Comment (+17 more)

### Community 5 - "core.py"
Cohesion: 0.14
Nodes (22): agencies(), _agent_out(), agents(), get_booking(), meta(), get, patch, post (+14 more)

### Community 6 - "package.json"
Cohesion: 0.08
Nodes (24): dependencies, react, react-dom, react-router-dom, devDependencies, @types/react, @types/react-dom, typescript (+16 more)

### Community 7 - "linkage.py"
Cohesion: 0.18
Nodes (15): Undirected edge in the case graph. Stored once per pair with a_id < b_id., TicketLink, Agency-intent taxonomy and the synthetic labelled examples the classifier…, add_link(), case_ticket_ids(), existing_partner_ids(), link_on_create(), _pair() (+7 more)

### Community 8 - "OpsDesk"
Cohesion: 0.11
Nodes (17): Journey A: one refund, three contacts (Problem 1, plus routing from Problem 2), about 90 seconds, Journey D: travel clock and escalation (Problem 4), about 90 seconds, OpsDesk demo script (Journeys A and D, about 3 minutes), Optional extras (30 seconds each), AI tools used, Architecture, Assumptions, Demo accounts (+9 more)

### Community 9 - "routing.py"
Cohesion: 0.25
Nodes (15): agent_snapshots(), AgentSnapshot, Candidate, datetime, Session, Glass-box routing (Problem 2). score = 0.35·region + 0.25·priority skill +…, Score agents for ``ticket`` and assign the best one (or leave it in triage)., route_ticket() (+7 more)

### Community 10 - "sla.py"
Cohesion: 0.23
Nodes (15): apply_deadline(), compute_due(), Deadline, _hours(), datetime, Travel clock (Problem 4): SLA deadlines driven by check-in / LCD, not only…, SlaStatus, status_at() (+7 more)

### Community 11 - "compilerOptions"
Cohesion: 0.12
Nodes (15): compilerOptions, isolatedModules, jsx, lib, module, moduleResolution, noEmit, noFallthroughCasesInSwitch (+7 more)

### Community 12 - "test_journeys.py"
Cohesion: 0.39
Nodes (6): client(), End-to-end checks of demo journeys A and D and agency isolation, over HTTP.…, test_agency_isolation(), test_internal_notes_hidden_from_agency(), test_journey_a_context_and_linkage(), test_journey_d_at_risk_then_escalate()

## Knowledge Gaps
- **60 isolated node(s):** `name`, `private`, `version`, `type`, `dev` (+55 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 117 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Ticket` connect `tickets.py` to `schemas.py`, `seed.py`, `core.py`, `linkage.py`, `routing.py`, `sla.py`?**
  _High betweenness centrality (0.048) - this node is a cross-community bridge._
- **Why does `Principal` connect `tickets.py` to `app/auth.py`, `schemas.py`, `core.py`?**
  _High betweenness centrality (0.025) - this node is a cross-community bridge._
- **Why does `User` connect `app/auth.py` to `routing.py`, `tickets.py`, `seed.py`, `core.py`?**
  _High betweenness centrality (0.020) - this node is a cross-community bridge._
- **Are the 23 inferred relationships involving `Ticket` (e.g. with `agents()` and `set_availability()`) actually correct?**
  _`Ticket` has 23 INFERRED edges - model-reasoned connections that need verification._
- **Are the 22 inferred relationships involving `Principal` (e.g. with `RlsContext` and `me()`) actually correct?**
  _`Principal` has 22 INFERRED edges - model-reasoned connections that need verification._
- **Are the 13 inferred relationships involving `User` (e.g. with `issue_token()` and `demo_accounts()`) actually correct?**
  _`User` has 13 INFERRED edges - model-reasoned connections that need verification._
- **What connects `name`, `private`, `version` to the rest of the system?**
  _60 weakly-connected nodes found - possible documentation gaps or missing edges._