import { createContext, useContext, useEffect, useState, type FormEvent } from "react";
import { Link, useOutletContext, useParams } from "react-router-dom";
import { api, newKey, useApi } from "../api";
import { isStaff, useAuth } from "../auth";
import { useLiveReload, usePollMs } from "../live";
import RoutingBreakdown from "../components/RoutingBreakdown";
import SideThreads from "../components/SideThreads";
import { Icon } from "../components/icons";
import { ErrorBox, Loading, PriorityPill, SlaBadge, StatusPill, ago, fmt, liveSla, useNow } from "../components/ui";
import type { Agent, Meta, TicketDetail } from "../types";

/** The status flow shown under the header. Escalated sits outside it and shows as a chip. */
const FLOW = ["new", "open", "pending", "resolved", "closed"] as const;
const FLOW_LABEL: Record<string, string> = { new: "New", open: "Open", pending: "Pending agency", resolved: "Resolved", closed: "Closed" };

/** Where a link to another ticket goes: the full page, or the queue's right-hand pane when embedded there. */
const CaseHref = createContext<(id: number) => string>((id) => `/tickets/${id}`);

type Act = (path: string, body?: unknown, method?: string, idempotencyKey?: string) => Promise<boolean>;

export default function TicketPage() {
  const { id } = useParams();
  return <TicketView id={Number(id)} />;
}

export function TicketView({ id, hrefFor }: { id: number; hrefFor?: (id: number) => string }) {
  const view = <TicketBody id={id} />;
  return hrefFor ? <CaseHref.Provider value={hrefFor}>{view}</CaseHref.Provider> : view;
}

function TicketBody({ id }: { id: number }) {
  const { user } = useAuth();
  const staff = isStaff(user);
  const { reloadStats, paused = [] } = useOutletContext<{ reloadStats: () => void; paused?: string[] }>();
  const ticket = useApi<TicketDetail>(`/tickets/${id}`, usePollMs());
  useLiveReload(ticket.reload, (ev) => ev.type === "ticket" && ev.ticket_id === id);
  const now = useNow(10000);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [showRouting, setShowRouting] = useState(false);

  const act: Act = async (path, body, method = "POST", idempotencyKey) => {
    setBusy(true);
    setActionError(null);
    try {
      const updated = await api<TicketDetail>(`/tickets/${id}${path}`, { method, body, idempotencyKey });
      ticket.setData(updated);
      reloadStats();
      return true;
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
      return false;
    } finally {
      setBusy(false);
    }
  };

  if (ticket.loading && !ticket.data) return <Loading />;
  if (ticket.error && !ticket.data) return <ErrorBox message={ticket.error} onRetry={ticket.reload} />;
  const t = ticket.data;
  if (!t) return null;

  return (
    <div className="page ticket">
      <CaseHeader t={t} staff={staff} busy={busy} act={act} now={now} />
      {actionError && <ErrorBox message={actionError} />}

      <div className="ticket-grid">
        <section className="col-main">
          <div className="card">
            <div className="card-head">
              <h3>Request</h3>
              <span className="muted small">
                {t.requester_name ?? "Raised by ops"} · {fmt(t.created_at)}
              </span>
            </div>
            <p className="pre">{t.description}</p>
          </div>

          {staff && showRouting && (
            <div className="card">
              <div className="card-head">
                <h3>Who should own this, and why</h3>
                <button className="btn btn-small btn-ghost" onClick={() => setShowRouting(false)}>
                  Close
                </button>
              </div>
              <RoutingBreakdown ticketId={t.id} version={`${t.updated_at}-${t.assignee_id}`} />
            </div>
          )}

          <Threads t={t} staff={staff} busy={busy} act={act} now={now} />

          <details className="card fold">
            <summary>
              <h3>
                Timeline <span className="count">{t.timeline.length}</span>
              </h3>
            </summary>
            <ol className="timeline">
              {t.timeline.map((e) => (
                <li key={e.id} className={`tl tl-${e.kind}`}>
                  <span className="tl-dot" />
                  <div>
                    <div>{e.summary}</div>
                    <div className="muted small">
                      {e.actor_label} · {fmt(e.at)}
                      {staff && !e.public && " · internal"}
                    </div>
                  </div>
                </li>
              ))}
            </ol>
          </details>
        </section>

        <aside className="col-side">
          <TravelClock t={t} now={now} />
          {staff && (
            <Ownership
              t={t}
              busy={busy}
              userId={user!.id}
              act={act}
              onExplain={() => setShowRouting(true)}
              routingPaused={paused.includes("auto_route")}
            />
          )}
          <LinkedCase t={t} staff={staff} busy={busy} act={act} />
        </aside>
      </div>
    </div>
  );
}

function CaseHeader({ t, staff, busy, act, now }: { t: TicketDetail; staff: boolean; busy: boolean; act: Act; now: number }) {
  const meta = useApi<Meta>(staff ? "/meta" : null);
  const [editIntent, setEditIntent] = useState(false);
  const [mode, setMode] = useState<"escalate" | "deescalate" | "transfer" | null>(null);
  const [text, setText] = useState("");
  const workable = ["new", "open", "pending"].includes(t.status);
  const agents = useApi<Agent[]>(staff && mode === "transfer" ? "/agents" : null);
  const others = (agents.data ?? []).filter((a) => a.role === "agent" && a.id !== t.assignee_id);
  const allowed = new Set(t.allowed_transitions);
  const current = FLOW.indexOf(t.status as (typeof FLOW)[number]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const ok = mode === "escalate" ? await act("/escalate", { reason: text }) : await act("/deescalate", { note: text });
    if (ok) {
      setMode(null);
      setText("");
    }
  };

  return (
    <header className="case-head">
      <div className="case-head-top">
        <div className="case-head-main">
          <div className="case-title-row">
            <span className="case-id tabular">#{t.id}</span>
            <h2 className="case-title">{t.title}</h2>
          </div>
          <div className="case-facts">
            {t.tboh && <span className="tboh">{t.tboh}</span>}
            <span>
              <Icon name="building" size={14} /> {t.agency_name} · {t.region}
            </span>
            {t.hotel_name && (
              <span>
                <Icon name="hotel" size={14} /> {t.hotel_name}
              </span>
            )}
            {t.check_in && (
              <span className="strong">
                <Icon name="clock" size={14} className="teal" /> Check-in {fmt(t.check_in)}
              </span>
            )}
          </div>
          <div className="chips">
            {staff && editIntent && meta.data ? (
              <select
                className="chip-select"
                value={t.intent ?? ""}
                disabled={busy}
                autoFocus
                onBlur={() => setEditIntent(false)}
                onKeyDown={(e) => e.key === "Escape" && setEditIntent(false)}
                onChange={async (e) => {
                  if (await act("", { intent: e.target.value }, "PATCH")) setEditIntent(false);
                }}
                aria-label="Intent"
              >
                {!t.intent && <option value="">Choose an intent</option>}
                {meta.data.intents.map((i) => (
                  <option key={i.key} value={i.key}>
                    {i.label}
                  </option>
                ))}
              </select>
            ) : (
              (t.intent_label || staff) && (
                <span className="chip">
                  {t.intent_label ?? "No intent"}
                  {t.intent_source === "auto_low" && <span className="warn-text"> · needs review</span>}
                  {staff && (
                    <button type="button" className="chip-action" onClick={() => setEditIntent(true)} title="Corrections are logged to retrain the classifier">
                      Change
                    </button>
                  )}
                </span>
              )
            )}
            <PriorityPill p={t.priority} />
            <SlaBadge sla={t.sla} createdAt={t.created_at} status={t.status} now={now} />
            {t.channel === "email" && (
              <span className="chip">
                <Icon name="mail" size={12} /> via email
              </span>
            )}
          </div>
        </div>

        {staff && (
          <div className="case-actions">
            {workable && (
              <button className="btn btn-small" disabled={busy} onClick={() => setMode(mode === "transfer" ? null : "transfer")}>
                <Icon name="transfer" size={14} /> Transfer
              </button>
            )}
            {t.can_escalate && (
              <button className="btn btn-small btn-danger" disabled={busy} onClick={() => setMode("escalate")}>
                <Icon name="alert" size={14} /> Escalate to EM
              </button>
            )}
            {t.can_deescalate && (
              <button className="btn btn-small btn-soft-danger" disabled={busy} onClick={() => setMode("deescalate")}>
                <Icon name="check" size={14} /> Return to agent queue
              </button>
            )}
          </div>
        )}
      </div>

      <div className="status-flow" aria-label="Status">
        <span className="status-flow-label">Status</span>
        {!staff || t.status === "escalated" ? <StatusPill s={t.status} /> : null}
        {staff &&
          FLOW.map((s, i) => {
            const isCurrent = s === t.status;
            const done = current >= 0 && i < current;
            return (
              <span key={s} className="status-step">
                <button
                  type="button"
                  className={`step${isCurrent ? " current" : done ? " done" : ""}`}
                  disabled={busy || isCurrent || !allowed.has(s)}
                  title={isCurrent || allowed.has(s) ? undefined : "Not available from the current status"}
                  onClick={() => act("", { status: s }, "PATCH")}
                >
                  {FLOW_LABEL[s]}
                </button>
                {i < FLOW.length - 1 && (
                  <span className="step-sep" aria-hidden>
                    ›
                  </span>
                )}
              </span>
            );
          })}
      </div>

      {mode === "transfer" && (
        <div className="case-panel">
          <select
            value=""
            disabled={busy || agents.loading}
            autoFocus
            onChange={async (e) => {
              if (e.target.value && (await act("/assign", { assignee_id: Number(e.target.value) }))) setMode(null);
            }}
            aria-label="Transfer to"
          >
            <option value="">{agents.loading ? "Loading agents…" : "Transfer to…"}</option>
            {others.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name} · {a.regions.join("/")} · {a.load}/{a.capacity}
                {a.available ? "" : " · unavailable"}
              </option>
            ))}
          </select>
          <span className="muted small">Side conversations and their recipients move with the ticket.</span>
          <button type="button" className="btn btn-small btn-ghost" onClick={() => setMode(null)}>
            Cancel
          </button>
        </div>
      )}
      {(mode === "escalate" || mode === "deescalate") && (
        <form onSubmit={submit} className="form case-panel case-panel-form">
          <label>
            {mode === "escalate" ? "Why does this need an Escalation Manager?" : "Note for the agent"}
            <textarea value={text} onChange={(e) => setText(e.target.value)} rows={2} minLength={3} required autoFocus />
          </label>
          <div className="row">
            <button className={`btn btn-small ${mode === "escalate" ? "btn-danger" : "btn-primary"}`} disabled={busy}>
              {mode === "escalate" ? "Escalate" : "Return"}
            </button>
            <button type="button" className="btn btn-small btn-ghost" onClick={() => setMode(null)}>
              Cancel
            </button>
          </div>
        </form>
      )}
    </header>
  );
}

function TravelClock({ t, now }: { t: TicketDetail; now: number }) {
  const live = liveSla(t.sla, t.created_at, t.status, now);
  const due = t.sla.due_at ? Date.parse(t.sla.due_at) : null;
  const created = Date.parse(t.created_at);
  const used = due && due > created ? Math.min(1, Math.max(0, (now - created) / (due - created))) : null;
  const running = live.state === "on_track" || live.state === "at_risk" || live.state === "breached";
  const hot = live.state === "at_risk" || live.state === "breached";
  return (
    <div className="card">
      <h3>
        <Icon name="timer" size={16} className="teal" /> Travel clock
      </h3>
      <div className="clock-row">
        <span className="muted small">Due {fmt(t.sla.due_at)}</span>
        <SlaBadge sla={t.sla} createdAt={t.created_at} status={t.status} now={now} />
      </div>
      {used !== null && running && (
        <div className="meter" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(used * 100)} aria-label="Share of the travel clock used">
          <span className={hot ? "hot" : ""} style={{ width: `${Math.max(4, used * 100)}%` }} />
        </div>
      )}
      <dl className="facts">
        <dt>Check-in</dt>
        <dd>{fmt(t.check_in)}</dd>
        <dt>LCD</dt>
        <dd>{fmt(t.lcd)}</dd>
        {t.hotel_name && (
          <>
            <dt>Hotel</dt>
            <dd>{t.hotel_name}</dd>
          </>
        )}
      </dl>
      <details className="more">
        <summary className="muted small">More details</summary>
        <dl className="facts">
          <dt>Basis</dt>
          <dd>{t.sla.basis ?? "—"}</dd>
          {t.hotel_name && (
            <>
              <dt>Supplier</dt>
              <dd>{t.supplier_name}</dd>
              <dt>Hotel TZ</dt>
              <dd>{t.hotel_tz}</dd>
            </>
          )}
        </dl>
      </details>
    </div>
  );
}

function LinkedCase({ t, staff, busy, act }: { t: TicketDetail; staff: boolean; busy: boolean; act: Act }) {
  const caseHref = useContext(CaseHref);
  const isDone = (status: string) => status === "resolved" || status === "closed";
  const activeCase = t.case.filter((c) => !isDone(c.status));
  // Same issue first; other issues on the booking are folded (all count as "same issue" while this ticket has no intent).
  const sameIssue = activeCase.filter((c) => !t.intent || c.intent === t.intent);
  const otherIssues = activeCase.filter((c) => t.intent && c.intent !== t.intent);
  const doneCase = t.case.filter((c) => isDone(c.status));
  return (
    <div className="card">
      <h3>
        <Icon name="link" size={16} className="teal" /> {t.tboh ? `Linked on ${t.tboh}` : "Linked case"}
        {t.case.length > 0 && <span className="count">{t.case.length + 1}</span>}
      </h3>
      {t.case.length === 0 && <p className="muted small">No linked tickets.</p>}
      {sameIssue.length > 0 && <CaseList items={sameIssue} />}
      {t.case.length > 0 && sameIssue.length === 0 && <p className="muted small">No other open tickets about this issue.</p>}
      {otherIssues.length > 0 && (
        <details className="more">
          <summary className="muted small">{otherIssues.length} open on this booking about other issues</summary>
          <CaseList items={otherIssues} />
        </details>
      )}
      {doneCase.length > 0 && (
        <details className="more">
          <summary className="muted small">{doneCase.length} resolved or closed</summary>
          <CaseList items={doneCase} />
        </details>
      )}
      {t.related.length > 0 && (
        <>
          <h4 title="Confirmed as the same kind of issue; not part of this booking's case">Related, other bookings</h4>
          <CaseList items={t.related} showBooking />
        </>
      )}
      {staff && t.suggested_links.length > 0 && (
        <>
          <h4>Suggested</h4>
          <ul className="links">
            {t.suggested_links.map((s) => (
              <li key={s.link_id} className="suggestion">
                <div>
                  <Link to={caseHref(s.ticket.id)}>#{s.ticket.id}</Link> {s.ticket.title}
                </div>
                <div className="muted small">{s.reason}</div>
                <div className="row">
                  <button className="btn btn-small btn-primary" disabled={busy} onClick={() => act(`/links/${s.link_id}`, { action: "confirm" })}>
                    Link to case
                  </button>
                  <button className="btn btn-small" disabled={busy} onClick={() => act(`/links/${s.link_id}`, { action: "dismiss" })}>
                    Dismiss
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

function CaseList({ items, showBooking = false }: { items: TicketDetail["case"]; showBooking?: boolean }) {
  const href = useContext(CaseHref);
  return (
    <ul className="case-list">
      {items.map((c) => (
        <li key={c.id}>
          <Link to={href(c.id)} className="case-row">
            <span className="case-row-id">#{c.id}</span>
            <span className="case-row-title">{c.title}</span>
            <StatusPill s={c.status} />
          </Link>
          <div className="muted small case-row-sub">
            {showBooking && c.tboh && `TBOH ${c.tboh} · `}
            {c.intent_label} · {fmt(c.created_at)}
          </div>
        </li>
      ))}
    </ul>
  );
}

function Ownership({
  t,
  busy,
  userId,
  act,
  onExplain,
  routingPaused,
}: {
  t: TicketDetail;
  busy: boolean;
  userId: number;
  act: Act;
  onExplain: () => void;
  routingPaused: boolean;
}) {
  const workable = ["new", "open", "pending"].includes(t.status);
  return (
    <div className="card">
      <h3>
        <Icon name="branch" size={16} className="teal" /> Owner
      </h3>
      <div className="owner">{t.assignee_name ?? <span className="muted">Unassigned (triage)</span>}</div>
      {t.routing_reason && (
        <div className="why">
          <span className="why-label">Why{t.routing_score != null ? ` · ${t.routing_score.toFixed(2)}` : ""}</span>
          {t.routing_reason}
        </div>
      )}
      <button className="linkish small" onClick={onExplain}>
        See every agent's score
      </button>
      {t.escalation_reason && (
        <div className="why why-esc">
          <span className="why-label">Escalated {fmt(t.escalated_at)}</span>
          {t.escalation_reason}
        </div>
      )}
      {workable && (
        <div className="row wrap">
          {t.assignee_id !== userId && (
            <button className="btn btn-small" disabled={busy} onClick={() => act("/assign", { assignee_id: userId })}>
              Assign to me
            </button>
          )}
          <button
            className="btn btn-small"
            disabled={busy || routingPaused}
            title={routingPaused ? "Auto-routing is paused by the ops lead; assign by hand" : undefined}
            onClick={() => act("/reroute")}
          >
            {routingPaused ? "Auto-route paused" : "Auto-route"}
          </button>
          {t.assignee_id !== null && (
            <button className="btn btn-small btn-ghost" disabled={busy} onClick={() => act("/assign", { assignee_id: null })}>
              Unassign
            </button>
          )}
        </div>
      )}
    </div>
  );
}

type Tab = "agency" | "supplier" | "internal";

/** Agency replies, side conversations with suppliers and hotels, and internal notes, one tab each. */
function Threads({ t, staff, busy, act, now }: { t: TicketDetail; staff: boolean; busy: boolean; act: Act; now: number }) {
  const [tab, setTab] = useState<Tab>("agency");
  const external = t.comments.filter((c) => c.visibility !== "internal");
  const internal = t.comments.filter((c) => c.visibility === "internal");
  const tabs: [Tab, string, number][] = [
    ["agency", "Agency", external.length],
    ["supplier", "Supplier and hotel", t.side_threads.length],
    ["internal", "Internal", internal.length],
  ];

  return (
    <div className="card threads">
      <div className="tabs" role={staff ? "tablist" : undefined}>
        {staff ? (
          tabs.map(([k, label, n]) => (
            <button key={k} type="button" role="tab" aria-selected={tab === k} className={`tab tab-${k}${tab === k ? " on" : ""}`} onClick={() => setTab(k)}>
              {label} <span className="tab-count">{n}</span>
            </button>
          ))
        ) : (
          <span className="tab on">Conversation</span>
        )}
      </div>
      <div className="threads-body">
        {tab === "supplier" && staff ? (
          <SideThreads t={t} busy={busy} act={act} now={now} bare />
        ) : (
          <Messages
            key={tab}
            items={tab === "internal" ? internal : external}
            internal={tab === "internal"}
            placeholder={tab === "internal" ? "Add an internal note (only TBO staff see this)" : staff ? `Reply to ${t.agency_name}` : "Write to the TBO ops desk"}
            closed={t.status === "closed"}
            busy={busy}
            now={now}
            onSend={(body, key) => act("/comments", { body, visibility: tab === "internal" ? "internal" : "external" }, "POST", key)}
          />
        )}
      </div>
    </div>
  );
}

function Messages({
  items,
  internal,
  placeholder,
  closed,
  busy,
  now,
  onSend,
}: {
  items: TicketDetail["comments"];
  internal: boolean;
  placeholder: string;
  closed: boolean;
  busy: boolean;
  now: number;
  onSend: (body: string, key: string) => Promise<boolean>;
}) {
  const [body, setBody] = useState("");
  const [key, setKey] = useState(newKey); // one key per draft: retries and double-clicks post once
  useEffect(() => setKey(newKey()), [body]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (await onSend(body, key)) {
      setBody("");
      setKey(newKey());
    }
  };

  return (
    <>
      {items.length === 0 && <p className="muted small empty-thread">{internal ? "No internal notes yet." : "No replies yet."}</p>}
      {items.length > 0 && (
        <ul className="comments">
          {items.map((c) => (
            <li key={c.id} className={`comment${internal ? " internal" : ""}`}>
              <div className="comment-head">
                <strong>{c.author_label}</strong>
                <span className="muted small push-right">{ago(c.at, now)}</span>
              </div>
              <p className="pre">{c.body}</p>
            </li>
          ))}
        </ul>
      )}
      {!closed && (
        <form onSubmit={submit} className="composer">
          <textarea
            value={body}
            onChange={(e) => setBody(e.target.value)}
            rows={3}
            placeholder={placeholder}
            className={internal ? "internal" : ""}
            required
          />
          <div className="composer-foot">
            <button className={`btn btn-small ${internal ? "btn-amber" : "btn-primary"}`} disabled={busy || !body.trim()}>
              {internal ? "Save note" : "Send reply"}
            </button>
          </div>
        </form>
      )}
    </>
  );
}
