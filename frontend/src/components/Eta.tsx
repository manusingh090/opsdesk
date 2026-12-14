import type { Eta } from "../api/types";
import { fmt } from "./ui";

/** Agency ticket page: how long cases like this usually take, and what that means for this one. */
export function EtaCard({ eta }: { eta: Eta | null | undefined }) {
  if (!eta) return null;
  return (
    <div className={`card eta-card eta-${eta.state}`}>
      <h3>When to expect an answer</h3>
      <p className="eta-text">{eta.text}</p>
      {eta.state === "on_track" && (
        <div className="small">
          For this ticket that means around <strong>{fmt(eta.expected_at)}</strong>.
        </div>
      )}
      <div className="small muted">
        From {eta.sample.toLocaleString()} resolved {eta.basis === "all cases" ? "cases" : `${eta.basis} cases`} in the last 90
        days. You don't need to ask for an update: changes appear here.
      </div>
    </div>
  );
}

function short(seconds: number): string {
  const h = seconds / 3600;
  if (h < 1) return `~${Math.max(Math.round(seconds / 300) * 5, 5)}m`;
  if (h < 36) return `~${Math.round(h)}h`;
  return `~${Math.round(h / 24)}d`;
}

/** Agency queue row: the usual time, or that it is taking longer than usual. */
export function EtaLine({ eta }: { eta: Eta | null | undefined }) {
  if (!eta) return null;
  const label =
    eta.state === "longer_than_usual"
      ? `Longer than usual (usually ${short(eta.median_seconds)})`
      : eta.state === "waiting_on_you"
        ? "Waiting for your reply"
        : `Usually resolved in ${short(eta.median_seconds)}`;
  return (
    <div className={`eta-line eta-${eta.state}`} title={eta.text}>
      {label}
    </div>
  );
}
