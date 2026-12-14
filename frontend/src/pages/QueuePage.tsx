import { useEffect, useState } from "react";
import { TierBadge } from "../components/Tier";
import { Link, useNavigate, useOutletContext, useParams, useSearchParams } from "react-router-dom";
import { useApi } from "../api/client";
import { useAuth } from "../app/auth";
import { useLiveReload, usePollMs } from "../app/live";
import { useShortcuts } from "../app/shortcuts";
import { MoneyBadge } from "../components/Money";
import { EtaLine } from "../components/Eta";
import { Empty, ErrorBox, Loading, PriorityPill, SlaBadge, StatusPill, ago, fmt, liveSla, useNow } from "../components/ui";
import { Icon } from "../components/icons";
import { groupByBooking } from "./queueGroups";
import { TicketView } from "./ticket/TicketPage";
import type { Meta, TicketSummary } from "../api/types";

const HINTS: Record<string, string> = {
  mine: "Tickets you own, most urgent travel deadline first.",
  triage: "Unassigned tickets. Auto-route them or pick one up.",
  at_risk: "Under 2 hours left, or 70% of the window used. Breaches auto-escalate.",
  open: "Every active ticket, sorted by travel deadline, not FIFO.",
  escalations: "Escalated to an Escalation Manager, by hand or by the SLA monitor.",
  all: "Newest first.",
};

type Quick = "all" | "p1" | "at_risk";

/** "Layla Haddad (EM, Middle East)" reads as "Layla Haddad" in a narrow list. */
const shortName = (name: string) => name.replace(/\s*\(.*\)$/, "");

export default function QueuePage() {
  const { view = "open" } = useParams();
  const { user } = useAuth();
  const { reloadStats } = useOutletContext<{ reloadStats: () => void }>();
  const meta = useApi<Meta>("/meta");
  const now = useNow();
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const selected = Number(params.get("t")) || null;
  const [region, setRegion] = useState("");
  const [intent, setIntent] = useState("");
  const [priority, setPriority] = useState("");
  const [quick, setQuick] = useState<Quick>("all");
  const [sortBy, setSortBy] = useState<"urgency" | "money">("urgency");

  // "All open" and "All tickets" are one list with a switch: history stays out of the way unless asked for.
  const isRequester = user?.role === "requester";
  const historyView = view === "open" || view === "all" || isRequester;
  const [includeDone, setIncludeDone] = useState(view === "all" && !isRequester);
  useEffect(() => setIncludeDone(view === "all" && !isRequester), [view, isRequester]);
  const listView = historyView ? (includeDone ? "all" : "open") : view;

  const apiParams = new URLSearchParams({ view: listView, limit: "200" });
  if (historyView && !includeDone) apiParams.set("active_only", "true");
  if (region) apiParams.set("region", region);
  if (intent) apiParams.set("intent", intent);
  const pri = quick === "p1" ? "P1" : priority;
  if (pri) apiParams.set("priority", pri);
  if (q) apiParams.set("q", q);
  if (sortBy === "money") apiParams.set("sort", "money");
  const page = useApi<{ items: TicketSummary[]; total: number }>(`/tickets?${apiParams}`, usePollMs());
  useLiveReload(page.reload, (ev) => ev.type === "ticket" || ev.type === "reminders");

  useEffect(() => {
    if (page.data) reloadStats();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [page.data]);

  const items = (page.data?.items ?? []).filter((t) => {
    if (quick !== "at_risk") return true;
    const state = liveSla(t.sla, t.created_at, t.status, now).state;
    return state === "at_risk" || state === "breached";
  });
  const groups = groupByBooking(items);
  const [open, setOpen] = useState<Set<string>>(new Set());
  const toggle = (key: string) =>
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });

  const hrefFor = (id: number) => {
    const next = new URLSearchParams(params);
    next.set("t", String(id));
    return `?${next}`;
  };
  // j/k walk the list in the order shown, stepping into folded booking groups (the effect below unfolds them).
  const navigate = useNavigate();
  const order = groups.flatMap((g) => [g.lead, ...g.rest]).map((t) => t.id);
  const step = (by: 1 | -1) => {
    if (order.length === 0) return;
    const at = selected ? order.indexOf(selected) : -1;
    const next = at === -1 ? order[by === 1 ? 0 : order.length - 1] : order[Math.min(order.length - 1, Math.max(0, at + by))];
    if (next === selected) return;
    const p = new URLSearchParams(params);
    p.set("t", String(next));
    setParams(p, { replace: true });
  };
  useShortcuts("Queue", [
    { keys: ["j"], label: "Next ticket", run: () => step(1) },
    { keys: ["k"], label: "Previous ticket", run: () => step(-1) },
    { keys: ["o", "Enter"], label: "Open the selected ticket on its own page", run: () => selected && navigate(`/tickets/${selected}`) },
  ]);

  const clearSelection = () => {
    const next = new URLSearchParams(params);
    next.delete("t");
    setParams(next);
  };

  // Open the selected ticket's booking group if it is folded, then bring its card into view
  // (for example after a refresh or a shared link).
  const loaded = !!page.data;
  const selectedGroup = selected ? groups.find((g) => g.rest.some((t) => t.id === selected))?.key : undefined;
  useEffect(() => {
    if (selectedGroup) setOpen((prev) => (prev.has(selectedGroup) ? prev : new Set(prev).add(selectedGroup)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedGroup, selected]);
  useEffect(() => {
    if (loaded && selected) document.querySelector(".qcard.active")?.scrollIntoView({ block: "nearest" });
  }, [loaded, selected, selectedGroup]);

  const filtered = region || intent || priority || q || quick !== "all";
  const moreFilters = [region, intent, priority].filter(Boolean).length;
  const showOwner = view !== "mine" || isRequester;

  function card(t: TicketSummary, more: { count: number; open: boolean; toggle: () => void } | null, child = false) {
    const active = t.id === selected;
    return (
      <li key={t.id} className={`qcard${active ? " active" : ""}${child ? " child" : ""}`}>
        <Link to={hrefFor(t.id)} className="qcard-link" aria-current={active ? "true" : undefined}>
          <div className="qcard-top">
            <span className="qcard-id tabular">#{t.id}</span>
            <PriorityPill p={t.priority} />
            {t.status === "escalated" && !isRequester ? (
              <span className="tag-em" title="Escalated to an Escalation Manager">
                EM
              </span>
            ) : (
              t.status !== "open" && <StatusPill s={t.status} />
            )}
            {t.channel === "email" && (
              <span className="muted" title="Arrived by email">
                <Icon name="mail" size={12} />
              </span>
            )}
            {t.channel === "proactive" && (
              <span className="proactive-mark" title="Opened by OpsDesk before the agency got in touch">
                <Icon name="zap" size={12} /> Proactive
              </span>
            )}
            {t.my_reminder_at && (
              <span title={`Your reminder: ${fmt(t.my_reminder_at)}`} aria-label={`Your reminder at ${fmt(t.my_reminder_at)}`}>
                <Icon name="bell" size={12} className="teal" />
              </span>
            )}
            <span className="push-right">
              <SlaBadge sla={t.sla} createdAt={t.created_at} status={t.status} now={now} />
            </span>
          </div>
          <div className="qcard-title">{t.title}</div>
          <div className="qcard-sub">
            {!isRequester && <TierBadge tier={t.agency_tier} quiet />}{" "}
            {[isRequester ? null : t.agency_name, t.intent_label, ago(t.created_at, now)].filter(Boolean).join(" · ")}
          </div>
          {isRequester && <EtaLine eta={t.eta} />}
          <div className="qcard-foot">
            {t.tboh ? <span className="tboh">{t.tboh}</span> : <span className="muted">No TBOH</span>}
            <MoneyBadge m={t.money} />
            {showOwner && <span className="qcard-owner">{t.assignee_name ? shortName(t.assignee_name) : "Unassigned"}</span>}
          </div>
        </Link>
        {more && (
          <button
            type="button"
            className="group-toggle"
            aria-expanded={more.open}
            onClick={more.toggle}
            title="Other active tickets from this agency on the same booking"
          >
            <Icon name="link" size={12} /> {more.open ? `Hide ${more.count}` : `+${more.count} on this booking`}
          </button>
        )}
      </li>
    );
  }

  return (
    <div className={`split${selected ? " has-selection" : ""}`}>
      <section className="list-pane" aria-label="Tickets">
        <div className="list-strip">
          <div className="pills" role="radiogroup" aria-label="Quick filter">
            {(
              [
                ["all", "All"],
                ["p1", "P1"],
                ["at_risk", "At risk"],
              ] as const
            ).map(([k, label]) => (
              <button key={k} type="button" role="radio" aria-checked={quick === k} className={quick === k ? "on" : ""} onClick={() => setQuick(k)}>
                {label}
              </button>
            ))}
          </div>
          <select
            className="sort-select"
            value={sortBy}
            onChange={(e) => setSortBy(e.target.value as "urgency" | "money")}
            aria-label="Sort tickets"
          >
            <option value="urgency">Sort: deadline</option>
            <option value="money">Sort: money at stake</option>
          </select>
          <span className="muted small tabular">
            {page.data ? `${items.length} ${items.length === 1 ? "ticket" : "tickets"}` : ""}
          </span>
        </div>
        <details className="list-filters">
          <summary className="small">
            Filters{moreFilters > 0 && <span className="count"> {moreFilters}</span>}
            {historyView && includeDone && <span className="muted"> · including resolved</span>}
          </summary>
          <div className="list-filters-body">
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
            <select value={priority} disabled={quick === "p1"} onChange={(e) => setPriority(e.target.value)} aria-label="Priority">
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
            <p className="muted small">{HINTS[listView] ?? HINTS.open}</p>
          </div>
        </details>
        {q && (
          <div className="list-note small">
            Searching “{q}”
            <button
              type="button"
              className="linkish push-right"
              onClick={() => {
                const next = new URLSearchParams(params);
                next.delete("q");
                setParams(next);
              }}
            >
              Clear
            </button>
          </div>
        )}

        <div className="list-scroll">
          {page.loading && !page.data && <Loading />}
          {page.error && <ErrorBox message={page.error} onRetry={page.reload} />}
          {page.data && items.length === 0 && (
            <Empty title={filtered ? "No tickets match" : "Nothing here right now"}>
              {filtered ? "Clear a filter or the search to see more." : listView === "triage" ? "Every ticket has an owner." : null}
            </Empty>
          )}
          <ul className="qlist">
            {groups.flatMap((g) => [
              card(g.lead, g.rest.length > 0 ? { count: g.rest.length, open: open.has(g.key), toggle: () => toggle(g.key) } : null),
              ...(open.has(g.key) ? g.rest.map((t) => card(t, null, true)) : []),
            ])}
          </ul>
        </div>
      </section>

      <section className="detail-pane" aria-label="Selected case">
        {selected ? (
          <>
            <div className="detail-bar">
              <button type="button" className="linkish small back" onClick={clearSelection}>
                <Icon name="back" size={14} /> Back to queue
              </button>
              <Link to={`/tickets/${selected}`} className="small push-right" title="Open this case on its own page">
                <Icon name="expand" size={12} /> Full page
              </Link>
            </div>
            <TicketView key={selected} id={selected} hrefFor={hrefFor} />
          </>
        ) : (
          <div className="detail-empty">
            <Icon name="inbox" size={22} />
            <div>Select a case from the queue</div>
          </div>
        )}
      </section>
    </div>
  );
}
