import { useState, type ReactNode } from "react";
import { useApi } from "../api/client";
import type { RoutingExplain, RoutingTerm, Weights } from "../api/types";
import { ErrorBox, Loading } from "./ui";

/* Categorical slots 1-4 of the reference palette, fixed order per term (never by rank).
   Validated: adjacent CVD ΔE >= 11.8, normal ΔE >= 23.8. Three sit below 3:1 on white,
   so every value is also printed in the table beside the bars. */
export const TERM_COLOR: Record<RoutingTerm, string> = {
  region: "#257de0",
  skill: "#f47230",
  load: "#00b894",
  owner: "#f2a600",
};
export const TERM_LABEL: Record<RoutingTerm, string> = {
  region: "Region",
  skill: "Priority skill",
  load: "Free capacity",
  owner: "Owns linked case",
};
const TERMS: RoutingTerm[] = ["region", "skill", "load", "owner"];

export function Formula({ weights }: { weights: Weights }) {
  return (
    <div className="formula">
      score ={" "}
      {TERMS.map((t, i) => (
        <span key={t}>
          {i > 0 && " + "}
          <span className="formula-term">
            <span className="swatch" style={{ background: TERM_COLOR[t] }} aria-hidden />
            {weights[t].toFixed(2)}·{TERM_LABEL[t].toLowerCase()}
          </span>
        </span>
      ))}
    </div>
  );
}

export function TermLegend() {
  return (
    <div className="legend" aria-label="Legend">
      {TERMS.map((t) => (
        <span key={t} className="legend-item">
          <span className="swatch" style={{ background: TERM_COLOR[t] }} aria-hidden />
          {TERM_LABEL[t]}
        </span>
      ))}
    </div>
  );
}

/** One horizontal stacked bar: each term's contribution, 2px surface gaps, rounded data end. */
function ScoreBar({ contributions, name }: { contributions: Weights; name: string }) {
  const [tip, setTip] = useState<RoutingTerm | null>(null);
  const parts = TERMS.filter((t) => contributions[t] > 0);
  return (
    <div className="scorebar" role="img" aria-label={`${name}: ${TERMS.map((t) => `${TERM_LABEL[t]} ${contributions[t].toFixed(2)}`).join(", ")}`}>
      {parts.map((t, i) => (
        <span
          key={t}
          className={`seg ${i === parts.length - 1 ? "seg-end" : ""} ${tip === t ? "seg-hover" : ""}`}
          style={{ width: `${contributions[t] * 100}%`, background: TERM_COLOR[t] }}
          tabIndex={0}
          onPointerEnter={() => setTip(t)}
          onPointerLeave={() => setTip(null)}
          onFocus={() => setTip(t)}
          onBlur={() => setTip(null)}
        >
          {tip === t && (
            <span className="seg-tip">
              <strong>+{contributions[t].toFixed(2)}</strong> {TERM_LABEL[t]}
            </span>
          )}
        </span>
      ))}
    </div>
  );
}

function Signal({ on, children }: { on: boolean; children: ReactNode }) {
  return <span className={on ? "sig sig-on" : "sig"}>{children}</span>;
}

export default function RoutingBreakdown({ ticketId, version }: { ticketId: number; version: string }) {
  // `version` changes when the ticket changes, so the breakdown refreshes after a reroute.
  const data = useApi<RoutingExplain>(`/tickets/${ticketId}/routing?v=${encodeURIComponent(version)}`);
  if (data.loading && !data.data) return <Loading label="Scoring every agent…" />;
  if (data.error) return <ErrorBox message={data.error} onRetry={data.reload} />;
  const d = data.data;
  if (!d) return null;

  return (
    <div className="breakdown">
      <Formula weights={d.weights} />
      <p className="muted small">
        Scored now for a {d.ticket.priority} ticket in {d.ticket.region}. Eligibility comes first: unavailable,
        off-shift and full agents are never scored.
        {d.routable ? "" : " This ticket is not in an agent queue, so it will not be re-routed."}
      </p>
      <TermLegend />
      <table className="breakdown-table">
        <thead>
          <tr>
            <th>Agent</th>
            <th>Contribution by term</th>
            <th className="num">Score</th>
            <th>Region</th>
            <th>{d.ticket.priority} skill</th>
            <th className="num">Load</th>
            <th>Owns case</th>
          </tr>
        </thead>
        <tbody>
          {d.candidates.map((c) => (
            <tr key={c.agent_id} className={c.agent_id === d.winner_id ? "winner" : ""}>
              <td>
                <div className="agent-name">{c.name}</div>
                <div className="muted small">
                  {c.agent_id === d.winner_id && <span className="tag-best">Best match</span>}
                  {c.agent_id === d.current_owner_id && <span className="tag-owner">Current owner</span>}
                </div>
              </td>
              <td className="bar-cell">
                <ScoreBar contributions={c.contributions} name={c.name} />
              </td>
              <td className="num">
                <strong>{c.score.toFixed(2)}</strong>
              </td>
              <td>
                <Signal on={c.terms.region === 1}>{c.regions.join("/")}</Signal>
              </td>
              <td>
                <Signal on={c.terms.skill === 1}>{c.terms.skill === 1 ? "Yes" : "No"}</Signal>
              </td>
              <td className="num">
                {c.load}/{c.capacity}
              </td>
              <td>
                <Signal on={c.terms.owner === 1}>{c.terms.owner === 1 ? "Yes" : "—"}</Signal>
              </td>
            </tr>
          ))}
          {d.excluded.map((e) => (
            <tr key={e.agent_id} className="excluded">
              <td>
                <div className="agent-name">{e.name}</div>
              </td>
              <td colSpan={6}>
                <span className="excluded-why">Not eligible: {e.why}</span>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
