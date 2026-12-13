import { useState } from "react";
import { Link } from "react-router-dom";
import { api, useApi } from "../api/client";
import { useAuth } from "../app/auth";
import { useLiveReload } from "../app/live";
import { ErrorBox, Loading, PriorityPill, StatusPill, duration } from "../components/ui";

interface BriefTicket {
  id: number;
  title: string;
  status: string;
  priority: string;
  agency: string | null;
  assignee: string | null;
}

interface Card {
  id: string;
  level: "urgent" | "today" | "week";
  title: string;
  evidence: string;
  tickets: BriefTicket[];
  moves: BriefTicket[];
  move_to?: { id: number; name: string };
}

interface Briefing {
  at: string;
  numbers: {
    created: number;
    resolved: number;
    resolved_same_day_last_week: number;
    met_sla_rate: number | null;
    first_reply_median_seconds: number | null;
    past_sla_now: number;
  };
  cards: Card[];
  agencies: { id: number; name: string; this_week: number; last_week: number; top_issue: string | null }[];
}

const LEVEL = { urgent: { label: "Urgent", kind: "p1" }, today: { label: "Today", kind: "p2" }, week: { label: "This week", kind: "status-pending" } };
const DISMISS_KEY = "opsdesk:briefing-dismissed";

/** Cards dismissed today, by this viewer in this browser. A convenience only: tomorrow they can come back. */
function dismissedToday(): Set<string> {
  try {
    const saved = JSON.parse(localStorage.getItem(DISMISS_KEY) ?? "null") as { day: string; ids: string[] } | null;
    return new Set(saved && saved.day === new Date().toDateString() ? saved.ids : []);
  } catch {
    return new Set();
  }
}

function greeting(now: Date): string {
  const h = now.getHours();
  return h < 12 ? "Good morning" : h < 18 ? "Good afternoon" : "Good evening";
}

/**
 * Morning briefing for ops leads and EMs: the last 24 hours in numbers and the few things
 * that need a decision. Every action is one OpsDesk can do (assign, open); there is no shift
 * cover card yet, because OpsDesk has no rotas to reason about.
 */
export default function BriefingPage() {
  const { user } = useAuth();
  const data = useApi<Briefing>("/briefing");
  useLiveReload(data.reload, (ev) => ev.type === "ticket");
  const [hidden, setHidden] = useState<Set<string>>(dismissedToday);
  const [done, setDone] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);

  const dismiss = (id: string) => {
    const next = new Set(hidden).add(id);
    setHidden(next);
    try {
      localStorage.setItem(DISMISS_KEY, JSON.stringify({ day: new Date().toDateString(), ids: [...next] }));
    } catch {
      /* private mode: dismissal lasts until reload */
    }
  };

  const move = async (c: Card) => {
    if (!c.move_to) return;
    setBusy(c.id);
    const moved: number[] = [];
    try {
      for (const t of c.moves) {
        await api(`/tickets/${t.id}/assign`, { method: "POST", body: { assignee_id: c.move_to.id } });
        moved.push(t.id);
      }
      setDone((d) => ({ ...d, [c.id]: `Moved ${moved.map((id) => `#${id}`).join(", ")} to ${c.move_to!.name}.` }));
    } catch (e) {
      const prefix = moved.length ? `Moved ${moved.map((id) => `#${id}`).join(", ")}, then stopped: ` : "";
      setDone((d) => ({ ...d, [c.id]: prefix + (e as Error).message }));
    } finally {
      setBusy(null);
      data.reload();
    }
  };

  if (data.error) return <ErrorBox message={data.error} onRetry={data.reload} />;
  if (!data.data) return <Loading />;
  const b = data.data;
  const n = b.numbers;
  const shown = b.cards.filter((c) => !hidden.has(c.id) || done[c.id]);
  const first = user?.name.replace(/\s*\(.*\)$/, "").split(" ")[0] ?? "";
  const diff = n.resolved - n.resolved_same_day_last_week;

  return (
    <div className="briefing">
      <header>
        <p className="muted small">{new Date(b.at).toLocaleString(undefined, { weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" })}</p>
        <h1>
          {greeting(new Date())}, {first}
        </h1>
        <p className="briefing-lead">
          In the last 24 hours the desk resolved {n.resolved} ticket{n.resolved === 1 ? "" : "s"}
          {n.met_sla_rate !== null ? ` and met SLA on ${Math.round(n.met_sla_rate * 100)}% of them` : ""}.{" "}
          {shown.length ? `${shown.length} thing${shown.length === 1 ? " needs" : "s need"} your attention.` : "Nothing needs a decision from you."}
        </p>
      </header>

      <div className="briefing-body">
        <section className="briefing-cards" aria-label="Needs your decision">
          {Object.entries(done)
            .filter(([id]) => !b.cards.some((c) => c.id === id))
            .map(([id, msg]) => (
              <p key={id} className="card briefing-done" role="status">
                {msg}
              </p>
            ))}
          {shown.length === 0 && <p className="muted card">Nothing to decide right now. Dismissed cards come back tomorrow.</p>}
          {shown.map((c) => (
            <article key={c.id} className="card briefing-card">
              <div className="row briefing-card-head">
                <span className={`pill pill-${LEVEL[c.level].kind}`}>{LEVEL[c.level].label}</span>
                <h2>{c.title}</h2>
              </div>
              <p>{c.evidence}</p>
              {c.tickets.length > 0 && (
                <ul className="briefing-tickets">
                  {c.tickets.map((t) => (
                    <li key={t.id}>
                      <PriorityPill p={t.priority} />
                      <Link to={`/tickets/${t.id}`}>
                        #{t.id} {t.title}
                      </Link>
                      <StatusPill s={t.status} />
                      <span className="muted small">{t.assignee ?? "No owner"}</span>
                    </li>
                  ))}
                </ul>
              )}
              {done[c.id] ? (
                <p className="briefing-done">{done[c.id]}</p>
              ) : (
                <div className="row wrap">
                  {c.moves.length > 0 && c.move_to && (
                    <button type="button" className="btn btn-primary" disabled={busy !== null} onClick={() => move(c)}>
                      {busy === c.id ? "Moving…" : `Move ${c.moves.map((t) => `#${t.id}`).join(", ")} to ${c.move_to.name}`}
                    </button>
                  )}
                  {c.id === "past_sla" && (
                    <Link className="btn" to="/board">
                      Open the urgency board
                    </Link>
                  )}
                  <button type="button" className="btn btn-ghost" onClick={() => dismiss(c.id)}>
                    Dismiss for today
                  </button>
                </div>
              )}
            </article>
          ))}
        </section>

        <aside className="briefing-side">
          <h2>Last 24 hours</h2>
          <div className="briefing-stats">
            <div className="stat">
              <span className="stat-label">Resolved</span>
              <span className="stat-value">{n.resolved}</span>
              <span className="small muted">
                {diff === 0 ? "Same as a week ago" : `${Math.abs(diff)} ${diff > 0 ? "more" : "fewer"} than a week ago`}
              </span>
            </div>
            <div className="stat">
              <span className="stat-label">Met SLA</span>
              <span className="stat-value">{n.met_sla_rate === null ? "None" : `${Math.round(n.met_sla_rate * 100)}%`}</span>
              <span className="small muted">of tickets resolved</span>
            </div>
            <div className="stat">
              <span className="stat-label">First reply, median</span>
              <span className="stat-value">{n.first_reply_median_seconds === null ? "None" : duration(n.first_reply_median_seconds)}</span>
              <span className="small muted">on tickets opened</span>
            </div>
            <div className="stat">
              <span className="stat-label">Past SLA now</span>
              <span className="stat-value">{n.past_sla_now}</span>
              <span className="small muted">{n.created} new tickets</span>
            </div>
          </div>
          <div className="card">
            <h3>Agencies to watch</h3>
            {b.agencies.length === 0 && <p className="muted small">No agency is raising noticeably more tickets than last week.</p>}
            {b.agencies.map((a) => (
              <div key={a.id} className="briefing-agency">
                <strong>{a.name}</strong>
                <span className="muted small">
                  {a.this_week} tickets this week, {a.last_week} the week before
                  {a.top_issue ? `; mostly ${a.top_issue.toLowerCase()}` : ""}
                </span>
              </div>
            ))}
          </div>
        </aside>
      </div>
    </div>
  );
}
