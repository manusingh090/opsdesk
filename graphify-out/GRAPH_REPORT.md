# Graph Report - tbo  (2026-12-05)

## Corpus Check
- 49 files · ~22,275 words
- Verdict: corpus is large enough that graph structure adds value.

## Summary
- 456 nodes · 1346 edges · 13 communities
- Extraction: 89% EXTRACTED · 11% INFERRED · 0% AMBIGUOUS · INFERRED: 149 edges (avg confidence: 0.95)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `f85c3cae`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- TicketPage.tsx
- app/auth.py
- Ticket
- tickets.py
- seed.py
- core.py
- package.json
- OpsDesk
- score_agents
- sla.py
- compilerOptions
- test_journeys.py

## God Nodes (most connected - your core abstractions)
1. `Ticket` - 44 edges
2. `Principal` - 39 edges
3. `User` - 34 edges
4. `add_event()` - 31 edges
5. `utcnow()` - 30 edges
6. `seed()` - 24 edges
7. `detail()` - 22 edges
8. `_detail()` - 21 edges
9. `TicketDetail` - 21 edges
10. `_load()` - 19 edges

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

## Communities (13 total, 0 thin omitted)

### Community 0 - "TicketPage.tsx"
Cohesion: 0.07
Nodes (62): api(), ApiError, errorMessage(), tokenStore, useApi(), App(), AppRoutes(), HOME (+54 more)

### Community 1 - "app/auth.py"
Cohesion: 0.08
Nodes (43): _b64(), get_db(), hash_password(), issue_token(), Session, Demo authentication (signed JWT) and role checks. Demo login is an accepted…, Session scoped to the caller by Postgres row-level security., _unb64() (+35 more)

### Community 2 - "Ticket"
Cohesion: 0.09
Nodes (60): Any, utcnow(), Base, A conversation with suppliers, hotels or other parties, attached to a ticket.…, SideThread, SideThreadMessage, SideThreadParticipant, Ticket (+52 more)

### Community 3 - "tickets.py"
Cohesion: 0.07
Nodes (81): get_principal(), Principal, require_roles(), Comment, _actor(), contacts(), patch_thread(), post_message() (+73 more)

### Community 4 - "seed.py"
Cohesion: 0.12
Nodes (32): admin_session(), Owner session (bypasses RLS). Only for schema setup and seeding., Agency, Booking, Contact, Undirected edge in the case graph. Stored once per pair with a_id < b_id., Directory of supplier, hotel and TBO desk contacts (mock)., Mock of the TBO Booking API, keyed by TBOH. (+24 more)

### Community 5 - "core.py"
Cohesion: 0.14
Nodes (22): agencies(), _agent_out(), agents(), get_booking(), meta(), get, patch, post (+14 more)

### Community 6 - "package.json"
Cohesion: 0.08
Nodes (24): dependencies, react, react-dom, react-router-dom, devDependencies, @types/react, @types/react-dom, typescript (+16 more)

### Community 8 - "OpsDesk"
Cohesion: 0.10
Nodes (18): Journey A: one refund, three contacts (Problem 1, plus routing from Problem 2), about 90 seconds, Journey C: a supplier thread survives a transfer (Problem 3), about 75 seconds, Journey D: travel clock and escalation (Problem 4), about 90 seconds, OpsDesk demo script (Journeys A, C and D, about 4½ minutes), Optional extras (30 seconds each), AI tools used, Architecture, Assumptions (+10 more)

### Community 9 - "score_agents"
Cohesion: 0.36
Nodes (9): AgentSnapshot, Candidate, datetime, score_agents(), agent(), test_journey_a_owner_of_linked_case_wins(), test_nobody_eligible_leaves_ticket_in_triage(), test_shift_window_respected_including_overnight() (+1 more)

### Community 10 - "sla.py"
Cohesion: 0.24
Nodes (14): compute_due(), Deadline, _hours(), datetime, Travel clock (Problem 4): SLA deadlines driven by check-in / LCD, not only…, SlaStatus, status_at(), test_check_in_beats_generic_target() (+6 more)

### Community 11 - "compilerOptions"
Cohesion: 0.12
Nodes (15): compilerOptions, isolatedModules, jsx, lib, module, moduleResolution, noEmit, noFallthroughCasesInSwitch (+7 more)

### Community 12 - "test_journeys.py"
Cohesion: 0.31
Nodes (9): client(), End-to-end checks of demo journeys A and D and agency isolation, over HTTP.…, test_agency_isolation(), test_internal_notes_hidden_from_agency(), test_journey_a_context_and_linkage(), test_journey_c_side_conversation_survives_transfer(), test_journey_d_at_risk_then_escalate(), test_side_conversation_lifecycle_and_validation() (+1 more)

## Knowledge Gaps
- **63 isolated node(s):** `name`, `private`, `version`, `type`, `dev` (+58 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 141 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Ticket` connect `Ticket` to `tickets.py`, `seed.py`, `core.py`?**
  _High betweenness centrality (0.049) - this node is a cross-community bridge._
- **Why does `User` connect `Ticket` to `app/auth.py`, `tickets.py`, `seed.py`, `core.py`?**
  _High betweenness centrality (0.032) - this node is a cross-community bridge._
- **Why does `Principal` connect `tickets.py` to `app/auth.py`, `core.py`?**
  _High betweenness centrality (0.030) - this node is a cross-community bridge._
- **Are the 30 inferred relationships involving `Ticket` (e.g. with `agents()` and `set_availability()`) actually correct?**
  _`Ticket` has 30 INFERRED edges - model-reasoned connections that need verification._
- **Are the 28 inferred relationships involving `Principal` (e.g. with `RlsContext` and `me()`) actually correct?**
  _`Principal` has 28 INFERRED edges - model-reasoned connections that need verification._
- **Are the 22 inferred relationships involving `User` (e.g. with `issue_token()` and `demo_accounts()`) actually correct?**
  _`User` has 22 INFERRED edges - model-reasoned connections that need verification._
- **What connects `name`, `private`, `version` to the rest of the system?**
  _63 weakly-connected nodes found - possible documentation gaps or missing edges._