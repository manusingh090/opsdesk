import { useState } from "react";
import { api } from "../../api/client";
import type { TicketDetail } from "../../api/types";
import { ago } from "../../components/ui";

export interface PlaybookStep {
  id: number;
  position: number;
  text: string;
  required: boolean;
  action: { type: "template" | "reminder" | "status"; name?: string; channel?: string; hours?: number; status?: string } | null;
  done_at: string | null;
  done_by: string | null;
}

export interface PlaybookState {
  id: number;
  name: string;
  steps: PlaybookStep[];
  done: number;
  total: number;
  missing_required: string[];
}

function actionLabel(a: NonNullable<PlaybookStep["action"]>): string {
  if (a.type === "template") return a.channel === "supplier" ? "Fill supplier message" : "Fill reply";
  if (a.type === "reminder") return `Remind me in ${a.hours}h`;
  return `Move to ${a.status}`;
}

/** The steps that resolve this kind of problem; some act in one click. Staff only. */
export default function PlaybookCard({ t, onChanged, now }: { t: TicketDetail; onChanged: () => void; now: number }) {
  const pb = t.playbook;
  const [busy, setBusy] = useState<number | null>(null);
  const [filled, setFilled] = useState<{ text: string; missing: string[]; channel: string } | null>(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!pb) return null;
  const closed = t.status === "resolved" || t.status === "closed";

  const send = async (s: PlaybookStep, body: { done: boolean; run?: boolean }) => {
    setBusy(s.id);
    setError(null);
    try {
      const r = await api<{ result: { type: string; text?: string; missing?: string[]; channel?: string } | null }>(
        `/tickets/${t.id}/playbook/${s.id}`,
        { method: "POST", body },
      );
      if (r.result?.type === "template" && r.result.text) {
        setFilled({ text: r.result.text, missing: r.result.missing ?? [], channel: r.result.channel ?? "agency" });
        setCopied(false);
        await navigator.clipboard?.writeText(r.result.text).then(() => setCopied(true), () => undefined);
      }
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="card playbook">
      <div className="card-head">
        <h3>Playbook: {pb.name}</h3>
        <span className={`muted small ${pb.missing_required.length ? "" : "good"}`}>
          {pb.done}/{pb.total} done{pb.missing_required.length ? ` · ${pb.missing_required.length} required to go` : ""}
        </span>
      </div>
      <ol className="playbook-steps">
        {pb.steps.map((s) => (
          <li key={s.id} className={s.done_at ? "done" : ""}>
            <label className="check">
              <input type="checkbox" checked={!!s.done_at} disabled={busy === s.id} onChange={(e) => send(s, { done: e.target.checked })} />
              <span>
                {s.text}
                {s.required && !s.done_at && <span className="req"> required</span>}
                {s.done_at && (
                  <span className="muted small">
                    {" "}
                    · {s.done_by}, {ago(s.done_at, now)}
                  </span>
                )}
              </span>
            </label>
            {s.action && !s.done_at && !closed && (
              <button className="btn btn-small" disabled={busy === s.id} onClick={() => send(s, { done: true, run: true })}>
                {actionLabel(s.action)}
              </button>
            )}
          </li>
        ))}
      </ol>
      {filled && (
        <div className="translated outgoing">
          <span className="translated-label">
            {copied ? "Copied. " : ""}Paste it into the {filled.channel === "supplier" ? "supplier conversation" : "reply to the agency"} and edit
            {filled.missing.length ? `; fill in ${filled.missing.map((m) => `[${m}]`).join(", ")}` : ""}
          </span>
          <p className="pre small">{filled.text}</p>
        </div>
      )}
      {error && <div className="form-error">{error}</div>}
    </div>
  );
}
