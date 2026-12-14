export type Role = "requester" | "agent" | "em" | "lead";

export interface User {
  id: number;
  name: string;
  email: string;
  role: Role;
  agency_id: number | null;
  agency_name: string | null;
}

export interface Sla {
  due_at: string | null;
  basis: string | null;
  state: "on_track" | "at_risk" | "breached" | "met" | "missed" | "none" | "paused";
  remaining_seconds: number | null;
  elapsed_fraction: number | null;
  paused_since?: string | null; // pending on the agency: the clock stopped here
}

export interface TicketSummary {
  id: number;
  title: string;
  agency_id: number;
  agency_name: string;
  agency_tier?: string | null;
  tboh: string | null;
  region: string;
  priority: string;
  intent: string | null;
  intent_label: string | null;
  status: string;
  assignee_id: number | null;
  assignee_name: string | null;
  check_in: string | null;
  channel: string;
  created_at: string;
  updated_at: string;
  sla: Sla;
  money?: MoneyAtStake | null;
  ai_summary?: string | null; // staff only
  my_reminder_at?: string | null; // staff only: your next pending reminder on this ticket
  eta?: Eta | null; // how long cases like this usually take
  pending_on?: "agency" | "supplier" | "team" | null; // while pending: who it waits on
}

export interface LinkedTicket {
  id: number;
  title: string;
  status: string;
  intent: string | null;
  intent_label: string | null;
  tboh: string | null;
  created_at: string;
  assignee_name: string | null;
}

export interface TicketDetail extends TicketSummary {
  agency_health?: { score: number; level: "watch" | "at_risk"; reasons: string[]; trend: "falling" | "rising" | "steady" | null } | null; // staff only
  promises?: import("../pages/ticket/PromisesCard").PromiseItem[];
  playbook?: import("../pages/ticket/PlaybookCard").PlaybookState | null;
  survey?: import("../components/Survey").SurveyState | null;
  incident?: { id: number; title: string; status: string; owner: string | null } | null;
  description: string;
  hotel_name: string | null;
  supplier_name: string | null;
  lcd: string | null;
  hotel_tz: string | null;
  intent_confidence: number | null;
  intent_source: string | null;
  themes: string[];
  requester_name: string | null;
  routing_score: number | null;
  routing_reason: string | null;
  escalated_at: string | null;
  escalation_reason: string | null;
  case: LinkedTicket[]; // same booking, or linked by hand
  related: LinkedTicket[]; // confirmed as the same kind of issue on another booking
  suggested_links: { link_id: number; ticket: LinkedTicket; reason: string }[];
  timeline: { id: number; at: string; kind: string; summary: string; actor_label: string; public: boolean }[];
  comments: {
    id: number;
    at: string;
    author_label: string;
    visibility: "external" | "internal";
    body: string;
    mentions?: number[];
    email?: EmailDelivery | null;
    language?: string | null;
    translation?: string | null; // staff: inbound English, or the agent's English for a reply sent translated
    translation_language?: string | null;
    translation_status?: "done" | "failed" | "sent" | null;
    source?: "auto_status" | null; // OpsDesk's automatic answer to a request for an update
  }[];
  language?: string | null;
  translation?: { status: string; title?: string; description?: string } | null;
  allowed_transitions: string[];
  can_escalate: boolean;
  can_deescalate: boolean;
  merged_into?: number | null; // closed as a duplicate of this ticket
  side_threads: SideThread[];
  triage?: Triage | null; // staff only
  reading?: boolean; // staff only: background reading not finished
}

/** How a staff reply was emailed to the agency (staff only). */
export interface EmailDelivery {
  status: "queued" | "sending" | "sent" | "failed" | "off";
  to_email: string;
  sent_to: string | null;
  attempts: number;
  last_error: string;
  sent_at: string | null;
}

/** A reply template filled in for one ticket (GET /tickets/{id}/templates). */
export interface FilledTemplate {
  id: number;
  name: string;
  intent: string | null;
  suggested: boolean;
  text: string;
  missing: string[];
  uses: number; // times picked for tickets with this intent in the last 90 days
  top: boolean; // the one suggestion shown above the reply box
}

/** A reply template as stored (GET /templates). */
export interface ReplyTemplate {
  id: number;
  name: string;
  body: string;
  intent: string | null;
  channel: "agency" | "supplier";
  active: boolean;
  updated_by_label: string;
  updated_at: string;
}

export type RecipientKind = "supplier" | "hotel" | "agency" | "internal";

export interface Recipient {
  name: string;
  email: string;
  kind: RecipientKind;
}

export interface SideThread {
  id: number;
  subject: string;
  status: "open" | "closed";
  created_at: string;
  updated_at: string;
  participants: (Recipient & { id: number; portal_link_at?: string | null; portal_seen_at?: string | null })[];
  ladder?: { waiting_on: string; since: string; climbs_at: string; level: number; top: boolean } | null;
  messages: {
    id: number;
    at: string;
    direction: "outbound" | "inbound";
    author_label: string;
    from_email: string | null;
    recipients: Recipient[];
    body: string;
    via?: string | null; // "portal": answered through the supplier's magic link
  }[];
}

export interface ContactSuggestion extends Recipient {
  why: string;
}

export interface Meta {
  intents: { key: string; label: string }[];
  priorities: string[];
  agency_priorities: string[];
  statuses: string[];
  regions: { code: string; label: string }[];
  sla: { at_risk_elapsed: number; at_risk_remaining_seconds: number };
  demo_mode: boolean;
  languages: { code: string; label: string }[];
}

export interface Booking {
  tboh: string;
  hotel_name: string;
  city: string;
  supplier_name: string;
  check_in: string;
  lcd: string | null;
  hotel_tz: string;
  status: string;
}

export interface Agent {
  id: number;
  name: string;
  role: string;
  regions: string[];
  priority_skills: string[];
  capacity: number;
  load: number;
  available: boolean;
  on_shift: boolean;
  shift: string;
  languages: string[];
}

export interface InsightTheme {
  theme: string;
  intent: string | null;
  label: string;
  count: number;
  prev: number;
  change: number | null;
  rising: boolean;
  share: number | null;
  repeat_rate: number | null;
  sla_missed_rate: number | null;
  median_resolve_hours: number | null;
  agencies: number;
  open_value_inr?: number;
  trend: number[];
  phrases: string[];
  samples: { id: number; title: string; status: string; created_at: string; agency: string }[];
  backlog: { id: number; ref: string; title: string; created_at: string; created_by: string }[];
}

export interface Insights {
  period: { days: number; start: string; end: string };
  kpis: {
    tickets: number;
    tickets_prev: number;
    change: number | null;
    repeat_rate: number | null;
    sla_missed_rate: number | null;
    median_resolve_hours: number | null;
    open_value_inr?: number;
  };
  themes: InsightTheme[];
  emerging?: {
    label: string;
    words: string[];
    tickets: number;
    last_7: number;
    prev_7: number;
    rising: boolean;
    samples: { id: number; title: string }[];
  }[];
  needs_review: {
    count: number;
    samples: { id: number; title: string; agency: string; created_at: string; intent_label: string | null; confidence: number | null }[];
  };
}

export interface ExportLink {
  url: string;
  rows: number;
  format: "csv" | "ndjson";
  filename: string;
  expires_in: number;
}

export type RoutingTerm = "region" | "skill" | "load" | "owner";
export type Weights = Record<RoutingTerm, number>;

export interface RoutingCandidate {
  agent_id: number;
  name: string;
  regions: string[];
  priority_skills: string[];
  load: number;
  capacity: number;
  shift: string;
  terms: Weights;
  contributions: Weights;
  score: number;
  reason: string;
}

export interface RoutingExplain {
  ticket: { id: number; region: string; priority: string; status: string };
  current_owner_id: number | null;
  current_owner: string | null;
  stored_reason: string | null;
  stored_score: number | null;
  routable: boolean;
  evaluated_at: string;
  weights: Weights;
  winner_id: number | null;
  reason: string;
  candidates: RoutingCandidate[];
  excluded: { agent_id: number; name: string; regions: string[]; load: number; capacity: number; shift: string; why: string }[];
}

export interface RoutingConfigOut {
  weights: Weights;
  defaults: Weights;
  updated_by: string;
  updated_at: string | null;
}

export interface RoutingPreview {
  current: Weights;
  proposed: Weights;
  changed: number;
  tickets: {
    id: number;
    title: string;
    agency: string;
    region: string;
    priority: string;
    owner: string | null;
    current_pick: string | null;
    current_score: number | null;
    proposed_pick: string | null;
    proposed_score: number | null;
    proposed_reason: string;
    changed: boolean;
  }[];
}

export interface PilotGate {
  key: "auto_link" | "time_to_owner" | "sla_breach";
  label: string;
  value: number | null;
  unit: "ratio" | "minutes";
  target: number;
  target_label: string;
  status: "pass" | "fail" | "no_data";
  trend: (number | null)[];
  detail: Record<string, number | null>;
}

export interface Pilot {
  period: { days: number; start: string; end: string };
  gates: PilotGate[];
  passing: number;
  verdict: "go" | "hold";
  settings: {
    link_target: number;
    owner_minutes_target: number;
    breach_baseline: number;
    baseline_note: string;
    updated_by: string;
    updated_at: string | null;
  };
}

export interface AutomationState {
  key: string;
  name: string;
  does: string;
  when_paused: string;
  enabled: boolean;
  reason: string;
  updated_by: string;
  updated_at: string | null;
}

export interface Automations {
  automations: AutomationState[];
  history: { key: string; name: string; enabled: boolean; reason: string; actor: string; at: string }[];
  released?: number;
}

export interface InboxEmail {
  id: number;
  message_id: string;
  in_reply_to: string | null;
  from_email: string;
  from_name: string;
  subject: string;
  body: string;
  received_at: string;
  status: "ticket_created" | "appended" | "duplicate" | "unmatched" | "held" | "reading" | "converted";
  note: string;
  ticket_id: number | null;
  agency: string | null;
  trace: FlowStep[]; // how intake handled it, step by step (empty for emails from before tracing)
  summary: string | null; // the AI's one-line summary, when the AI read it
  reading: {
    source: string | null; // llm | classifier
    intent: string | null;
    intent_label: string | null;
    confidence: number | null;
    urgent: boolean;
    booking_refs: string[];
    booking: string | null; // what intake matched, e.g. "TBOH 4471882"
  } | null; // null when the email was not read (replies, unknown senders)
  can_split: boolean; // intake merged it into an open ticket as the same issue
  can_join: boolean; // it opened its own ticket
}

/** One step of a flow (backend intake._step). "pending" is only used by the frontend while reading. */
export interface FlowStep {
  key: string;
  state: "ok" | "warn" | "stop" | "skip" | "pending";
  label: string;
  value: string;
  detail?: string;
}

export interface InboxResult {
  id: number;
  message_id: string;
  status: InboxEmail["status"];
  note: string;
  ticket_id: number | null;
  duplicate: boolean;
}

/** How a complaint was read (backend llm_triage.Triage). */
export interface Triage {
  source: "llm" | "classifier";
  intent: string;
  confidence: number;
  summary: string | null;
  booking_refs: string[];
  hotel_name: string | null;
  guest_name: string | null;
  dates: { what: string; date: string }[];
  urgent: boolean;
  urgency_reason: string | null;
  model: string;
  prompt_version: string;
  fallback: string | null;
  classifier_intent: string | null;
  classifier_confidence: number | null;
}

export type AlertKind = "assigned" | "agency_reply" | "sla_at_risk" | "sla_breached" | "escalated" | "mention" | "reminder" | "supplier_reply" | "low_csat" | "handover" | "promise_due" | "promise_broken" | "arrival_risk" | "supplier_silent";

export interface AlertItem {
  id: number;
  kind: AlertKind;
  text: string;
  ticket_id: number;
  ticket_title: string;
  actor_label: string;
  created_at: string;
  read: boolean;
}

export interface AlertList {
  unread: number;
  items: AlertItem[];
}

export interface ReminderItem {
  id: number;
  ticket_id: number;
  due_at: string;
  note: string;
  created_at: string;
}

export interface StaffMember {
  id: number;
  name: string;
  role: "agent" | "em" | "lead";
}

export interface SimilarTicket {
  id: number;
  title: string;
  intent: string | null;
  intent_label: string | null;
  hotel: string | null;
  supplier: string | null;
  agency: string;
  status: string;
  resolved_at: string | null;
  score: number | null; // cosine similarity when matched by meaning
  last_reply: { author_label: string; body: string; at: string; cut: boolean } | null;
}

export interface SimilarResult {
  method: "meaning" | "rules";
  items: SimilarTicket[];
}

export interface ReplyDraft {
  source: "ai" | "template" | "none";
  text: string;
  missing: string[];
  note: string;
}

export interface CostMeter {
  month: string;
  seats: number;
  zendesk_monthly: number;
  infra_monthly: number;
  llm_month_to_date: number;
  llm_projected_month: number;
  opsdesk_monthly: number;
  saving_monthly: number;
  saving_share: number | null;
  opsdesk_per_seat: number | null;
  tickets_month_to_date: number;
  cost_per_ticket: number | null;
  month_elapsed: number;
  llm_enabled: boolean;
  llm_model: string | null;
  llm_calls_month_to_date: number;
  llm_calls_by_purpose: Record<string, number>;
  currency: string;
  assumptions: {
    zendesk_seat_inr: number;
    zendesk_seat_note: string;
    infra_monthly_inr: number;
    infra_note: string;
    usd_inr: number;
    rate_note: string;
  };
}

export interface MoneyAtStake {
  amount: number;
  currency: string;
  amount_inr: number;
  kind: "refund_owed" | "lcd_penalty" | "penalty_applies" | "stay_at_risk" | "booking";
  label: string;
  at_risk: boolean;
  deadline: string | null;
}

export interface ScoreFactor {
  key: "no_show" | "breach" | "reply" | "cancel";
  label: string;
  value: number | null;
  points_lost: number;
  max_points: number;
}

export interface ScoreRow {
  name: string;
  tickets: number;
  no_show: number;
  unconfirmed: number;
  breached: number;
  escalated: number;
  open_value_inr: number;
  score: number;
  factors: ScoreFactor[];
  no_show_rate: number | null;
  unconfirmed_rate: number | null;
  breach_rate: number | null;
  escalation_rate: number | null;
  no_show_vs_desk: number | null;
  median_reply_hours: number | null;
  replies_measured: number;
  replies_waiting: number;
  cancellations: number;
  low_volume: boolean;
  watch: boolean;
}

export interface Scorecard {
  period: { days: number; start: string; end: string };
  desk: { tickets: number; no_show_rate: number | null; unconfirmed_rate: number | null; breach_rate: number | null };
  suppliers: ScoreRow[];
  hotels: ScoreRow[];
  formula: Record<string, string>;
}

export interface IncidentSuggestion {
  kind: "hotel" | "supplier";
  key: string;
  ticket_ids: number[];
  tickets: number;
  agencies: number;
  first_at: string;
  last_at: string;
  title: string;
}

export interface IncidentSummary {
  id: number;
  title: string;
  kind: "hotel" | "supplier";
  key: string;
  status: "open" | "resolved";
  owner_id: number | null;
  owner: string | null;
  region: string | null;
  created_at: string;
  created_by: string;
  resolved_at: string | null;
  tickets: number;
  open_tickets: number;
  agencies: number;
}

export interface IncidentDetail extends IncidentSummary {
  updates: { at: string; body: string; actor: string; tickets: number }[];
  members: TicketSummary[];
}

export interface RefundStep {
  key: string;
  label: string;
  done: boolean;
  current: boolean;
  at: string | null;
}

export interface RefundView {
  status: string;
  label: string;
  amount?: number | null;
  currency?: string | null;
  eta: string | null;
  late: boolean;
  late_by: string | null;
  steps: RefundStep[];
}

export interface TrackView {
  tboh: string;
  agency_id: number;
  agency?: string | null;
  hotel_name: string;
  city: string;
  supplier_name: string;
  check_in: string;
  lcd: string | null;
  hotel_tz: string;
  status: string;
  status_label: string;
  refund: RefundView | null;
  open_cases: { id: number; title: string; status: string; updated_at: string }[];
  advice: { needs_ticket: boolean; tone: "ok" | "info" | "bad"; text: string };
}

export interface PublicTrack {
  tboh: string;
  hotel_name: string;
  city: string;
  check_in: string;
  hotel_tz: string;
  status_label: string;
  refund: RefundView | null;
  shared_by: string | null;
}

/** How long cases like this usually take, from the last 90 days of resolved tickets. History, not a promise. */
export interface Eta {
  state: "on_track" | "longer_than_usual" | "waiting_on_you";
  text: string;
  usual: string;
  median_seconds: number;
  p80_seconds: number;
  expected_at: string;
  sample: number;
  basis: string;
}
