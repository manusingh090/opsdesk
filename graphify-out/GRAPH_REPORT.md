# Graph Report - tbo  (2026-12-05)

## Corpus Check
- 57 files · ~28,265 words
- Verdict: corpus is large enough that graph structure adds value.

## Summary
- 532 nodes · 1579 edges · 14 communities
- Extraction: 90% EXTRACTED · 10% INFERRED · 0% AMBIGUOUS · INFERRED: 165 edges (avg confidence: 0.94)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `adf35e17`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- TicketPage.tsx
- seed.py
- Ticket
- tickets.py
- linkage.py
- User
- package.json
- routers/insights.py
- OpsDesk
- routing.py
- sla.py
- compilerOptions
- test_journeys.py

## God Nodes (most connected - your core abstractions)
1. `Ticket` - 48 edges
2. `Principal` - 47 edges
3. `utcnow()` - 38 edges
4. `User` - 36 edges
5. `add_event()` - 31 edges
6. `seed()` - 25 edges
7. `detail()` - 22 edges
8. `_detail()` - 21 edges
9. `TicketDetail` - 21 edges
10. `get_settings()` - 20 edges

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
Cohesion: 0.06
Nodes (76): api(), ApiError, errorMessage(), tokenStore, useApi(), App(), AppRoutes(), HOME (+68 more)

### Community 1 - "seed.py"
Cohesion: 0.09
Nodes (41): get_settings(), All runtime configuration. Secrets come from the environment / .env, never from…, Settings, admin_engine(), admin_session(), app_engine(), _apply_rls_context(), datetime (+33 more)

### Community 2 - "Ticket"
Cohesion: 0.10
Nodes (51): utcnow(), Base, Contact, A conversation with suppliers, hotels or other parties, attached to a ticket.…, Directory of supplier, hotel and TBO desk contacts (mock)., SideThread, SideThreadMessage, SideThreadParticipant (+43 more)

### Community 3 - "tickets.py"
Cohesion: 0.08
Nodes (78): Principal, require_roles(), Comment, _actor(), contacts(), patch_thread(), post_message(), get (+70 more)

### Community 4 - "linkage.py"
Cohesion: 0.10
Nodes (26): Undirected edge in the case graph. Stored once per pair with a_id < b_id., TicketLink, post, suggest_intent(), Agency-intent taxonomy and the synthetic labelled examples the classifier…, IntentSuggestion, _model(), Agency-intent auto-suggest (MVP-1). Lightweight ML, not brittle keyword… (+18 more)

### Community 5 - "User"
Cohesion: 0.07
Nodes (55): _b64(), decode_export_token(), get_db(), get_principal(), hash_password(), issue_export_token(), issue_token(), Session (+47 more)

### Community 6 - "package.json"
Cohesion: 0.08
Nodes (24): dependencies, react, react-dom, react-router-dom, devDependencies, @types/react, @types/react-dom, typescript (+16 more)

### Community 7 - "routers/insights.py"
Cohesion: 0.10
Nodes (28): BacklogItem, A product-backlog item raised from an insight theme (mock product tracker, ref…, BacklogIn, create_backlog_item(), get_insights(), Any, BaseModel, get (+20 more)

### Community 8 - "OpsDesk"
Cohesion: 0.10
Nodes (19): Journey A: one refund, three contacts (Problem 1, plus routing from Problem 2), about 90 seconds, Journey C: a supplier thread survives a transfer (Problem 3), about 75 seconds, Journey D: travel clock and escalation (Problem 4), about 90 seconds, Journey E: insights and data (Problems 5 and 6), about 60 seconds, OpsDesk demo script (Journeys A, C, D and E, about 5½ minutes), Optional extras (30 seconds each), AI tools used, Architecture (+11 more)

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
Cohesion: 0.26
Nodes (13): client(), _download(), End-to-end checks of demo journeys A and D and agency isolation, over HTTP.…, test_agency_isolation(), test_export_respects_roles_and_isolation(), test_internal_notes_hidden_from_agency(), test_journey_a_context_and_linkage(), test_journey_c_side_conversation_survives_transfer() (+5 more)

## Knowledge Gaps
- **64 isolated node(s):** `name`, `private`, `version`, `type`, `dev` (+59 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 158 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Ticket` connect `Ticket` to `seed.py`, `tickets.py`, `linkage.py`, `User`, `routing.py`, `sla.py`?**
  _High betweenness centrality (0.047) - this node is a cross-community bridge._
- **Why does `Principal` connect `tickets.py` to `linkage.py`, `User`, `routers/insights.py`?**
  _High betweenness centrality (0.043) - this node is a cross-community bridge._
- **Why does `utcnow()` connect `Ticket` to `seed.py`, `tickets.py`, `User`, `routers/insights.py`, `routing.py`?**
  _High betweenness centrality (0.034) - this node is a cross-community bridge._
- **Are the 33 inferred relationships involving `Ticket` (e.g. with `agents()` and `set_availability()`) actually correct?**
  _`Ticket` has 33 INFERRED edges - model-reasoned connections that need verification._
- **Are the 31 inferred relationships involving `Principal` (e.g. with `RlsContext` and `me()`) actually correct?**
  _`Principal` has 31 INFERRED edges - model-reasoned connections that need verification._
- **Are the 23 inferred relationships involving `User` (e.g. with `issue_token()` and `demo_accounts()`) actually correct?**
  _`User` has 23 INFERRED edges - model-reasoned connections that need verification._
- **What connects `name`, `private`, `version` to the rest of the system?**
  _64 weakly-connected nodes found - possible documentation gaps or missing edges._