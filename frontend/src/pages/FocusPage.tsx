import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, newKey, useApi } from "../api/client";
import type { ReplyDraft, TicketDetail, TicketSummary } from "../api/types";
import { useLiveReload, usePollMs } from "../app/live";
import TemplatePicker, { TopTemplate, stillMissing } from "../components/TemplatePicker";
import { ErrorBox, Loading, PriorityPill, fmt, liveSla, useNow } from "../components/ui";
import SimilarTickets from "./ticket/SimilarTickets";

const SNOOZE_MINUTES = 30;
const STORE_KEY = "opsdesk:focus"; // per tab, like the sign-in

interface Session {
  later: number[]; // skipped: shown again after the rest
  away: Record<number, number>; // ticket id -> hidden until (ms): replied (this session) or snoozed (30 min)
}

function load(): Session {
  try {
    const s = JSON.parse(sessionStorage.getItem(STORE_KEY) ?? "null") as Session | null;
    if (s && Array.isArray(s.later) && s.away) return s;
  } catch {
    /* fall through */
  }
  return { later: [], away: {} };
}

/**
 * Focus mode: your own open tickets one at a time, most urgent first. Reply and go to the
 * next (a replied ticket is set aside for this session), escalate, snooze for 30 minutes (a
 * reminder; the SLA keeps running), or skip to the end of the list. Escalated tickets are left
 * out: an EM owns them. What is set aside lives in this tab only (sessionStorage).
 */
export default function FocusPage() {
  const now = useNow(15_000);
  const mine = useApi<{ items: TicketSummary[]; total: number }>("/tickets?view=mine&limit=200", usePollMs());
  useLiveReload(mine.reload, (ev) => ev.type === "ticket");
  const [session, setSession] = useState<Session>(load);
  const { later, away } = session;
  const [done, setDone] = useState<{ sent: number; escalated: number; snoozed: number }>({ sent: 0, escalated: 0, snoozed: 0 });

  useEffect(() => {
    try {
      sessionStorage.setItem(STORE_KEY, JSON.stringify(session));
    } catch {
      /* private mode: the order just isn't remembered */
    }
  }, [session]);

  const order = useMemo(() => {
    const items = (mine.data?.items ?? []).filter((t) => t.status !== "escalated" && !((away[t.id] ?? 0) > now));
    const pos = (t: TicketSummary) => later.indexOf(t.id); // -1 for not pushed back
    // The API returns the most urgent first; pushed-back tickets follow, in the order they were pushed.
    return [...items.filter((t) => pos(t) < 0), ...items.filter((t) => pos(t) >= 0).sort((a, b) => pos(a) - pos(b))];
  }, [mine.data, later, away, now]);

  const pushBack = (id: number) => setSession((s) => ({ ...s, later: [...s.later.filter((x) => x !== id), id] }));
  const setAway = (id: number, until: number) => setSession((s) => ({ ...s, away: { ...s.away, [id]: until } }));
  const replied = Object.values(away).filter((u) => u === Number.MAX_SAFE_INTEGER).length;

  if (mine.error) return <ErrorBox message={mine.error} onRetry={mine.reload} />;
  if (!mine.data) return <Loading />;

  const cur = order[0];
  if (!cur) {
    return (
      <div className="focus-empty card">
        <h1>Your queue is clear</h1>
        <p className="muted">
          This session: {done.sent} replied, {done.escalated} escalated, {done.snoozed} snoozed. Escalated tickets are with the EM and not shown here.
        </p>
        <div className="row">
          {replied > 0 && (
            <button type="button" className="btn" onClick={() => setSession({ later: [], away: {} })}>
              Show the {replied} I replied to again
            </button>
          )}
          <Link className="btn btn-primary" to="/board">
            Open the urgency board
          </Link>
          <Link className="btn" to="/queue/triage">
            Pick from triage
          </Link>
        </div>
      </div>
    );
  }

  return (
    <FocusCase
      key={cur.id}
      id={cur.id}
      total={order.length}
      next={order[1] ?? null}
      now={now}
      onDone={(kind) => {
        setDone((d) => ({ ...d, [kind]: d[kind] + 1 }));
        if (kind === "snoozed") setAway(cur.id, Date.now() + SNOOZE_MINUTES * 60_000);
        if (kind === "sent") setAway(cur.id, Number.MAX_SAFE_INTEGER); // until the session ends or you show them again
        mine.reload();
      }}
      onSkip={() => pushBack(cur.id)}
    />
  );
}

function FocusCase({
  id,
  total,
  next,
  now,
  onDone,
  onSkip,
}: {
  id: number;
  total: number;
  next: TicketSummary | null;
  now: number;
  onDone: (kind: "sent" | "escalated" | "snoozed") => void;
  onSkip: () => void;
}) {
  const t = useApi<TicketDetail>(`/tickets/${id}`);
  const [body, setBody] = useState("");
  const [missing, setMissing] = useState<string[]>([]);
  const [key] = useState(newKey); // one per reply: a retried send posts once
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [escalating, setEscalating] = useState(false);
  const [reason, setReason] = useState("");

  if (t.error) return <ErrorBox message={t.error} onRetry={t.reload} />;
  if (!t.data) return <Loading />;
  const c = t.data;
  const sla = liveSla(c.sla, c.created_at, c.status, now);
  const thread = c.comments.filter((m) => m.visibility === "external").slice(-3);
  const toFill = stillMissing(body, missing);

  const insert = (text: string, miss: string[]) => {
    setBody((b) => (b.trim() ? `${b.trimEnd()}\n\n${text}` : text));
    setMissing((m) => [...new Set([...m, ...miss])]);
  };

  const run = async (fn: () => Promise<unknown>, kind: "sent" | "escalated" | "snoozed") => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      onDone(kind);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  };

  const draft = async () => {
    if (body.trim() && !window.confirm("Replace what you have typed with a draft?")) return;
    setBusy(true);
    setNote(null);
    try {
      const d = await api<ReplyDraft>(`/tickets/${id}/draft`, { method: "POST" });
      if (d.text) {
        setBody(d.text);
        setMissing(d.missing);
      }
      setNote(d.source === "ai" ? `AI draft. ${d.note}` : d.note);
    } catch (e) {
      setNote((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="focus">
      <div className="focus-top">
        <span className="muted small">
          {total} {total === 1 ? "ticket" : "tickets"} left in your queue
        </span>
        <span className="muted small push-right">Up next: {next ? `#${next.id} ${next.title}` : "nothing, this is the last one"}</span>
      </div>

      <div className="focus-body">
        <section className="focus-main">
          <div className="card">
            <div className="row focus-head">
              <PriorityPill p={c.priority} />
              <span className="muted small">
                #{c.id} · {c.agency_name}
                {c.tboh ? ` · TBOH ${c.tboh}` : ""}
              </span>
              <span className={`sla sla-${sla.state} push-right`}>{sla.text}</span>
            </div>
            <h1 className="focus-title">{c.title}</h1>
            {c.triage?.summary && <p className="focus-summary">{c.triage.summary}</p>}
            <div className="focus-thread">
              <div className="focus-msg">
                <p className="muted small">Original request · {fmt(c.created_at)}</p>
                <p className="pre">{c.description}</p>
              </div>
              {thread.map((m) => (
                <div key={m.id} className="focus-msg">
                  <p className="muted small">
                    {m.author_label} · {fmt(m.at)}
                  </p>
                  <p className="pre">{m.body}</p>
                </div>
              ))}
            </div>
            <p className="muted small">
              {c.comments.filter((m) => m.visibility === "external").length > 3 ? "Showing the last 3 replies. " : ""}
              <Link to={`/tickets/${c.id}`}>Open the full ticket</Link>
            </p>
          </div>

          <div className="card focus-reply">
            <label htmlFor="focus-reply" className="focus-label">
              Reply to {c.agency_name}
            </label>
            {!body.trim() && <TopTemplate ticketId={c.id} onInsert={insert} />}
            <textarea
              id="focus-reply"
              value={body}
              onChange={(e) => setBody(e.target.value)}
              rows={Math.min(14, Math.max(5, body.split("\n").length + 1))}
              placeholder="Write the reply, insert a template, or ask for a draft"
            />
            {toFill.length > 0 && <p className="small fill-hint">Fill in before sending: {toFill.map((f) => `[${f}]`).join(", ")}</p>}
            {note && <p className="small draft-note">{note}</p>}
            {error && <p className="small tpl-error">{error}</p>}
            <div className="composer-foot">
              <TemplatePicker ticketId={c.id} channel="agency" onInsert={insert} />
              <button type="button" className="btn btn-ghost btn-small" disabled={busy} onClick={draft}>
                Draft reply
              </button>
              <button
                type="button"
                className="btn btn-primary push-right"
                disabled={busy || !body.trim()}
                onClick={() =>
                  run(
                    () => api(`/tickets/${c.id}/comments`, { method: "POST", body: { body, visibility: "external" }, idempotencyKey: key }),
                    "sent",
                  )
                }
              >
                Send and go to next
              </button>
            </div>
          </div>

          <div className="focus-actions">
            {c.can_escalate && !escalating && (
              <button type="button" className="btn" disabled={busy} onClick={() => setEscalating(true)}>
                Escalate to EM
              </button>
            )}
            <button
              type="button"
              className="btn"
              disabled={busy}
              onClick={() =>
                run(
                  () =>
                    api(`/tickets/${c.id}/reminders`, {
                      method: "POST",
                      body: { due_at: new Date(Date.now() + SNOOZE_MINUTES * 60_000).toISOString(), note: "Snoozed in focus mode" },
                      idempotencyKey: newKey(),
                    }),
                  "snoozed",
                )
              }
              title="Sets a reminder and moves this ticket to the end of your list. The SLA keeps running."
            >
              Snooze {SNOOZE_MINUTES} min
            </button>
            <button type="button" className="btn btn-ghost" disabled={busy} onClick={onSkip}>
              Skip for now
            </button>
          </div>
          {escalating && (
            <form
              className="card focus-escalate"
              onSubmit={(e) => {
                e.preventDefault();
                run(() => api(`/tickets/${c.id}/escalate`, { method: "POST", body: { reason } }), "escalated");
              }}
            >
              <label htmlFor="esc-reason" className="focus-label">
                Why does this need an EM?
              </label>
              <textarea id="esc-reason" value={reason} onChange={(e) => setReason(e.target.value)} rows={3} minLength={3} required />
              <div className="row">
                <button className="btn btn-primary" disabled={busy || reason.trim().length < 3}>
                  Escalate
                </button>
                <button type="button" className="btn btn-ghost" onClick={() => setEscalating(false)}>
                  Cancel
                </button>
              </div>
            </form>
          )}
        </section>

        <aside className="focus-side">
          <div className="card">
            <h3>Booking</h3>
            <dl className="board-facts">
              <dt>Hotel</dt>
              <dd>{c.hotel_name ?? "Not known"}</dd>
              <dt>Supplier</dt>
              <dd>{c.supplier_name ?? "Not known"}</dd>
              <dt>Check-in</dt>
              <dd>{c.check_in ? fmt(c.check_in) : "Not known"}</dd>
              <dt>Cancel by</dt>
              <dd>{c.lcd ? fmt(c.lcd) : "Not known"}</dd>
              <dt>Issue</dt>
              <dd>{c.intent_label ?? "Not read yet"}</dd>
            </dl>
          </div>
          <SimilarTickets ticketId={c.id} />
        </aside>
      </div>
    </div>
  );
}
