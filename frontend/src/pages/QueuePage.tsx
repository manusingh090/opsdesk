import { Fragment, useEffect, useState } from "react";
import { Link, useOutletContext, useParams } from "react-router-dom";
import { useApi } from "../api";
import { useAuth } from "../auth";
import { useLiveReload, usePollMs } from "../live";
import { Empty, ErrorBox, Loading, PriorityPill, SlaBadge, StatusPill, ago, useNow } from "../components/ui";
import { groupByBooking } from "../queueGroups";
import type { Meta, TicketSummary } from "../types";

const TITLES: Record<string, { title: string; hint: string }> = {
  mine: { title: "My queue", hint: "Tickets you own, most urgent travel deadline first." },
  triage: { title: "Triage", hint: "Unassigned tickets. Auto-route them or pick one up." },
  at_risk: { title: "SLA at risk", hint: "Under 2 hours left, or 70% of the window used. Breaches auto-escalate." },
  open: { title: "All open", hint: "Every active ticket across regions, sorted by travel deadline, not FIFO." },
  escalations: { title: "Escalation queue", hint: "Escalated to an Escalation Manager, by hand or by the SLA monitor." },
  all: { title: "All tickets", hint: "Newest first." },
};

export default function QueuePage() {
  const { view = "open" } = useParams();
  const { user } = useAuth();
  const { reloadStats } = useOutletContext<{ reloadStats: () => void }>();
  const meta = useApi<Meta>("/meta");
  const now = useNow();
  const [region, setRegion] = useState("");
  const [intent, setIntent] = useState("");
  const [priority, setPriority] = useState("");
  const [q, setQ] = useState("");
  const [debouncedQ, setDebouncedQ] = useState("");

  useEffect(() => {
    const id = window.setTimeout(() => setDebouncedQ(q.trim()), 300);
    return () => window.clearTimeout(id);
  }, [q]);

  // "All open" and "All tickets" are one list with a switch: history stays out of the way unless asked for.
  const historyView = view === "open" || view === "all" || user?.role === "requester";
  const [includeDone, setIncludeDone] = useState(view === "all" && user?.role !== "requester");
  useEffect(() => setIncludeDone(view === "all" && user?.role !== "requester"), [view, user?.role]);
  const listView = historyView ? (includeDone ? "all" : "open") : view;

  const params = new URLSearchParams({ view: listView, limit: "200" });
  if (historyView && !includeDone) params.set("active_only", "true");
  if (region) params.set("region", region);
  if (intent) params.set("intent", intent);
  if (priority) params.set("priority", priority);
  if (debouncedQ) params.set("q", debouncedQ);
  const page = useApi<{ items: TicketSummary[]; total: number }>(`/tickets?${params}`, usePollMs());
  useLiveReload(page.reload, (ev) => ev.type === "ticket");

  useEffect(() => {
    if (page.data) reloadStats();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [page.data]);

  const isRequester = user?.role === "requester";
  const heading = isRequester
    ? { title: `${user?.agency_name ?? "Our"} tickets`, hint: "Every ticket raised by your agency." }
    : TITLES[listView] ?? TITLES.open;
  const filtered = region || intent || priority || debouncedQ;
  const groups = page.data ? groupByBooking(page.data.items) : [];
  const [open, setOpen] = useState<Set<string>>(new Set());
  const toggle = (key: string) =>
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });

  const showOwner = view !== "mine" || isRequester;

  function row(t: TicketSummary, more: { count: number; open: boolean; toggle: () => void } | null, child = false) {
    const context = [`#${t.id}`, isRequester ? null : t.agency_name, t.tboh ? `TBOH ${t.tboh}` : null, ago(t.created_at, now)];
    return (
      <tr key={t.id} className={child ? "queue-child" : undefined}>
        <td>
          <Link to={`/tickets/${t.id}`} className="ticket-title">
            {t.title}
          </Link>
          {t.channel === "email" && (
            <span className="muted small" title="Arrived by email">
              {" "}
              ✉
            </span>
          )}
          {more && (
            <button
              type="button"
              className="group-toggle"
              aria-expanded={more.open}
              onClick={more.toggle}
              title="Other active tickets from this agency on the same booking"
            >
              {more.open ? `Hide ${more.count}` : `+${more.count} on this booking`}
            </button>
          )}
          <div className="muted small">{context.filter(Boolean).join(" · ")}</div>
        </td>
        <td>{t.intent_label ?? "—"}</td>
        <td>
          <PriorityPill p={t.priority} />
        </td>
        <td>
          <SlaBadge sla={t.sla} createdAt={t.created_at} status={t.status} now={now} />
        </td>
        <td>
          <StatusPill s={t.status} />
        </td>
        {showOwner && <td>{t.assignee_name ?? <span className="muted">Unassigned</span>}</td>}
      </tr>
    );
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>{heading.title}</h1>
          <p className="muted">{heading.hint}</p>
        </div>
        {isRequester && (
          <Link to="/new" className="btn btn-primary">
            New ticket
          </Link>
        )}
      </header>

      <div className="filters">
        <input placeholder="Search title or TBOH…" value={q} onChange={(e) => setQ(e.target.value)} />
        {!isRequester && (
          <select value={region} onChange={(e) => setRegion(e.target.value)} aria-label="Region">
            <option value="">All regions</option>
            {meta.data?.regions.map((r) => (
              <option key={r.code} value={r.code}>
                {r.label}
              </option>
            ))}
          </select>
        )}
        <select value={intent} onChange={(e) => setIntent(e.target.value)} aria-label="Intent">
          <option value="">All intents</option>
          {meta.data?.intents.map((i) => (
            <option key={i.key} value={i.key}>
              {i.label}
            </option>
          ))}
        </select>
        <select value={priority} onChange={(e) => setPriority(e.target.value)} aria-label="Priority">
          <option value="">All priorities</option>
          {meta.data?.priorities.map((p) => (
            <option key={p}>{p}</option>
          ))}
        </select>
        {historyView && (
          <label className="check small">
            <input type="checkbox" checked={includeDone} onChange={(e) => setIncludeDone(e.target.checked)} /> Include resolved and closed
          </label>
        )}
        {page.data && <span className="muted small">{page.data.total} tickets</span>}
      </div>

      {page.loading && !page.data && <Loading />}
      {page.error && <ErrorBox message={page.error} onRetry={page.reload} />}
      {page.data && page.data.items.length === 0 && (
        <Empty title={filtered ? "No tickets match these filters" : "Nothing here right now"}>
          {filtered ? "Clear a filter to see more." : listView === "triage" ? "Every ticket has an owner." : null}
        </Empty>
      )}
      {page.data && page.data.items.length > 0 && (
        <table className="queue">
          <thead>
            <tr>
              <th>Ticket</th>
              <th>Intent</th>
              <th>Pri</th>
              <th>Travel clock</th>
              <th>Status</th>
              {showOwner && <th>Owner</th>}
            </tr>
          </thead>
          <tbody>
            {groups.map((g) => (
              <Fragment key={g.key}>
                {row(g.lead, g.rest.length > 0 ? { count: g.rest.length, open: open.has(g.key), toggle: () => toggle(g.key) } : null)}
                {open.has(g.key) && g.rest.map((t) => row(t, null, true))}
              </Fragment>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
