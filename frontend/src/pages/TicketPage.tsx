import { createContext, useContext, useEffect, useState, type FormEvent } from "react";
import { Link, useOutletContext, useParams } from "react-router-dom";
import { api, newKey, useApi } from "../api";
import { isStaff, useAuth } from "../auth";
import { useLiveReload, usePollMs } from "../live";
import RoutingBreakdown from "../components/RoutingBreakdown";
import SideThreads from "../components/SideThreads";
import { ErrorBox, Loading, PriorityPill, SlaBadge, StatusPill, ago, fmt, useNow } from "../components/ui";
import type { Agent, Meta, TicketDetail } from "../types";

const STATUS_ACTION: Record<string, string> = {
  open: "Mark open",
  pending: "Pending agency",
  resolved: "Resolve",
  closed: "Close",
};

/** Where a link to another ticket goes: the full page, or the queue's right-hand pane when embedded there. */
const CaseHref = createContext<(id: number) => string>((id) => `/tickets/${id}`);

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
  const meta = useApi<Meta>("/meta");
  const now = useNow(10000);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [showRouting, setShowRouting] = useState(false);
  const [editIntent, setEditIntent] = useState(false);
  const caseHref = useContext(CaseHref);

  const act = async (path: string, body?: unknown, method = "POST", idempotencyKey?: string) => {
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
  const isDone = (status: string) => status === "resolved" || status === "closed";
  const activeCase = t.case.filter((c) => !isDone(c.status));
  // Same issue first; other issues on the booking are folded (all count as "same issue" while this ticket has no intent).
  const sameIssue = activeCase.filter((c) => !t.intent || c.intent === t.intent);
  const otherIssues = activeCase.filter((c) => t.intent && c.intent !== t.intent);
  const doneCase = t.case.filter((c) => isDone(c.status));

  return (
    <div className="page ticket">
      <header className="page-head">
        <div>
          <div className="crumbs muted small">
            #{t.id} · {t.agency_name} · {t.region}
            {t.tboh && (
              <>
                {" "}
                · TBOH <span className="mono">{t.tboh}</span>
              </>
            )}
          </div>
          <h1>{t.title}</h1>
          <div className="chips">
            <StatusPill s={t.status} />
            <PriorityPill p={t.priority} />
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
            {t.channel === "email" && <span className="chip">✉ via email</span>}
          </div>
        </div>
      </header>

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

          <Conversation t={t} staff={staff} busy={busy} onSend={(body, visibility, key) => act("/comments", { body, visibility }, "POST", key)} now={now} />

          {staff && <SideThreads t={t} busy={busy} act={act} now={now} />}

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
          <div className="card">
            <h3>Travel clock</h3>
            <div className="clock">
              <SlaBadge sla={t.sla} createdAt={t.created_at} status={t.status} now={now} />
            </div>
            <dl className="facts">
              <dt>Due</dt>
              <dd>{fmt(t.sla.due_at)}</dd>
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

          {staff && (t.can_escalate || t.can_deescalate || t.allowed_transitions.length > 0) && (
            <Actions t={t} busy={busy} act={act} />
          )}

          <div className="card">
            <h3>Linked case {t.case.length > 0 && <span className="count">{t.case.length + 1}</span>}</h3>
            {t.case.length === 0 && <p className="muted small">No linked tickets.</p>}
            {sameIssue.length > 0 && <CaseList items={sameIssue} />}
            {t.case.length > 0 && sameIssue.length === 0 && (
              <p className="muted small">No other open tickets about this issue.</p>
            )}
            {otherIssues.length > 0 && (
              <details className="more">
                <summary className="muted small">
                  {otherIssues.length} open on this booking about other issues
                </summary>
                <CaseList items={otherIssues} />
              </details>
            )}
            {doneCase.length > 0 && (
              <details className="more">
                <summary className="muted small">
                  {doneCase.length} resolved or closed
                </summary>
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
                    <li key={s.link_id}>
                      <Link to={caseHref(s.ticket.id)}>#{s.ticket.id}</Link> {s.ticket.title}
                      <div className="muted small">{s.reason}</div>
                      <div className="row">
                        <button className="btn btn-small" disabled={busy} onClick={() => act(`/links/${s.link_id}`, { action: "confirm" })}>
                          Link
                        </button>
                        <button className="btn btn-small btn-ghost" disabled={busy} onClick={() => act(`/links/${s.link_id}`, { action: "dismiss" })}>
                          Dismiss
                        </button>
                      </div>
                    </li>
                  ))}
                </ul>
              </>
            )}
          </div>

        </aside>
      </div>
    </div>
  );
}

function CaseList({ items, showBooking = false }: { items: TicketDetail["case"]; showBooking?: boolean }) {
  const href = useContext(CaseHref);
  return (
    <ul className="links">
      {items.map((c) => (
        <li key={c.id}>
          <Link to={href(c.id)}>#{c.id}</Link> {c.title}
          <div className="muted small">
            {showBooking && c.tboh && `TBOH ${c.tboh} · `}
            {c.intent_label} · {fmt(c.created_at)} · <StatusPill s={c.status} />
          </div>
        </li>
      ))}
    </ul>
  );
}

type Act = (path: string, body?: unknown, method?: string, idempotencyKey?: string) => Promise<boolean>;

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
  const agents = useApi<Agent[]>(workable ? "/agents" : null);
  const others = (agents.data ?? []).filter((a) => a.role === "agent" && a.id !== t.assignee_id);
  return (
    <div className="card">
      <h3>Ownership</h3>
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
        <div className="row">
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
      {workable && others.length > 0 && (
        <select
          className="transfer"
          value=""
          disabled={busy}
          onChange={(e) => e.target.value && act("/assign", { assignee_id: Number(e.target.value) })}
          aria-label="Transfer to"
        >
          <option value="">Transfer to…</option>
          {others.map((a) => (
            <option key={a.id} value={a.id}>
              {a.name} · {a.regions.join("/")} · {a.load}/{a.capacity}
              {a.available ? "" : " · unavailable"}
            </option>
          ))}
        </select>
      )}
    </div>
  );
}

function Actions({ t, busy, act }: { t: TicketDetail; busy: boolean; act: Act }) {
  const [mode, setMode] = useState<"escalate" | "deescalate" | null>(null);
  const [text, setText] = useState("");

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const ok =
      mode === "escalate"
        ? await act("/escalate", { reason: text })
        : await act("/deescalate", { note: text });
    if (ok) {
      setMode(null);
      setText("");
    }
  };

  return (
    <div className="card">
      <h3>Actions</h3>
      <div className="row wrap">
        {t.allowed_transitions.map((s) => (
          <button key={s} className="btn btn-small" disabled={busy} onClick={() => act("", { status: s }, "PATCH")}>
            {STATUS_ACTION[s] ?? s}
          </button>
        ))}
      </div>
      {t.can_escalate && mode === null && (
        <button className="btn btn-danger btn-block" disabled={busy} onClick={() => setMode("escalate")}>
          Escalate to Escalation Manager
        </button>
      )}
      {t.can_deescalate && mode === null && (
        <button className="btn btn-block" disabled={busy} onClick={() => setMode("deescalate")}>
          Return to agent queue
        </button>
      )}
      {mode && (
        <form onSubmit={submit} className="form">
          <label>
            {mode === "escalate" ? "Why does this need an Escalation Manager?" : "Note for the agent"}
            <textarea value={text} onChange={(e) => setText(e.target.value)} rows={3} minLength={3} required autoFocus />
          </label>
          <div className="row">
            <button className={`btn ${mode === "escalate" ? "btn-danger" : "btn-primary"}`} disabled={busy}>
              {mode === "escalate" ? "Escalate" : "Return"}
            </button>
            <button type="button" className="btn btn-ghost" onClick={() => setMode(null)}>
              Cancel
            </button>
          </div>
        </form>
      )}
    </div>
  );
}

function Conversation({
  t,
  staff,
  busy,
  onSend,
  now,
}: {
  t: TicketDetail;
  staff: boolean;
  busy: boolean;
  onSend: (body: string, visibility: "external" | "internal", key: string) => Promise<boolean>;
  now: number;
}) {
  const [body, setBody] = useState("");
  const [visibility, setVisibility] = useState<"external" | "internal">("external");
  const [key, setKey] = useState(newKey); // one key per draft: retries and double-clicks post once
  useEffect(() => setKey(newKey()), [body, visibility]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (await onSend(body, visibility, key)) {
      setBody("");
      setKey(newKey());
    }
  };

  return (
    <div className="card">
      <h3>Conversation</h3>
      {t.comments.length === 0 && <p className="muted small">No replies yet.</p>}
      <ul className="comments">
        {t.comments.map((c) => (
          <li key={c.id} className={c.visibility === "internal" ? "comment internal" : "comment"}>
            <div className="comment-head">
              <strong>{c.author_label}</strong>
              {c.visibility === "internal" && <span className="pill pill-internal">Internal note</span>}
              <span className="muted small">{ago(c.at, now)}</span>
            </div>
            <p className="pre">{c.body}</p>
          </li>
        ))}
      </ul>
      {t.status !== "closed" && (
        <form onSubmit={submit} className="form">
          {staff && (
            <div className="toggle" role="radiogroup" aria-label="Reply type">
              <button type="button" className={visibility === "external" ? "on" : ""} onClick={() => setVisibility("external")}>
                Reply to agency
              </button>
              <button type="button" className={visibility === "internal" ? "on" : ""} onClick={() => setVisibility("internal")}>
                Internal note
              </button>
            </div>
          )}
          <textarea
            value={body}
            onChange={(e) => setBody(e.target.value)}
            rows={3}
            placeholder={visibility === "internal" ? "Only TBO staff will see this" : "Visible to the agency"}
            className={visibility === "internal" ? "internal" : ""}
            required
          />
          <div>
            <button className="btn btn-primary" disabled={busy || !body.trim()}>
              {visibility === "internal" ? "Add note" : "Send reply"}
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
