# Graph Report - tbo  (2026-12-05)

## Corpus Check
- 68 files · ~37,134 words
- Verdict: corpus is large enough that graph structure adds value.

## Summary
- 690 nodes · 2048 edges · 24 communities
- Extraction: 91% EXTRACTED · 9% INFERRED · 0% AMBIGUOUS · INFERRED: 191 edges (avg confidence: 0.94)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `7718e0e5`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- types.ts
- core.py
- Ticket
- Principal
- routers/routing.py
- db.py
- package.json
- sla.py
- OpsDesk
- score_agents
- App.tsx
- compilerOptions
- test_journeys.py
- InsightsPage.tsx
- services/live.py
- exports.py
- TicketPage.tsx
- auth.tsx
- ui.tsx
- services/pilot.py
- app/auth.py
- main.py
- routers/auth.py

## God Nodes (most connected - your core abstractions)
1. `Principal` - 60 edges
2. `Ticket` - 57 edges
3. `utcnow()` - 48 edges
4. `User` - 40 edges
5. `add_event()` - 31 edges
6. `seed()` - 27 edges
7. `useApi()` - 26 edges
8. `useAuth()` - 23 edges
9. `get_settings()` - 22 edges
10. `detail()` - 22 edges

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

## Communities (24 total, 0 thin omitted)

### Community 0 - "types.ts"
Cohesion: 0.13
Nodes (18): Formula(), TERM_COLOR, TERM_LABEL, TERMS, HELP, normalize(), RoutingPage(), same() (+10 more)

### Community 1 - "core.py"
Cohesion: 0.14
Nodes (22): agencies(), _agent_out(), agents(), get_booking(), meta(), get, patch, post (+14 more)

### Community 2 - "Ticket"
Cohesion: 0.06
Nodes (92): Agency, Base, Booking, Comment, Contact, PilotSettings, datetime, Record the first time anyone owned this ticket (pilot KPI: time to owner). (+84 more)

### Community 3 - "Principal"
Cohesion: 0.06
Nodes (92): Principal, utcnow(), IdempotencyKey, A client-chosen key per write, so a retried or double-submitted request never…, _actor(), contacts(), patch_thread(), post_message() (+84 more)

### Community 4 - "routers/routing.py"
Cohesion: 0.14
Nodes (26): Undirected edge in the case graph. Stored once per pair with a_id < b_id., TicketLink, _config_out(), explain_ticket(), get_config(), _normalized(), preview(), Any (+18 more)

### Community 5 - "db.py"
Cohesion: 0.15
Nodes (19): get_settings(), All runtime configuration. Secrets come from the environment / .env, never from…, Settings, admin_engine(), admin_session(), app_engine(), _apply_rls_context(), datetime (+11 more)

### Community 6 - "package.json"
Cohesion: 0.08
Nodes (24): dependencies, react, react-dom, react-router-dom, devDependencies, @types/react, @types/react-dom, typescript (+16 more)

### Community 7 - "sla.py"
Cohesion: 0.07
Nodes (42): BacklogItem, A product-backlog item raised from an insight theme (mock product tracker, ref…, BacklogIn, create_backlog_item(), get_insights(), Any, BaseModel, get (+34 more)

### Community 8 - "OpsDesk"
Cohesion: 0.09
Nodes (20): Journey A: one refund, three contacts (Problem 1, plus routing from Problem 2), about 90 seconds, Journey B: routing by region, priority and availability (Problem 2), about 75 seconds, Journey C: a supplier thread survives a transfer (Problem 3), about 75 seconds, Journey D: travel clock and escalation (Problem 4), about 90 seconds, Journey E: insights and data (Problems 5 and 6), about 60 seconds, OpsDesk demo script (Journeys A–E, about 7 minutes), Optional extras (30 seconds each), AI tools used (+12 more)

### Community 9 - "score_agents"
Cohesion: 0.22
Nodes (14): AgentSnapshot, Candidate, normalize_weights(), datetime, Why this agent cannot take a ticket right now (None = eligible)., score_agents(), agent(), test_exclusions_say_why() (+6 more)

### Community 10 - "App.tsx"
Cohesion: 0.21
Nodes (21): useApi(), AppRoutes(), HOME, isStaff(), useAuth(), Layout(), NAV, NavItem (+13 more)

### Community 11 - "compilerOptions"
Cohesion: 0.12
Nodes (15): compilerOptions, isolatedModules, jsx, lib, module, moduleResolution, noEmit, noFallthroughCasesInSwitch (+7 more)

### Community 12 - "test_journeys.py"
Cohesion: 0.16
Nodes (21): client(), _download(), _events(), End-to-end checks of demo journeys A and D and agency isolation, over HTTP.…, test_agency_isolation(), test_comment_is_idempotent(), test_export_respects_roles_and_isolation(), test_internal_notes_hidden_from_agency() (+13 more)

### Community 14 - "InsightsPage.tsx"
Cohesion: 0.14
Nodes (21): compact(), Delta(), pct(), ShareBar(), Sparkline(), StatTile(), fmt(), InsightsPage() (+13 more)

### Community 15 - "services/live.py"
Cohesion: 0.11
Nodes (15): AbstractEventLoop, chunks(), Client, _conninfo(), Hub, _listen(), Listener, _notify_after_flush() (+7 more)

### Community 16 - "exports.py"
Cohesion: 0.16
Nodes (20): decode_export_token(), A session on the app role, scoped to one principal by RLS., RlsContext, session_for(), _conditions(), _count(), download(), ExportFilters (+12 more)

### Community 17 - "TicketPage.tsx"
Cohesion: 0.13
Nodes (18): newKey(), RoutingBreakdown(), Act, KIND_LABEL, NewThread(), RecipientPicker(), SideThreads(), Thread() (+10 more)

### Community 18 - "auth.tsx"
Cohesion: 0.14
Nodes (16): api(), ApiError, errorMessage(), tokenStore, App(), AuthContext, AuthProvider(), AuthState (+8 more)

### Community 19 - "ui.tsx"
Cohesion: 0.16
Nodes (16): duration(), Empty(), ErrorBox(), liveSla(), Loading(), PriorityPill(), SlaBadge(), STATUS_LABEL (+8 more)

### Community 20 - "services/pilot.py"
Cohesion: 0.16
Nodes (19): get_pilot(), PilotSettingsIn, Any, BaseModel, get, put, Session, set_settings() (+11 more)

### Community 21 - "app/auth.py"
Cohesion: 0.15
Nodes (15): _b64(), get_principal(), hash_password(), issue_export_token(), Demo authentication (signed JWT) and role checks. Demo login is an accepted…, Short-lived, single-purpose token so a browser can stream a download without a…, Validate a session token. Returns the principal and its expiry (unix seconds)., session_from_token() (+7 more)

### Community 22 - "main.py"
Cohesion: 0.18
Nodes (10): get_db(), Session, Session scoped to the caller by Postgres row-level security., require_roles(), health(), lifespan(), get, Event (+2 more)

### Community 23 - "routers/auth.py"
Cohesion: 0.31
Nodes (10): issue_token(), demo_accounts(), login(), me(), get, post, _user_out(), TokenOut (+2 more)

## Knowledge Gaps
- **74 isolated node(s):** `name`, `private`, `version`, `type`, `dev` (+69 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 204 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Principal` connect `Principal` to `core.py`, `routers/routing.py`, `sla.py`, `services/live.py`, `exports.py`, `services/pilot.py`, `app/auth.py`, `main.py`, `routers/auth.py`?**
  _High betweenness centrality (0.064) - this node is a cross-community bridge._
- **Why does `Ticket` connect `Ticket` to `core.py`, `Principal`, `routers/routing.py`, `services/live.py`, `exports.py`?**
  _High betweenness centrality (0.055) - this node is a cross-community bridge._
- **Why does `utcnow()` connect `Principal` to `core.py`, `Ticket`, `routers/routing.py`, `db.py`, `sla.py`, `exports.py`, `services/pilot.py`, `app/auth.py`, `main.py`, `routers/auth.py`?**
  _High betweenness centrality (0.038) - this node is a cross-community bridge._
- **Are the 39 inferred relationships involving `Principal` (e.g. with `RlsContext` and `me()`) actually correct?**
  _`Principal` has 39 INFERRED edges - model-reasoned connections that need verification._
- **Are the 37 inferred relationships involving `Ticket` (e.g. with `agents()` and `set_availability()`) actually correct?**
  _`Ticket` has 37 INFERRED edges - model-reasoned connections that need verification._
- **Are the 24 inferred relationships involving `User` (e.g. with `issue_token()` and `demo_accounts()`) actually correct?**
  _`User` has 24 INFERRED edges - model-reasoned connections that need verification._
- **What connects `name`, `private`, `version` to the rest of the system?**
  _74 weakly-connected nodes found - possible documentation gaps or missing edges._