# Graph Report - tbo  (2026-12-05)

## Corpus Check
- 60 files · ~31,691 words
- Verdict: corpus is large enough that graph structure adds value.

## Summary
- 588 nodes · 1753 edges · 13 communities
- Extraction: 90% EXTRACTED · 10% INFERRED · 0% AMBIGUOUS · INFERRED: 175 edges (avg confidence: 0.94)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `582aa8d1`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- types.ts
- core.py
- Ticket
- tickets.py
- linkage.py
- app/auth.py
- package.json
- sla.py
- OpsDesk
- services/routing.py
- compilerOptions
- test_journeys.py

## God Nodes (most connected - your core abstractions)
1. `Principal` - 52 edges
2. `Ticket` - 52 edges
3. `utcnow()` - 41 edges
4. `User` - 36 edges
5. `add_event()` - 31 edges
6. `seed()` - 26 edges
7. `useApi()` - 24 edges
8. `detail()` - 22 edges
9. `_load()` - 21 edges
10. `_detail()` - 21 edges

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

### Community 0 - "types.ts"
Cohesion: 0.05
Nodes (92): api(), ApiError, errorMessage(), tokenStore, useApi(), App(), AppRoutes(), HOME (+84 more)

### Community 1 - "core.py"
Cohesion: 0.26
Nodes (13): agencies(), _agent_out(), agents(), get_booking(), meta(), get, patch, post (+5 more)

### Community 2 - "Ticket"
Cohesion: 0.08
Nodes (70): utcnow(), Agency, Base, Booking, Contact, A conversation with suppliers, hotels or other parties, attached to a ticket.…, Directory of supplier, hotel and TBO desk contacts (mock)., Routing weights an ops lead can tune (single row, id = 1). Normalised to sum to… (+62 more)

### Community 3 - "tickets.py"
Cohesion: 0.08
Nodes (77): Principal, Comment, _actor(), contacts(), patch_thread(), post_message(), get, patch (+69 more)

### Community 4 - "linkage.py"
Cohesion: 0.11
Nodes (25): Undirected edge in the case graph. Stored once per pair with a_id < b_id., TicketLink, Agency-intent taxonomy and the synthetic labelled examples the classifier…, IntentSuggestion, _model(), Agency-intent auto-suggest (MVP-1). Lightweight ML, not brittle keyword…, suggest(), warm_up() (+17 more)

### Community 5 - "app/auth.py"
Cohesion: 0.05
Nodes (69): _b64(), decode_export_token(), get_db(), get_principal(), hash_password(), issue_export_token(), issue_token(), Session (+61 more)

### Community 6 - "package.json"
Cohesion: 0.08
Nodes (24): dependencies, react, react-dom, react-router-dom, devDependencies, @types/react, @types/react-dom, typescript (+16 more)

### Community 7 - "sla.py"
Cohesion: 0.07
Nodes (42): BacklogItem, A product-backlog item raised from an insight theme (mock product tracker, ref…, BacklogIn, create_backlog_item(), get_insights(), Any, BaseModel, get (+34 more)

### Community 8 - "OpsDesk"
Cohesion: 0.09
Nodes (20): Journey A: one refund, three contacts (Problem 1, plus routing from Problem 2), about 90 seconds, Journey B: routing by region, priority and availability (Problem 2), about 75 seconds, Journey C: a supplier thread survives a transfer (Problem 3), about 75 seconds, Journey D: travel clock and escalation (Problem 4), about 90 seconds, Journey E: insights and data (Problems 5 and 6), about 60 seconds, OpsDesk demo script (Journeys A–E, about 7 minutes), Optional extras (30 seconds each), AI tools used (+12 more)

### Community 9 - "services/routing.py"
Cohesion: 0.09
Nodes (41): _config_out(), explain_ticket(), get_config(), _normalized(), preview(), Any, BaseModel, get (+33 more)

### Community 11 - "compilerOptions"
Cohesion: 0.12
Nodes (15): compilerOptions, isolatedModules, jsx, lib, module, moduleResolution, noEmit, noFallthroughCasesInSwitch (+7 more)

### Community 12 - "test_journeys.py"
Cohesion: 0.23
Nodes (15): client(), _download(), End-to-end checks of demo journeys A and D and agency isolation, over HTTP.…, test_agency_isolation(), test_export_respects_roles_and_isolation(), test_internal_notes_hidden_from_agency(), test_journey_a_context_and_linkage(), test_journey_b_routing_by_region_priority_and_availability() (+7 more)

## Knowledge Gaps
- **69 isolated node(s):** `name`, `private`, `version`, `type`, `dev` (+64 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 176 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Ticket` connect `Ticket` to `core.py`, `tickets.py`, `linkage.py`, `app/auth.py`, `services/routing.py`?**
  _High betweenness centrality (0.050) - this node is a cross-community bridge._
- **Why does `Principal` connect `tickets.py` to `core.py`, `app/auth.py`, `services/routing.py`, `sla.py`?**
  _High betweenness centrality (0.047) - this node is a cross-community bridge._
- **Why does `utcnow()` connect `Ticket` to `core.py`, `tickets.py`, `app/auth.py`, `sla.py`, `services/routing.py`?**
  _High betweenness centrality (0.036) - this node is a cross-community bridge._
- **Are the 35 inferred relationships involving `Principal` (e.g. with `RlsContext` and `me()`) actually correct?**
  _`Principal` has 35 INFERRED edges - model-reasoned connections that need verification._
- **Are the 36 inferred relationships involving `Ticket` (e.g. with `agents()` and `set_availability()`) actually correct?**
  _`Ticket` has 36 INFERRED edges - model-reasoned connections that need verification._
- **Are the 23 inferred relationships involving `User` (e.g. with `issue_token()` and `demo_accounts()`) actually correct?**
  _`User` has 23 INFERRED edges - model-reasoned connections that need verification._
- **What connects `name`, `private`, `version` to the rest of the system?**
  _69 weakly-connected nodes found - possible documentation gaps or missing edges._