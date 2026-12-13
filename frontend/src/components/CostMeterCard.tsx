import { useApi } from "../api/client";
import type { CostMeter } from "../api/types";
import { useLiveReload } from "../app/live";
import { ErrorBox, Loading } from "./ui";

const usd = (n: number, digits = 0) =>
  n.toLocaleString(undefined, { style: "currency", currency: "USD", maximumFractionDigits: digits, minimumFractionDigits: digits });

/** Two labelled bars on one scale: Zendesk list price vs OpsDesk's projected month. Values are printed, never colour-only. */
function Bars({ c }: { c: CostMeter }) {
  const max = Math.max(c.zendesk_monthly, c.opsdesk_monthly, 1);
  const rows = [
    { key: "zendesk", label: `Zendesk · ${c.seats} seats × ${usd(c.assumptions.zendesk_seat_usd)}`, value: c.zendesk_monthly },
    { key: "opsdesk", label: "OpsDesk · hosting + AI tokens", value: c.opsdesk_monthly },
  ];
  return (
    <div className="cost-bars" role="img" aria-label={rows.map((r) => `${r.label}: ${usd(r.value)} per month`).join("; ")}>
      {rows.map((r) => (
        <div key={r.key} className="cost-row">
          <div className="cost-label small">{r.label}</div>
          <div className="cost-track">
            <span className={`cost-bar cost-bar-${r.key}`} style={{ width: `${Math.max((r.value / max) * 100, 0.8)}%` }} />
          </div>
          <div className="cost-value">{usd(r.value)}</div>
        </div>
      ))}
    </div>
  );
}

export default function CostMeterCard() {
  const data = useApi<CostMeter>("/pilot/cost", 60_000);
  useLiveReload(data.reload, (ev) => ev.type === "ticket");
  if (data.loading && !data.data) return <Loading label="Adding up this month's cost…" />;
  if (data.error) return <ErrorBox message={data.error} onRetry={data.reload} />;
  const c = data.data;
  if (!c) return null;

  return (
    <div className="card cost-card">
      <div className="card-head">
        <h3>Running cost vs Zendesk · {c.month}</h3>
        <span className="muted small">per month, projected from {Math.round(c.month_elapsed * 100)}% of the month so far</span>
      </div>
      <Bars c={c} />
      <div className="cost-tiles">
        <div className="stat">
          <div className="stat-label">Saving per month</div>
          <div className="stat-value">{usd(c.saving_monthly)}</div>
          <div className="muted small">{c.saving_share != null ? `${Math.round(c.saving_share * 100)}% less than Zendesk` : "—"}</div>
        </div>
        <div className="stat">
          <div className="stat-label">Per staff seat</div>
          <div className="stat-value">{c.opsdesk_per_seat != null ? usd(c.opsdesk_per_seat) : "—"}</div>
          <div className="muted small">vs {usd(c.assumptions.zendesk_seat_usd)} on Zendesk</div>
        </div>
        <div className="stat">
          <div className="stat-label">Per ticket this month</div>
          <div className="stat-value">{c.cost_per_ticket != null ? usd(c.cost_per_ticket, 2) : "—"}</div>
          <div className="muted small">{c.tickets_month_to_date.toLocaleString()} tickets so far</div>
        </div>
        <div className="stat">
          <div className="stat-label">AI tokens this month</div>
          <div className="stat-value">{usd(c.llm_month_to_date, 2)}</div>
          <div className="muted small">
            {c.llm_enabled
              ? `${c.llm_calls_month_to_date.toLocaleString()} calls · ${c.llm_model}`
              : "AI reading is off: built-in classifier and rules, no token cost"}
          </div>
        </div>
      </div>
      <details>
        <summary className="small">What these numbers assume</summary>
        <ul className="small muted">
          <li>Zendesk: {c.assumptions.zendesk_seat_note}. Seats are OpsDesk's agents, Escalation Managers and leads.</li>
          <li>OpsDesk hosting: {usd(c.assumptions.infra_monthly_usd)} per month. {c.assumptions.infra_note}.</li>
          <li>AI tokens: measured from every logged LLM call this month, projected at the same daily rate.</li>
          <li>Illustrative list-price arithmetic, not TBO's contract.</li>
        </ul>
      </details>
    </div>
  );
}
