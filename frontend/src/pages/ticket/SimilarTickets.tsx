import { useContext } from "react";
import { Link } from "react-router-dom";
import { useApi } from "../../api/client";
import type { SimilarResult } from "../../api/types";
import { Icon } from "../../components/icons";
import { fmt } from "../../components/ui";
import { CaseHref } from "./shared";

/**
 * Resolved tickets that read like this one, with the last reply staff sent on each, so an
 * agent can see how it was handled before. Staff only. Matched by meaning (embeddings) when
 * this ticket has one, else by the same issue at the same hotel or supplier.
 */
export default function SimilarTickets({ ticketId }: { ticketId: number }) {
  const href = useContext(CaseHref);
  const res = useApi<SimilarResult>(`/tickets/${ticketId}/similar`);
  const items = res.data?.items ?? [];
  return (
    <details className="card fold similar" open={items.length > 0}>
      <summary>
        <h3>
          <Icon name="search" size={16} className="teal" /> Similar resolved tickets
          {items.length > 0 && <span className="count">{items.length}</span>}
        </h3>
      </summary>
      {res.error && <p className="small tpl-error">{res.error}</p>}
      {res.loading && !res.data && <p className="muted small">Loading…</p>}
      {res.data && items.length === 0 && (
        <p className="muted small">
          {res.data.method === "meaning" ? "No resolved ticket reads close enough." : "None with the same issue at this hotel or supplier."}
        </p>
      )}
      {items.length > 0 && (
        <ul className="case-list">
          {items.map((s) => (
            <li key={s.id}>
              <Link to={href(s.id)} className="case-row">
                <span className="case-row-id">#{s.id}</span>
                <span className="case-row-title">{s.title}</span>
                {s.score !== null && <span className="muted small" title="How close the wording and meaning are (0 to 100)">{Math.round(s.score * 100)}</span>}
              </Link>
              <div className="muted small case-row-sub">
                {[s.intent_label, s.hotel ?? s.supplier, s.agency, s.resolved_at && `resolved ${fmt(s.resolved_at)}`].filter(Boolean).join(" · ")}
              </div>
              {s.last_reply && (
                <details className="more">
                  <summary className="muted small">Last reply by {s.last_reply.author_label}</summary>
                  <p className="pre small similar-reply">
                    {s.last_reply.body}
                    {s.last_reply.cut && "…"}
                  </p>
                </details>
              )}
            </li>
          ))}
        </ul>
      )}
      {res.data && (
        <p className="muted small similar-how">
          {res.data.method === "meaning" ? "Matched by meaning." : "Matched by issue and hotel or supplier (this ticket has no embedding yet)."}
        </p>
      )}
    </details>
  );
}
