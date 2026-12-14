import { useState } from "react";
import { api, useApi } from "../api/client";
import { ErrorBox } from "./ui";

interface Proposal {
  fingerprint: string;
  intent: string | null;
  intent_label: string;
  text: string;
  uses: number;
  rated: number;
  avg_csat: number;
  theme_avg_csat: number;
  sample_ticket_ids: number[];
}

/** Templates page (lead, EM): replies agents keep typing that agencies rate well, to approve as templates. */
export default function LearnedReplies({ onApproved }: { onApproved: () => void }) {
  const data = useApi<{ proposals: Proposal[]; window_days: number }>("/templates/learned");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const list = data.data?.proposals ?? [];
  if (data.error) return <ErrorBox message={data.error} onRetry={data.reload} />;
  if (!data.data || list.length === 0) return null;

  const act = async (p: Proposal, action: "approve" | "dismiss") => {
    setBusy(p.fingerprint);
    setError(null);
    try {
      if (action === "approve") {
        const r = await api<{ name: string }>(`/templates/learned/${p.fingerprint}/approve`, { method: "POST", body: {} });
        setNote(`Added “${r.name}”. Agents see it suggested on ${p.intent_label} tickets.`);
        onApproved();
      } else {
        await api(`/templates/learned/${p.fingerprint}/dismiss`, { method: "POST" });
        setNote("Dismissed. It won't be proposed again.");
      }
      data.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="card learned">
      <div className="card-head">
        <h3>Learned from your best replies</h3>
        <span className="muted small">
          Written by hand again and again, rated well by agencies · last {data.data.window_days} days
        </span>
      </div>
      {error && <ErrorBox message={error} />}
      {note && <div className="state">{note}</div>}
      <ul className="learned-list">
        {list.map((p) => (
          <li key={p.fingerprint}>
            <div className="learned-head">
              <span className="chip">{p.intent_label}</span>
              <span className="small">
                Used <strong>{p.uses.toLocaleString("en-IN")}</strong> times · rated <strong>{p.avg_csat.toFixed(1)}</strong> of 5 vs{" "}
                {p.theme_avg_csat.toFixed(1)} for the theme ({p.rated} ratings)
              </span>
            </div>
            <p className="learned-text">{p.text}</p>
            <div className="actions">
              <button className="btn btn-primary btn-small" disabled={busy !== null} onClick={() => act(p, "approve")}>
                Add as template
              </button>
              <button className="btn btn-ghost btn-small" disabled={busy !== null} onClick={() => act(p, "dismiss")}>
                Dismiss
              </button>
              <span className="muted small">
                {"{tboh}"} and {"{hotel}"} fill in from the ticket; [date] is left for the agent.
              </span>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
