import { useApi } from "../api/client";
import { TierBadge } from "./Tier";
import { ErrorBox, Loading } from "./ui";

interface HealthRow {
  id: number;
  name: string;
  city: string | null;
  tier: string;
  score: number;
  level: "healthy" | "watch" | "at_risk";
  reasons: { points: number; why: string }[];
  trend: { before: number; now: number; change: number; direction: "falling" | "rising" | "steady" } | null;
  tickets: number;
  open: number;
}

const LEVEL: Record<HealthRow["level"], string> = { healthy: "Healthy", watch: "Watch", at_risk: "At risk" };

export function HealthLevel({ level, score }: { level: HealthRow["level"]; score: number }) {
  return (
    <span className={`health health-${level}`}>
      {LEVEL[level]} · {score}
    </span>
  );
}

function Trend({ t }: { t: HealthRow["trend"] }) {
  if (!t) return <span className="muted">—</span>;
  const arrow = t.direction === "falling" ? "▼" : t.direction === "rising" ? "▲" : "▬";
  return (
    <span className={`trend trend-${t.direction}`} title={`Comparable score ${t.before} → ${t.now} against the 30 days before`}>
      {arrow} {t.direction === "steady" ? "Steady" : `${t.change > 0 ? "+" : ""}${t.change}`}
    </span>
  );
}

/** Accounts page (lead and EM): every agency's health, least healthy first. */
export function AgencyHealthCard() {
  const data = useApi<{ days: number; agencies: HealthRow[] }>("/accounts/health", 120_000);
  if (data.loading && !data.data) return <Loading label="Scoring every agency…" />;
  if (data.error) return <ErrorBox message={data.error} onRetry={data.reload} />;
  const rows = data.data?.agencies ?? [];
  const risky = rows.filter((r) => r.level === "at_risk" || r.trend?.direction === "falling");
  return (
    <div className="card table-card agency-health">
      <div className="card-head">
        <h3>Agency health · last {data.data?.days ?? 30} days</h3>
        <span className="muted small">
          {risky.length ? `${risky.length} to call this week: at risk or falling` : "No agency at risk or falling"}
        </span>
      </div>
      <table className="queue">
        <thead>
          <tr>
            <th>Agency</th>
            <th>Health</th>
            <th>Trend</th>
            <th>Why</th>
            <th className="num">Open</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td>
                <strong>{r.name}</strong> <TierBadge tier={r.tier} quiet />
                {r.city && <div className="muted small">{r.city}</div>}
              </td>
              <td>
                <HealthLevel level={r.level} score={r.score} />
              </td>
              <td>
                <Trend t={r.trend} />
              </td>
              <td className="small">
                {r.reasons.length === 0 ? (
                  <span className="muted">Nothing to flag</span>
                ) : (
                  <ul className="health-reasons">
                    {r.reasons.slice(0, 3).map((x) => (
                      <li key={x.why}>
                        {x.why} <span className="muted">(−{x.points})</span>
                      </li>
                    ))}
                    {r.reasons.length > 3 && <li className="muted">+{r.reasons.length - 3} more</li>}
                  </ul>
                )}
              </td>
              <td className="num">{r.open}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
