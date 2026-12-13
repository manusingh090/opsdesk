import { useState } from "react";
import { Link } from "react-router-dom";
import { useApi } from "../api/client";
import { useLiveReload } from "../app/live";
import { StatTile } from "../components/charts";
import { ErrorBox, Loading, ago, useNow } from "../components/ui";

interface Row {
  answered: number;
  csat: number | null;
  avg_csat: number | null;
  avg_effort: number | null;
  not_solved: number | null;
}

interface Report {
  days: number;
  total: Row & { response_rate: number | null; resolved: number };
  agents: (Row & { id: number; name: string })[];
  themes: (Row & { intent: string | null; label: string })[];
  low: { ticket_id: number; title: string; status: string; agent: string | null; csat: number; effort: number; solved: boolean | null; comment: string | null; at: string; flag: string }[];
}

const pct = (r: number | null) => (r == null ? "—" : `${Math.round(r * 100)}%`);
const num = (r: number | null) => (r == null ? "—" : r.toFixed(1));

function Table({ rows, first }: { rows: (Row & { key: string; label: string })[]; first: string }) {
  return (
    <table className="queue">
      <thead>
        <tr>
          <th>{first}</th>
          <th className="num">Answers</th>
          <th className="num">CSAT</th>
          <th className="num">Effort (5 = easy)</th>
          <th className="num">Not solved</th>
        </tr>
      </thead>
      <tbody>
        {rows.map((r) => (
          <tr key={r.key}>
            <td>{r.label}</td>
            <td className="num">{r.answered}</td>
            <td className={`num ${r.csat != null && r.csat < 0.7 ? "bad-text" : ""}`}>{pct(r.csat)}</td>
            <td className={`num ${r.avg_effort != null && r.avg_effort < 3.5 ? "warn-text" : ""}`}>{num(r.avg_effort)}</td>
            <td className="num">{pct(r.not_solved)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export default function SatisfactionPage() {
  const [days, setDays] = useState(30);
  const data = useApi<Report>(`/satisfaction?days=${days}`, 60_000);
  useLiveReload(data.reload, (ev) => ev.type === "ticket");
  const now = useNow();
  const d = data.data;
  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Satisfaction</h1>
          <p className="muted">
            Agencies rate each resolved ticket: satisfaction, how easy it was, and whether it is really solved ("no"
            reopens it). CSAT is the share of 4s and 5s.
          </p>
        </div>
        <select value={days} onChange={(e) => setDays(Number(e.target.value))} className="narrow-select">
          {[30, 90].map((n) => (
            <option key={n} value={n}>
              Last {n} days
            </option>
          ))}
        </select>
      </header>
      {data.loading && !d && <Loading />}
      {data.error && <ErrorBox message={data.error} onRetry={data.reload} />}
      {d && (
        <>
          <div className="kpis">
            <StatTile label="CSAT" value={pct(d.total.csat)} note={`${d.total.answered} answers; average ${num(d.total.avg_csat)}/5`} />
            <StatTile label="Effort" value={num(d.total.avg_effort)} note="1 very hard … 5 very easy" />
            <StatTile label="Response rate" value={pct(d.total.response_rate)} note={`of ${d.total.resolved} tickets resolved`} />
            <StatTile label="Not solved" value={pct(d.total.not_solved)} note="reopened by the agency's answer" />
          </div>
          <div className="two-col">
            <div className="card table-card">
              <div className="card-head">
                <h3>By agent</h3>
              </div>
              <Table first="Agent" rows={d.agents.map((a) => ({ ...a, key: String(a.id), label: a.name }))} />
            </div>
            <div className="card table-card">
              <div className="card-head">
                <h3>By theme (hardest first)</h3>
              </div>
              <Table first="Theme" rows={d.themes.map((t) => ({ ...t, key: t.intent ?? "none", label: t.label }))} />
            </div>
          </div>
          <div className="card">
            <div className="card-head">
              <h3>Low scores and "not solved"</h3>
              <span className="muted small">Each one alerted the ticket's owner.</span>
            </div>
            {d.low.length === 0 && <p className="muted small">None in this period.</p>}
            <ul className="low-list">
              {d.low.map((l) => (
                <li key={`${l.ticket_id}-${l.at}`}>
                  <span className="pill pill-p1">{l.flag}</span>
                  <Link to={`/tickets/${l.ticket_id}`}>#{l.ticket_id}</Link> {l.title}
                  <span className="muted small">
                    {" "}
                    · {l.agent ?? "unassigned"} · effort {l.effort}/5 · {ago(l.at, now)} · now {l.status}
                  </span>
                  {l.comment && <div className="small pre">“{l.comment}”</div>}
                </li>
              ))}
            </ul>
          </div>
        </>
      )}
    </div>
  );
}
