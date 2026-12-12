import type { TicketDetail } from "../../api/types";
import { Icon } from "../../components/icons";
import { fmt } from "../../components/ui";
import type { Act } from "./shared";

/** Who owns the ticket and why, plus assign, auto-route and unassign. Staff only. */
export default function Ownership({
  t,
  busy,
  userId,
  act,
  onExplain,
  routingPaused,
}: {
  t: TicketDetail;
  busy: boolean;
  userId: number;
  act: Act;
  onExplain: () => void;
  routingPaused: boolean;
}) {
  const workable = ["new", "open", "pending"].includes(t.status);
  return (
    <div className="card">
      <h3>
        <Icon name="branch" size={16} className="teal" /> Owner
      </h3>
      <div className="owner">{t.assignee_name ?? <span className="muted">Unassigned (triage)</span>}</div>
      {t.routing_reason && (
        <div className="why">
          <span className="why-label">Why{t.routing_score != null ? ` · ${t.routing_score.toFixed(2)}` : ""}</span>
          {t.routing_reason}
        </div>
      )}
      <button className="linkish small" onClick={onExplain}>
        See every agent's score
      </button>
      {t.escalation_reason && (
        <div className="why why-esc">
          <span className="why-label">Escalated {fmt(t.escalated_at)}</span>
          {t.escalation_reason}
        </div>
      )}
      {workable && (
        <div className="row wrap">
          {t.assignee_id !== userId && (
            <button className="btn btn-small" disabled={busy} onClick={() => act("/assign", { assignee_id: userId })}>
              Assign to me
            </button>
          )}
          <button
            className="btn btn-small"
            disabled={busy || routingPaused}
            title={routingPaused ? "Auto-routing is paused by the ops lead; assign by hand" : undefined}
            onClick={() => act("/reroute")}
          >
            {routingPaused ? "Auto-route paused" : "Auto-route"}
          </button>
          {t.assignee_id !== null && (
            <button className="btn btn-small btn-ghost" disabled={busy} onClick={() => act("/assign", { assignee_id: null })}>
              Unassign
            </button>
          )}
        </div>
      )}
    </div>
  );
}
