import { useApi } from "../api/client";
import { ErrorBox } from "./ui";

interface Job {
  name: string;
  every_seconds: number;
  state: "ok" | "late" | "failing";
  runs: number;
  failures: number;
  last_run_seconds_ago: number | null;
  last_error: string | null;
  last_message: string | null;
}

interface SystemStatus {
  overall: "ok" | "attention";
  problems: string[];
  database_ms: number;
  jobs: Job[];
  backlog: Record<string, number>;
  ai: { configured: boolean; model: string | null; calls: number; failed: number; spent_usd: number; budget_usd: number };
}

const BACKLOG_LABEL: Record<string, string> = {
  emails_to_send: "Emails waiting to send",
  emails_failed: "Emails that failed",
  inbound_emails_waiting: "Incoming emails being read",
  webhooks_queued: "Webhooks waiting",
  webhooks_failed: "Webhooks that failed",
  tickets_unfinished: "Tickets not fully set up",
};

const STATE_LABEL = { ok: "Running", late: "Late", failing: "Failing" } as const;

function ago(s: number | null): string {
  if (s === null) return "not yet";
  if (s < 90) return `${s}s ago`;
  if (s < 5400) return `${Math.round(s / 60)} min ago`;
  return `${Math.round(s / 3600)}h ago`;
}

function every(s: number): string {
  return s < 60 ? `every ${s}s` : s < 3600 ? `every ${Math.round(s / 60)} min` : `every ${Math.round(s / 3600)}h`;
}

/** Automations page (leads and EMs): are the background jobs running, and is anything piling up? */
export default function SystemStatusCard() {
  const data = useApi<SystemStatus>("/status", 30_000);
  if (!data.data) return data.error ? <ErrorBox message={data.error} onRetry={data.reload} /> : null;
  const d = data.data;
  return (
    <div className="card system-status">
      <div className="card-head">
        <h3>System status</h3>
        <span className={`status-dot ${d.overall === "ok" ? "ok" : "warn"}`}>
          {d.overall === "ok" ? "All running" : `${d.problems.length} to look at`}
        </span>
      </div>
      {d.problems.length > 0 && (
        <ul className="status-problems">
          {d.problems.map((p) => (
            <li key={p}>{p}</li>
          ))}
        </ul>
      )}
      <div className="status-facts">
        <div>
          <span className="muted small">Database</span>
          <strong>{d.database_ms} ms</strong>
        </div>
        {Object.entries(d.backlog).map(([k, v]) => (
          <div key={k}>
            <span className="muted small">{BACKLOG_LABEL[k] ?? k}</span>
            <strong className={v > 0 && (k.endsWith("failed") || k === "tickets_unfinished") ? "bad" : undefined}>{v}</strong>
          </div>
        ))}
        <div>
          <span className="muted small">AI today</span>
          <strong>
            {d.ai.configured ? `${d.ai.calls} calls · $${d.ai.spent_usd.toFixed(2)} of $${d.ai.budget_usd}` : "Off (no key set)"}
          </strong>
        </div>
      </div>
      <table className="breakdown-table">
        <thead>
          <tr>
            <th>Background job</th>
            <th>State</th>
            <th>Last run</th>
            <th className="num">Runs</th>
            <th>Last error</th>
          </tr>
        </thead>
        <tbody>
          {d.jobs.map((j) => (
            <tr key={j.name}>
              <td>
                {j.name} <span className="muted small">{every(j.every_seconds)}</span>
              </td>
              <td>
                <span className={`status-dot ${j.state === "ok" ? "ok" : "warn"}`}>{STATE_LABEL[j.state]}</span>
              </td>
              <td className="small">{ago(j.last_run_seconds_ago)}</td>
              <td className="num">{j.runs}</td>
              <td className="small">{j.last_error ?? <span className="muted">—</span>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
