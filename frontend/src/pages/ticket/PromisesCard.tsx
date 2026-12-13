import { useState } from "react";
import { api } from "../../api/client";
import type { TicketDetail } from "../../api/types";
import { duration, fmt } from "../../components/ui";

export interface PromiseItem {
  id: number;
  ticket_id: number;
  phrase: string;
  sentence: string;
  due_at: string;
  status: "open" | "kept" | "broken" | "withdrawn";
  made_by: string;
  created_at: string;
  due_soon: boolean;
  overdue: boolean;
  title?: string;
}

export function PromiseLine({ p, now, onChanged }: { p: PromiseItem; now: number; onChanged?: () => void }) {
  const [busy, setBusy] = useState(false);
  const left = (Date.parse(p.due_at) - now) / 1000;
  const act = async (action: "kept" | "withdraw") => {
    setBusy(true);
    try {
      await api(`/promises/${p.id}`, { method: "POST", body: { action } });
      onChanged?.();
    } finally {
      setBusy(false);
    }
  };
  const state =
    p.status !== "open" ? p.status : p.overdue || left <= 0 ? "overdue" : p.due_soon ? "due-soon" : "open";
  return (
    <li className={`promise promise-${state}`}>
      <div>
        <span className="promise-phrase">“{p.phrase}”</span>{" "}
        <span className="muted small">
          {p.made_by} · due {fmt(p.due_at)}
          {p.status === "open" && left > 0 ? ` (${duration(left)} left)` : ""}
        </span>
        <div className="small muted promise-sentence">{p.sentence}</div>
      </div>
      {p.status === "open" ? (
        <span className="row" style={{ marginTop: 0 }}>
          <button className="btn btn-small" disabled={busy} onClick={() => act("kept")}>
            Kept
          </button>
          <button className="btn btn-ghost btn-small" disabled={busy} onClick={() => act("withdraw")}>
            Withdraw
          </button>
        </span>
      ) : (
        <span className={`pill promise-pill-${p.status}`}>{p.status}</span>
      )}
    </li>
  );
}

/** What we told the agency we'd do, and by when (staff only). */
export default function PromisesCard({ t, now, onChanged }: { t: TicketDetail; now: number; onChanged: () => void }) {
  if (!t.promises || t.promises.length === 0) return null;
  return (
    <div className="card promises-card">
      <div className="card-head">
        <h3>Promises to the agency</h3>
        <span className="muted small">read from replies; kept when the agency is updated before the time runs out</span>
      </div>
      <ul className="promise-list">
        {t.promises.map((p) => (
          <PromiseLine key={p.id} p={p} now={now} onChanged={onChanged} />
        ))}
      </ul>
    </div>
  );
}
