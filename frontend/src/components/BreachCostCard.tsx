import { useApi } from "../api/client";
import { useLiveReload } from "../app/live";
import { formatMoney } from "./Money";
import { ErrorBox, Loading } from "./ui";

interface Line {
  key: string;
  label: string;
  count: number;
  amount: number;
  note: string;
}

interface BreachCost {
  days: number;
  lines: Line[];
  lost: number;
  cash_out: number;
  recoverable: number;
  saved: { auto_answers: number; amount: number };
  previous_lost: number;
  change: number;
  by_agency: { id: number; name: string; amount: number }[];
  assumptions: string[];
}

/** Pilot page: what misses cost in rupees, so SLA performance reads as money. */
export default function BreachCostCard() {
  const data = useApi<BreachCost>("/pilot/breach-cost", 120_000);
  useLiveReload(data.reload, (ev) => ev.type === "ticket");
  if (data.loading && !data.data) return <Loading label="Adding up what misses cost…" />;
  if (data.error) return <ErrorBox message={data.error} onRetry={data.reload} />;
  const c = data.data;
  if (!c) return null;
  const top = c.by_agency.slice(0, 4);
  const max = Math.max(...top.map((a) => a.amount), 1);
  return (
    <div className="card breach-cost">
      <div className="card-head">
        <h3>Cost of misses · last {c.days} days</h3>
        <span className="muted small">
          {c.change === 0 ? "same as" : c.change < 0 ? `${formatMoney(-c.change)} less than` : `${formatMoney(c.change)} more than`} the{" "}
          {c.days} days before
        </span>
      </div>
      <div className="breach-total">
        <span className="breach-amount">{formatMoney(c.lost)}</span>
        <span className="muted small">lost to missed SLAs, broken promises and repeat contacts</span>
      </div>
      <table className="queue breach-lines">
        <tbody>
          {c.lines.map((l) => (
            <tr key={l.key}>
              <td>
                {l.label}
                <div className="muted small">{l.note}</div>
              </td>
              <td className="num">{l.count.toLocaleString("en-IN")}</td>
              <td className="num">
                <strong>{formatMoney(l.amount)}</strong>
              </td>
            </tr>
          ))}
          {c.saved.auto_answers > 0 && (
            <tr className="breach-saved">
              <td>
                Saved by instant answers to "any update?"
                <div className="muted small">agent time not spent on chasers</div>
              </td>
              <td className="num">{c.saved.auto_answers.toLocaleString("en-IN")}</td>
              <td className="num">
                <strong>−{formatMoney(c.saved.amount)}</strong>
              </td>
            </tr>
          )}
        </tbody>
      </table>
      {top.length > 0 && (
        <div className="breach-agencies">
          <div className="small muted">By agency</div>
          {top.map((a) => (
            <div key={a.id} className="breach-agency">
              <span className="small">{a.name}</span>
              <span className="cost-track">
                <span className="cost-bar cost-bar-zendesk" style={{ width: `${Math.max((a.amount / max) * 100, 1)}%` }} />
              </span>
              <span className="small num">{formatMoney(a.amount)}</span>
            </div>
          ))}
        </div>
      )}
      <details>
        <summary className="small">What these numbers assume</summary>
        <ul className="small muted">
          {c.assumptions.map((a) => (
            <li key={a}>{a}.</li>
          ))}
        </ul>
      </details>
    </div>
  );
}
