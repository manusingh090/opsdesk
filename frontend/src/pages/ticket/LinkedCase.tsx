import { useContext } from "react";
import { Link } from "react-router-dom";
import type { TicketDetail } from "../../api/types";
import { Icon } from "../../components/icons";
import { StatusPill, fmt } from "../../components/ui";
import { CaseHref, type Act } from "./shared";

/** Tickets on the same booking (same issue first), related tickets, and link suggestions for staff. */
export default function LinkedCase({ t, staff, busy, act }: { t: TicketDetail; staff: boolean; busy: boolean; act: Act }) {
  const caseHref = useContext(CaseHref);
  const isDone = (status: string) => status === "resolved" || status === "closed";
  const activeCase = t.case.filter((c) => !isDone(c.status));
  // Same issue first; other issues on the booking are folded (all count as "same issue" while this ticket has no intent).
  const sameIssue = activeCase.filter((c) => !t.intent || c.intent === t.intent);
  const otherIssues = activeCase.filter((c) => t.intent && c.intent !== t.intent);
  const doneCase = t.case.filter((c) => isDone(c.status));
  return (
    <div className="card">
      <h3>
        <Icon name="link" size={16} className="teal" /> {t.tboh ? `Linked on ${t.tboh}` : "Linked case"}
        {t.case.length > 0 && <span className="count">{t.case.length + 1}</span>}
      </h3>
      {t.case.length === 0 && <p className="muted small">No linked tickets.</p>}
      {sameIssue.length > 0 && <CaseList items={sameIssue} />}
      {t.case.length > 0 && sameIssue.length === 0 && <p className="muted small">No other open tickets about this issue.</p>}
      {otherIssues.length > 0 && (
        <details className="more">
          <summary className="muted small">{otherIssues.length} open on this booking about other issues</summary>
          <CaseList items={otherIssues} />
        </details>
      )}
      {doneCase.length > 0 && (
        <details className="more">
          <summary className="muted small">{doneCase.length} resolved or closed</summary>
          <CaseList items={doneCase} />
        </details>
      )}
      {t.related.length > 0 && (
        <>
          <h4 title="Confirmed as the same kind of issue; not part of this booking's case">Related, other bookings</h4>
          <CaseList items={t.related} showBooking />
        </>
      )}
      {staff && t.suggested_links.length > 0 && (
        <>
          <h4>Suggested</h4>
          <ul className="links">
            {t.suggested_links.map((s) => (
              <li key={s.link_id} className="suggestion">
                <div>
                  <Link to={caseHref(s.ticket.id)}>#{s.ticket.id}</Link> {s.ticket.title}
                </div>
                <div className="muted small">{s.reason}</div>
                <div className="row">
                  <button className="btn btn-small btn-primary" disabled={busy} onClick={() => act(`/links/${s.link_id}`, { action: "confirm" })}>
                    Link to case
                  </button>
                  <button className="btn btn-small" disabled={busy} onClick={() => act(`/links/${s.link_id}`, { action: "dismiss" })}>
                    Dismiss
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

function CaseList({ items, showBooking = false }: { items: TicketDetail["case"]; showBooking?: boolean }) {
  const href = useContext(CaseHref);
  return (
    <ul className="case-list">
      {items.map((c) => (
        <li key={c.id}>
          <Link to={href(c.id)} className="case-row">
            <span className="case-row-id">#{c.id}</span>
            <span className="case-row-title">{c.title}</span>
            <StatusPill s={c.status} />
          </Link>
          <div className="muted small case-row-sub">
            {showBooking && c.tboh && `TBOH ${c.tboh} · `}
            {c.intent_label} · {fmt(c.created_at)}
          </div>
        </li>
      ))}
    </ul>
  );
}
