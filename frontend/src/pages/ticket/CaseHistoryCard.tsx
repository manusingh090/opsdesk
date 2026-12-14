import { Fragment, useEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, useApi } from "../../api/client";
import type { TicketDetail } from "../../api/types";
import { ErrorBox } from "../../components/ui";

interface CaseHistory {
  headline: string;
  points: string[];
  advice: string | null;
  contacts: number;
  chased_since_update: number;
  linked: number;
  promises: { status: string }[];
  ai_available: boolean;
}

/** "#1001" in a line becomes a link to that ticket. */
function withLinks(text: string) {
  return text.split(/(#\d+)/).map((part, i) =>
    /^#\d+$/.test(part) ? (
      <Link key={i} to={`/tickets/${part.slice(1)}`}>
        {part}
      </Link>
    ) : (
      <Fragment key={i}>{part}</Fragment>
    ),
  );
}

/**
 * What has happened on this case across every linked ticket (staff only): repeat contacts, promises,
 * the refund's stage, earlier ratings, and what the next reply should do. Built by rules; the AI
 * summary, if on, only rewords these facts and the case's messages.
 */
export default function CaseHistoryCard({ t }: { t: TicketDetail }) {
  const h = useApi<CaseHistory>(`/tickets/${t.id}/history`);
  const [summary, setSummary] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const seen = useRef(t.updated_at);
  const { reload } = h;

  // Refresh quietly when the ticket changes (a reply, a promise settled); the first load is useApi's own.
  useEffect(() => {
    if (seen.current === t.updated_at) return;
    seen.current = t.updated_at;
    reload();
  }, [t.updated_at]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => setSummary(""), [t.id]);

  const d = h.data;
  if (!d) return null;
  // Only worth the space when there is history: linked tickets, a broken promise or an agency that keeps chasing.
  const worth = d.linked > 0 || d.promises.some((p) => p.status === "broken") || d.chased_since_update >= 2;
  if (!worth) return null;

  const summarise = async () => {
    setBusy(true);
    setError(null);
    try {
      setSummary((await api<{ summary: string }>(`/tickets/${t.id}/history/summary`, { method: "POST" })).summary);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card case-history">
      <div className="card-head">
        <h3>Case history</h3>
        <button
          className="btn btn-small"
          onClick={summarise}
          disabled={!d.ai_available || busy}
          title={
            d.ai_available
              ? "A short AI summary of every linked ticket and message"
              : "Needs an AI provider and the AI case history switch on. The brief below is complete without it."
          }
        >
          {busy ? "Reading…" : "AI summary"}
        </button>
      </div>
      <p className="case-history-headline">
        <strong>{d.headline}</strong>
      </p>
      <ul className="case-history-points">
        {d.points.map((p, i) => (
          <li key={i}>{withLinks(p)}</li>
        ))}
      </ul>
      {d.advice && <div className="case-history-advice">{d.advice}</div>}
      {error && <ErrorBox message={error} />}
      {summary && (
        <div className="case-history-ai">
          <div className="small muted">AI summary · check it against the tickets before relying on it</div>
          <div className="case-history-ai-text">{withLinks(summary)}</div>
        </div>
      )}
    </div>
  );
}
