import { useState } from "react";
import { Link } from "react-router-dom";
import { api, useApi } from "../api/client";
import { useAuth } from "../app/auth";
import { useLiveReload } from "../app/live";
import { MoneyBadge } from "../components/Money";
import { ErrorBox, Loading, PriorityPill, ago, fmt, useNow } from "../components/ui";

interface Item {
  id: number;
  title: string;
  agency: string;
  priority: string;
  status: string;
  tboh: string | null;
  sla_state: string;
  sla_due_at: string | null;
  next_step: string;
  group: "act" | "waiting" | "watch";
  flags: string[];
  last_note: string | null;
  money: { amount: number; currency: string; usd: number } | null;
}

interface Brief {
  user: { id: number; name: string; available: boolean };
  headline: string;
  items: Item[];
  candidates: { id: number; name: string; load: number; capacity: number }[];
  staff: { id: number; name: string; role: string }[];
  ai_available: boolean;
}

interface Past {
  id: number;
  from: string;
  to: string | null;
  by: string;
  at: string;
  tickets: number;
  reassigned: boolean;
  for_me: boolean;
  headline: string;
  summary: string | null;
  note: string | null;
  items: Item[];
}

const GROUPS: [Item["group"], string, string][] = [
  ["act", "Act first", "Someone is waiting on us, or the clock or the guest is close."],
  ["waiting", "Waiting on others", "The agency or a supplier owes us an answer."],
  ["watch", "Watch", "Nothing due right now."],
];

function ItemRow({ i }: { i: Item }) {
  return (
    <li className="handover-item">
      <div className="row" style={{ marginTop: 0 }}>
        <PriorityPill p={i.priority} />
        <Link to={`/tickets/${i.id}`} className="mono">
          #{i.id}
        </Link>
        <strong className="grow">{i.title}</strong>
        <MoneyBadge m={i.money as never} />
      </div>
      <div className="small">
        <span className="next-step">{i.next_step}</span>
        <span className="muted">
          {" "}
          · {i.agency}
          {i.tboh ? ` · ${i.tboh}` : ""}
          {i.sla_due_at ? ` · SLA ${i.sla_state === "paused" ? "paused" : `due ${fmt(i.sla_due_at)}`}` : ""}
        </span>
      </div>
      {i.flags.length > 0 && (
        <div className="lang-chips">
          {i.flags.map((f) => (
            <span key={f} className="chip chip-flag">
              {f}
            </span>
          ))}
        </div>
      )}
      {i.last_note && <div className="muted small pre">Last note: {i.last_note}</div>}
    </li>
  );
}

export default function HandoverPage() {
  const { user } = useAuth();
  const canPick = user?.role === "lead" || user?.role === "em";
  const [who, setWho] = useState<number | null>(null);
  const brief = useApi<Brief>(`/handover${who ? `?user_id=${who}` : ""}`);
  const past = useApi<Past[]>("/handover/history");
  useLiveReload(brief.reload, (ev) => ev.type === "ticket");
  const now = useNow();
  const [summary, setSummary] = useState<string>("");
  const [summarising, setSummarising] = useState(false);
  const [to, setTo] = useState<number | "">("");
  const [reassign, setReassign] = useState(false);
  const [unavailable, setUnavailable] = useState(false);
  const [note, setNote] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [open, setOpen] = useState<number | null>(null);
  const b = brief.data;
  const self = !who || who === user?.id;

  const summarise = async () => {
    setSummarising(true);
    setError(null);
    try {
      setSummary((await api<{ summary: string }>("/handover/summary", { method: "POST", body: { user_id: who } })).summary);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setSummarising(false);
    }
  };

  const submit = async () => {
    if (!b) return;
    const toName = b.candidates.concat(b.staff as never).find((c) => c.id === to)?.name;
    if (!window.confirm(`Hand over ${b.items.length} ticket(s)${toName ? ` to ${toName}` : ""}${reassign ? ", reassigning them" : ""}?`)) return;
    setError(null);
    try {
      const r = await api<{ tickets: number; reassigned: number }>("/handover", {
        method: "POST",
        body: { user_id: who, to_user_id: to === "" ? null : to, reassign, unavailable, summary: summary || null, note: note || null },
      });
      setMsg(`Handed over ${r.tickets} ticket(s)${r.reassigned ? `; ${r.reassigned} reassigned` : ""}. A note is on each ticket${toName ? ` and ${toName} has been alerted` : ""}.`);
      setNote("");
      setSummary("");
      brief.reload();
      past.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const people = canPick ? (b?.staff ?? []).filter((s) => s.id !== b?.user.id) : (b?.candidates ?? []);

  return (
    <div className="page narrow">
      <header className="page-head">
        <div>
          <h1>Shift handover</h1>
          <p className="muted">
            Everything the next person needs, ticket by ticket: who is waiting on whom, and what is urgent. Built from
            OpsDesk's own data; the AI summary, if on, only rewords these facts.
          </p>
        </div>
        {canPick && b && (
          <select value={who ?? ""} onChange={(e) => setWho(e.target.value ? Number(e.target.value) : null)} className="narrow-select">
            <option value="">My tickets</option>
            {b.staff
              .filter((s) => s.id !== user?.id)
              .map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
          </select>
        )}
      </header>
      {error && <ErrorBox message={error} />}
      {msg && <div className="state">{msg}</div>}
      {brief.loading && !b && <Loading />}
      {brief.error && <ErrorBox message={brief.error} onRetry={brief.reload} />}
      {b && (
        <>
          <div className="card">
            <div className="card-head">
              <h3>{self ? "Your handover" : `${b.user.name}'s handover`}</h3>
              <button
                className="btn btn-small"
                onClick={summarise}
                disabled={!b.ai_available || summarising || b.items.length === 0}
                title={b.ai_available ? "A short summary from the facts below" : "Needs an AI provider and the AI handover summary switch on"}
              >
                {summarising ? "Writing…" : "AI summary"}
              </button>
            </div>
            <p>
              <strong>{b.headline}</strong>
            </p>
            {summary && (
              <label className="form">
                <span className="small muted">AI summary (edit before handing over)</span>
                <textarea value={summary} onChange={(e) => setSummary(e.target.value)} rows={Math.min(8, summary.split("\n").length + 1)} />
              </label>
            )}
            {GROUPS.map(([g, label, hint]) => {
              const items = b.items.filter((i) => i.group === g);
              if (items.length === 0) return null;
              return (
                <div key={g} className={`handover-group handover-${g}`}>
                  <h4>
                    {label} <span className="muted small">({items.length}) · {hint}</span>
                  </h4>
                  <ul className="handover-list">
                    {items.map((i) => (
                      <ItemRow key={i.id} i={i} />
                    ))}
                  </ul>
                </div>
              );
            })}
          </div>

          {b.items.length > 0 && (
            <div className="card form">
              <div className="card-head">
                <h3>Hand over</h3>
              </div>
              <label>
                To
                <select value={to} onChange={(e) => setTo(e.target.value ? Number(e.target.value) : "")}>
                  <option value="">Nobody in particular (notes only)</option>
                  {people.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                      {"load" in c ? ` (${(c as { load: number }).load}/${(c as { capacity: number }).capacity})` : ""}
                    </option>
                  ))}
                </select>
              </label>
              <label className="check">
                <input type="checkbox" checked={reassign} disabled={to === ""} onChange={(e) => setReassign(e.target.checked)} /> Reassign the
                open tickets to them (escalated ones stay with the Escalation Manager)
              </label>
              <label className="check">
                <input type="checkbox" checked={unavailable} onChange={(e) => setUnavailable(e.target.checked)} /> Mark{" "}
                {self ? "me" : b.user.name} unavailable, so routing stops sending new tickets
              </label>
              <label>
                Note for the next shift (optional)
                <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={2000} />
              </label>
              <div>
                <button className="btn btn-primary" onClick={submit}>
                  Hand over {b.items.length} ticket{b.items.length === 1 ? "" : "s"}
                </button>
              </div>
            </div>
          )}
        </>
      )}

      {past.data && past.data.length > 0 && (
        <div className="card">
          <div className="card-head">
            <h3>Recent handovers</h3>
          </div>
          <ul className="handover-history">
            {past.data.map((h) => (
              <li key={h.id} className={h.for_me ? "for-me" : ""}>
                <button className="link-button" onClick={() => setOpen(open === h.id ? null : h.id)}>
                  <strong>{h.from}</strong> → {h.to ?? "the next shift"} · {h.tickets} ticket(s){h.reassigned ? ", reassigned" : ""} ·{" "}
                  {ago(h.at, now)}
                  {h.for_me && <span className="chip chip-flag">for you</span>}
                </button>
                {open === h.id && (
                  <div className="small">
                    <p>{h.headline}</p>
                    {h.summary && <p className="pre">{h.summary}</p>}
                    {h.note && <p className="pre">Note: {h.note}</p>}
                    <ul className="handover-list">
                      {h.items.map((i) => (
                        <ItemRow key={i.id} i={i} />
                      ))}
                    </ul>
                  </div>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
