# Graph Report - tbo  (2026-12-05)

## Corpus Check
- 76 files · ~42,567 words
- Verdict: corpus is large enough that graph structure adds value.

## Summary
- 784 nodes · 2370 edges · 35 communities
- Extraction: 90% EXTRACTED · 10% INFERRED · 0% AMBIGUOUS · INFERRED: 226 edges (avg confidence: 0.94)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `6f6a4a5d`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- RoutingPage.tsx
- core.py
- utcnow
- Principal
- linkage.py
- db.py
- package.json
- services/insights.py
- OpsDesk
- services/routing.py
- App.tsx
- compilerOptions
- test_journeys.py
- InsightsPage.tsx
- _listen
- exports.py
- types.ts
- api.ts
- ui.tsx
- routers/pilot.py
- app/auth.py
- main.py
- routers/auth.py
- intake.py
- Ticket
- services/automations.py
- seed.py
- inbox.py
- sla.py
- intent.py
- User
- test_insights.py
- Client
- _apply_rls_context

## God Nodes (most connected - your core abstractions)
1. `Principal` - 67 edges
2. `Ticket` - 62 edges
3. `utcnow()` - 54 edges
4. `User` - 44 edges
5. `add_event()` - 34 edges
6. `useApi()` - 31 edges
7. `seed()` - 28 edges
8. `useAuth()` - 25 edges
9. `get_settings()` - 24 edges
10. `Agency` - 23 edges

## Surprising Connections (you probably didn't know these)
- `Principal` --uses--> `RlsContext`  [INFERRED]
  backend/app/auth.py → backend/app/db.py
- `me()` --uses--> `Principal`  [INFERRED]
  backend/app/routers/auth.py → backend/app/auth.py
- `list_automations()` --uses--> `Principal`  [INFERRED]
  backend/app/routers/automations.py → backend/app/auth.py
- `switch()` --uses--> `Principal`  [INFERRED]
  backend/app/routers/automations.py → backend/app/auth.py
- `agencies()` --uses--> `Principal`  [INFERRED]
  backend/app/routers/core.py → backend/app/auth.py

## Import Cycles
- None detected.

## Communities (35 total, 0 thin omitted)

### Community 0 - "RoutingPage.tsx"
Cohesion: 0.13
Nodes (16): Formula(), RoutingBreakdown(), TERM_COLOR, TERM_LABEL, TERMS, PriorityPill(), HELP, normalize() (+8 more)

### Community 1 - "core.py"
Cohesion: 0.32
Nodes (11): agencies(), _agent_out(), agents(), get_booking(), meta(), get, patch, Session (+3 more)

### Community 2 - "utcnow"
Cohesion: 0.09
Nodes (51): A session on the app role, scoped to one principal by RLS., session_for(), utcnow(), IdempotencyKey, A conversation with suppliers, hotels or other parties, attached to a ticket.…, A client-chosen key per write, so a retried or double-submitted request never…, SideThread, SideThreadMessage (+43 more)

### Community 3 - "Principal"
Cohesion: 0.06
Nodes (88): Principal, require_roles(), _actor(), contacts(), patch_thread(), post_message(), get, patch (+80 more)

### Community 4 - "linkage.py"
Cohesion: 0.30
Nodes (11): Undirected edge in the case graph. Stored once per pair with a_id < b_id., TicketLink, add_link(), case_ticket_ids(), existing_partner_ids(), link_on_create(), _pair(), Session (+3 more)

### Community 5 - "db.py"
Cohesion: 0.24
Nodes (11): get_settings(), All runtime configuration. Secrets come from the environment / .env, never from…, Settings, admin_engine(), app_engine(), datetime, Database engines and the row-level-security (RLS) session context. Every API…, _url() (+3 more)

### Community 6 - "package.json"
Cohesion: 0.08
Nodes (24): dependencies, react, react-dom, react-router-dom, devDependencies, @types/react, @types/react-dom, typescript (+16 more)

### Community 7 - "services/insights.py"
Cohesion: 0.12
Nodes (22): BacklogItem, A product-backlog item raised from an insight theme (mock product tracker, ref…, BacklogIn, create_backlog_item(), get_insights(), Any, BaseModel, get (+14 more)

### Community 8 - "OpsDesk"
Cohesion: 0.09
Nodes (20): Journey A: one refund, three contacts (Problem 1, plus routing from Problem 2), about 90 seconds, Journey B: routing by region, priority and availability (Problem 2), about 75 seconds, Journey C: a supplier thread survives a transfer (Problem 3), about 75 seconds, Journey D: travel clock and escalation (Problem 4), about 90 seconds, Journey E: insights and data (Problems 5 and 6), about 60 seconds, OpsDesk demo script (Journeys A–E, about 7 minutes), Optional extras (30 seconds each), AI tools used (+12 more)

### Community 9 - "services/routing.py"
Cohesion: 0.10
Nodes (41): _config_out(), explain_ticket(), get_config(), _normalized(), preview(), Any, BaseModel, get (+33 more)

### Community 10 - "App.tsx"
Cohesion: 0.26
Nodes (20): useApi(), AppRoutes(), HOME, isStaff(), useAuth(), Layout(), useNow(), LiveProvider() (+12 more)

### Community 11 - "compilerOptions"
Cohesion: 0.12
Nodes (15): compilerOptions, isolatedModules, jsx, lib, module, moduleResolution, noEmit, noFallthroughCasesInSwitch (+7 more)

### Community 12 - "test_journeys.py"
Cohesion: 0.13
Nodes (27): client(), _download(), _events(), _inbound_secret(), End-to-end checks of demo journeys A and D and agency isolation, over HTTP.…, _switch(), test_agency_isolation(), test_comment_is_idempotent() (+19 more)

### Community 14 - "InsightsPage.tsx"
Cohesion: 0.14
Nodes (21): compact(), Delta(), pct(), ShareBar(), Sparkline(), StatTile(), fmt(), BacklogForm() (+13 more)

### Community 15 - "_listen"
Cohesion: 0.25
Nodes (6): AbstractEventLoop, _conninfo(), _listen(), Listener, Event, Blocking LISTEN loop in a thread (works on every OS event loop), reconnecting…

### Community 16 - "exports.py"
Cohesion: 0.26
Nodes (14): Agency, _conditions(), _count(), ExportFilters, _iso(), _outcome(), Any, BaseModel (+6 more)

### Community 17 - "types.ts"
Cohesion: 0.11
Nodes (25): newKey(), NAV, NavItem, ROLE_LABEL, Act, KIND_LABEL, NewThread(), RecipientPicker() (+17 more)

### Community 18 - "api.ts"
Cohesion: 0.14
Nodes (18): api(), ApiError, errorMessage(), tokenStore, App(), AuthContext, AuthProvider(), AuthState (+10 more)

### Community 19 - "ui.tsx"
Cohesion: 0.11
Nodes (22): duration(), Empty(), ErrorBox(), liveSla(), Loading(), SlaBadge(), STATUS_LABEL, StatusPill() (+14 more)

### Community 20 - "routers/pilot.py"
Cohesion: 0.15
Nodes (21): PilotSettings, Targets and baseline for the pilot go/no-go gate (single row, id = 1)., get_pilot(), PilotSettingsIn, Any, BaseModel, get, put (+13 more)

### Community 21 - "app/auth.py"
Cohesion: 0.13
Nodes (18): _b64(), decode_export_token(), get_db(), get_principal(), hash_password(), issue_export_token(), Session, Demo authentication (signed JWT) and role checks. Demo login is an accepted… (+10 more)

### Community 22 - "main.py"
Cohesion: 0.15
Nodes (13): Validate a session token. Returns the principal and its expiry (unix seconds)., session_from_token(), health(), lifespan(), get, live(), Live event stream. The token is sent as the first message, never in the URL., _quote_literal() (+5 more)

### Community 23 - "routers/auth.py"
Cohesion: 0.31
Nodes (10): issue_token(), demo_accounts(), login(), me(), get, post, _user_out(), TokenOut (+2 more)

### Community 24 - "intake.py"
Cohesion: 0.15
Nodes (27): InboundEmail, Every email that reached the support mailbox, and what intake did with it., _append(), clean_body(), clean_subject(), convert(), _create(), EmailIn (+19 more)

### Community 25 - "Ticket"
Cohesion: 0.15
Nodes (18): Base, Booking, Contact, datetime, Record the first time anyone owned this ticket (pilot KPI: time to owner)., Directory of supplier, hotel and TBO desk contacts (mock)., Mock of the TBO Booking API, keyed by TBOH., Ticket (+10 more)

### Community 26 - "services/automations.py"
Cohesion: 0.17
Nodes (19): Automation, AutomationChange, Kill switch: one row per automation that acts on tickets without a human., Audit trail of every kill-switch change., list_automations(), Any, BaseModel, get (+11 more)

### Community 27 - "seed.py"
Cohesion: 0.22
Nodes (18): admin_session(), Owner session (bypasses RLS). Only for schema setup and seeding., Routing weights an ops lead can tune (single row, id = 1). Normalised to sum to…, RoutingConfig, _booking(), _comment(), _contacts(), datetime (+10 more)

### Community 28 - "inbox.py"
Cohesion: 0.18
Nodes (14): convert(), ConvertIn, EmailBody, inbound_webhook(), inbox(), Any, BaseModel, field_validator (+6 more)

### Community 29 - "sla.py"
Cohesion: 0.24
Nodes (14): apply_deadline(), compute_due(), Deadline, _hours(), datetime, Travel clock (Problem 4): SLA deadlines driven by check-in / LCD, not only…, SlaStatus, status_at() (+6 more)

### Community 30 - "intent.py"
Cohesion: 0.23
Nodes (11): post, suggest_intent(), IntentSuggestion, _model(), Agency-intent auto-suggest (MVP-1). Lightweight ML, not brittle keyword…, suggest(), warm_up(), parametrize (+3 more)

### Community 31 - "User"
Cohesion: 0.32
Nodes (10): Comment, User, chunks(), collect_events(), _notify_after_flush(), listens_for, Session, Live updates over WebSocket, fed by Postgres LISTEN/NOTIFY. Publishing is… (+2 more)

### Community 32 - "test_insights.py"
Cohesion: 0.42
Nodes (7): generate_history(), _pg_text_array(), datetime, Bulk synthetic ticket history (Journeys E and P6) via Postgres COPY. 50,000…, trend_multiplier(), test_history_trend_and_array_literal(), Random

### Community 33 - "Client"
Cohesion: 0.32
Nodes (3): Client, Hub, Any

### Community 34 - "_apply_rls_context"
Cohesion: 0.67
Nodes (3): _apply_rls_context(), listens_for, Session

## Knowledge Gaps
- **77 isolated node(s):** `Spec`, `name`, `private`, `version`, `type` (+72 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 227 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Principal` connect `Principal` to `core.py`, `utcnow`, `Client`, `services/insights.py`, `services/routing.py`, `exports.py`, `routers/pilot.py`, `app/auth.py`, `main.py`, `routers/auth.py`, `services/automations.py`, `inbox.py`, `intent.py`, `User`?**
  _High betweenness centrality (0.073) - this node is a cross-community bridge._
- **Why does `Ticket` connect `Ticket` to `core.py`, `utcnow`, `Principal`, `linkage.py`, `services/routing.py`, `exports.py`, `intake.py`, `seed.py`, `sla.py`, `User`?**
  _High betweenness centrality (0.052) - this node is a cross-community bridge._
- **Why does `utcnow()` connect `utcnow` to `core.py`, `Principal`, `db.py`, `services/insights.py`, `services/routing.py`, `exports.py`, `routers/pilot.py`, `app/auth.py`, `main.py`, `routers/auth.py`, `intake.py`, `Ticket`, `services/automations.py`, `seed.py`?**
  _High betweenness centrality (0.042) - this node is a cross-community bridge._
- **Are the 44 inferred relationships involving `Principal` (e.g. with `RlsContext` and `me()`) actually correct?**
  _`Principal` has 44 INFERRED edges - model-reasoned connections that need verification._
- **Are the 40 inferred relationships involving `Ticket` (e.g. with `agents()` and `set_availability()`) actually correct?**
  _`Ticket` has 40 INFERRED edges - model-reasoned connections that need verification._
- **Are the 27 inferred relationships involving `User` (e.g. with `issue_token()` and `demo_accounts()`) actually correct?**
  _`User` has 27 INFERRED edges - model-reasoned connections that need verification._
- **What connects `Spec`, `name`, `private` to the rest of the system?**
  _77 weakly-connected nodes found - possible documentation gaps or missing edges._