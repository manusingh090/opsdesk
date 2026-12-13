import { useMemo, useRef, useState, type DragEvent } from "react";
import { Link } from "react-router-dom";
import { api, useApi } from "../api/client";
import type { Agent, TicketSummary } from "../api/types";
import { useLiveReload, usePollMs } from "../app/live";
import { ErrorBox, Loading, PriorityPill, liveSla, useNow } from "../components/ui";

const HOUR = 3600;
const WORKABLE = new Set(["new", "open", "pending"]); // the assign API refuses escalated tickets

type Filter = "all" | "unassigned" | "escalated" | "p1";
const FILTERS: { key: Filter; label: string; test: (t: TicketSummary) => boolean }[] = [
  { key: "all", label: "All", test: () => true },
  { key: "unassigned", label: "Unassigned", test: (t) => t.assignee_id === null },
  { key: "escalated", label: "Escalated", test: (t) => t.status === "escalated" },
  { key: "p1", label: "P1 only", test: (t) => t.priority === "P1" },
];

/** Seconds left on the SLA right now; null when the ticket has no SLA clock. */
function left(t: TicketSummary, now: number): number | null {
  return t.sla.due_at ? (Date.parse(t.sla.due_at) - now) / 1000 : null;
}

const BANDS: { name: string; tone: string; test: (s: number | null) => boolean }[] = [
  { name: "Breached", tone: "breached", test: (s) => s !== null && s <= 0 },
  { name: "Under 1 hour", tone: "at_risk", test: (s) => s !== null && s > 0 && s < HOUR },
  { name: "Today", tone: "", test: (s) => s !== null && s >= HOUR && s < 8 * HOUR },
  { name: "Later", tone: "", test: (s) => s !== null && s >= 8 * HOUR },
  { name: "No SLA", tone: "", test: (s) => s === null },
];

interface Toast {
  msg: string;
  undo?: () => void;
}

/**
 * The desk at a glance: open tickets in columns by SLA time left, the team's load against
 * capacity above them. Drag a ticket onto a person (or use the side panel, which works by
 * keyboard) to assign it. Every assignment can be undone from the toast.
 */
export default function BoardPage() {
  const now = useNow(15_000);
  const tickets = useApi<{ items: TicketSummary[]; total: number }>("/tickets?view=open&limit=500", usePollMs());
  const agents = useApi<Agent[]>("/agents", usePollMs());
  useLiveReload(() => {
    tickets.reload();
    agents.reload();
  }, (ev) => ev.type === "ticket");
  const [filter, setFilter] = useState<Filter>("all");
  const [selId, setSelId] = useState<number | null>(null);
  const [hot, setHot] = useState<number | null>(null); // person being dragged over
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<Toast | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const dragId = useRef<number | null>(null);

  const all = tickets.data?.items ?? [];
  const team = agents.data ?? [];
  const sel = all.find((t) => t.id === selId) ?? null;

  const show = (t: Toast) => {
    window.clearTimeout(timer.current);
    setToast(t);
    timer.current = window.setTimeout(() => setToast(null), 10000);
  };

  const assign = async (t: TicketSummary, to: Agent | null, isUndo = false) => {
    if (busy || (to?.id ?? null) === t.assignee_id) return;
    if (!WORKABLE.has(t.status)) {
      show({ msg: `#${t.id} is ${t.status}; an EM handles it, so it can't be moved here.` });
      return;
    }
    const before = t.assignee_id;
    const beforeAgent = team.find((a) => a.id === before) ?? null;
    setBusy(true);
    try {
      await api(`/tickets/${t.id}/assign`, { method: "POST", body: { assignee_id: to?.id ?? null } });
      tickets.reload();
      agents.reload();
      if (isUndo) {
        show({ msg: `Undone: #${t.id} is back with ${to?.name ?? "nobody (triage)"}` });
      } else {
        const over = to && to.load + 1 > to.capacity ? ` (now ${to.load + 1} of ${to.capacity}, over capacity)` : "";
        const away = to && (!to.on_shift || !to.available) ? " (not on shift right now)" : "";
        show({
          msg: to ? `#${t.id} assigned to ${to.name}${over}${away}` : `#${t.id} unassigned, back to triage`,
          undo: () => assign({ ...t, assignee_id: to?.id ?? null }, beforeAgent, true),
        });
      }
    } catch (e) {
      show({ msg: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };

  const shown = all.filter(FILTERS.find((f) => f.key === filter)!.test);
  const cols = useMemo(
    () =>
      BANDS.map((b) => {
        const items = shown
          .filter((t) => b.test(left(t, now)))
          .sort((a, c) => (left(a, now) ?? Infinity) - (left(c, now) ?? Infinity));
        return { ...b, items };
      }).filter((c) => c.name !== "No SLA" || c.items.length > 0),
    [shown, now],
  );

  if (tickets.error) return <ErrorBox message={tickets.error} onRetry={tickets.reload} />;
  if (!tickets.data || !agents.data) return <Loading />;

  const breached = all.filter((t) => (left(t, now) ?? 1) <= 0).length;
  const soon = all.filter((t) => {
    const s = left(t, now);
    return s !== null && s > 0 && s < HOUR;
  }).length;
  const unassigned = all.filter((t) => t.assignee_id === null).length;

  const drop = (a: Agent) => (e: DragEvent) => {
    e.preventDefault();
    setHot(null);
    const id = Number(e.dataTransfer.getData("text/plain")) || dragId.current;
    const t = all.find((x) => x.id === id);
    if (t) assign(t, a);
  };

  return (
    <div className="board">
      <div className="board-head">
        <div>
          <h1>Desk right now</h1>
          <p className="muted small">
            {all.length} open · {breached} past SLA · {soon} due within the hour · {unassigned} with no owner
          </p>
        </div>
        <div className="board-filters" role="group" aria-label="Filter tickets">
          {FILTERS.map((f) => (
            <button
              key={f.key}
              type="button"
              className={`chip${filter === f.key ? " on" : ""}`}
              aria-pressed={filter === f.key}
              onClick={() => setFilter(f.key)}
            >
              {f.label} · {all.filter(f.test).length}
            </button>
          ))}
        </div>
      </div>

      <section aria-label="Team">
        <p className="muted small board-hint">Team · drag a ticket onto a person to assign it</p>
        <div className="board-team">
          {team.map((a) => {
            const full = a.load >= a.capacity;
            const off = !a.on_shift || !a.available;
            return (
              <div
                key={a.id}
                className={`person${hot === a.id ? " hot" : ""}${off ? " off" : ""}`}
                onDragOver={(e) => {
                  e.preventDefault();
                  if (hot !== a.id) setHot(a.id);
                }}
                onDragLeave={() => hot === a.id && setHot(null)}
                onDrop={drop(a)}
              >
                <div className="person-top">
                  <span className="person-name" title={a.name}>{a.name}</span>
                  <span className={`person-load${a.load > a.capacity ? " over" : full ? " full" : ""}`}>
                    {a.load}/{a.capacity}
                  </span>
                </div>
                <div className="loadbar" aria-hidden="true">
                  <span
                    className={a.load > a.capacity ? "x" : full ? "w" : "f"}
                    style={{ width: `${Math.min(100, a.capacity ? (a.load / a.capacity) * 100 : 100)}%` }}
                  />
                </div>
                <span className="muted small">
                  {a.role === "em" ? "Escalation manager" : "Agent"}
                  {off ? " · off shift" : ""}
                </span>
              </div>
            );
          })}
        </div>
      </section>

      <div className="board-body">
        <div className="board-cols">
          {cols.map((c) => (
            <section key={c.name} className="board-col" aria-label={c.name}>
              <div className="board-col-head">
                <span className={c.tone ? `tone-${c.tone}` : ""}>{c.name}</span>
                <span className="muted small">{c.items.length}</span>
              </div>
              {c.items.length === 0 && <p className="muted small board-empty">Nothing here</p>}
              {c.items.map((t) => {
                const sla = liveSla(t.sla, t.created_at, t.status, now);
                const movable = WORKABLE.has(t.status);
                return (
                  <button
                    key={t.id}
                    type="button"
                    className={`board-card${t.id === selId ? " sel" : ""}`}
                    draggable={movable}
                    onDragStart={(e) => {
                      dragId.current = t.id;
                      e.dataTransfer.setData("text/plain", String(t.id));
                      e.dataTransfer.effectAllowed = "move";
                    }}
                    onDragEnd={() => {
                      dragId.current = null;
                      setHot(null);
                    }}
                    onClick={() => setSelId(t.id === selId ? null : t.id)}
                    aria-pressed={t.id === selId}
                  >
                    <span className="board-card-top">
                      <PriorityPill p={t.priority} />
                      {t.status === "escalated" && <span className="pill pill-status-escalated">EM</span>}
                      <span className={`sla sla-${sla.state} push-right`}>{sla.text}</span>
                    </span>
                    <span className="board-card-title">
                      #{t.id} {t.title}
                    </span>
                    <span className="muted small board-card-foot">
                      <span>{t.agency_name}</span>
                      <span className="push-right">{t.assignee_name ?? "Unassigned"}</span>
                    </span>
                  </button>
                );
              })}
            </section>
          ))}
        </div>

        {sel && (
          <aside className="card board-side" aria-label="Selected ticket">
            <div className="row">
              <PriorityPill p={sel.priority} />
              <span className="muted small">
                #{sel.id}
                {sel.tboh ? ` · TBOH ${sel.tboh}` : ""}
              </span>
              <button type="button" className="btn btn-ghost btn-small push-right" onClick={() => setSelId(null)} aria-label="Close details">
                Close
              </button>
            </div>
            <h2>{sel.title}</h2>
            <dl className="board-facts">
              <dt>Agency</dt>
              <dd>{sel.agency_name}</dd>
              <dt>SLA</dt>
              <dd>{liveSla(sel.sla, sel.created_at, sel.status, now).text}</dd>
              <dt>Status</dt>
              <dd>{sel.status}</dd>
              <dt>Owner</dt>
              <dd>{sel.assignee_name ?? "Unassigned"}</dd>
            </dl>
            {WORKABLE.has(sel.status) ? (
              <div className="board-assign">
                <p className="muted small">Assign to</p>
                {team.map((a) => (
                  <button
                    key={a.id}
                    type="button"
                    className={`opt${sel.assignee_id === a.id ? " on" : ""}`}
                    disabled={busy}
                    onClick={() => assign(sel, a)}
                  >
                    <span>{a.name}</span>
                    <span className="muted small">
                      {a.load} of {a.capacity}
                      {!a.on_shift || !a.available ? " · off shift" : ""}
                    </span>
                  </button>
                ))}
                <button type="button" className={`opt${sel.assignee_id === null ? " on" : ""}`} disabled={busy} onClick={() => assign(sel, null)}>
                  <span>Unassigned</span>
                  <span className="muted small">back to triage</span>
                </button>
              </div>
            ) : (
              <p className="muted small">Escalated tickets are handled by an EM and can't be reassigned here.</p>
            )}
            <Link className="btn btn-primary" to={`/tickets/${sel.id}`}>
              Open ticket
            </Link>
          </aside>
        )}
      </div>

      {toast && (
        <div className="toast" role="status">
          <span>{toast.msg}</span>
          {toast.undo && (
            <button
              type="button"
              className="btn btn-small"
              onClick={() => {
                const u = toast.undo!;
                setToast(null);
                u();
              }}
            >
              Undo
            </button>
          )}
        </div>
      )}
    </div>
  );
}
