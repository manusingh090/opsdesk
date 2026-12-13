import { useState } from "react";
import { Link } from "react-router-dom";
import { useApi } from "../api/client";
import { useAuth } from "../app/auth";
import { useLiveReload } from "../app/live";
import { ErrorBox, Loading, useNow } from "../components/ui";
import { PromiseLine, type PromiseItem } from "./ticket/PromisesCard";

interface Ledger {
  open: PromiseItem[];
  recent: PromiseItem[];
  by_agent: { name: string; kept: number; broken: number; kept_rate: number | null }[];
}

export default function PromisesPage() {
  const { user } = useAuth();
  const [scope, setScope] = useState<"mine" | "all">(user?.role === "agent" ? "mine" : "all");
  const data = useApi<Ledger>(`/promises?scope=${scope}`, 30_000);
  useLiveReload(data.reload, (ev) => ev.type === "ticket");
  const now = useNow(15_000);
  const d = data.data;
  const group = (items: PromiseItem[]) =>
    items.map((p) => (
      <div key={p.id} className="promise-row">
        <Link to={`/tickets/${p.ticket_id}`} className="small">
          #{p.ticket_id} {p.title}
        </Link>
        <ul className="promise-list">
          <PromiseLine p={p} now={now} onChanged={data.reload} />
        </ul>
      </div>
    ));
  return (
    <div className="page narrow">
      <header className="page-head">
        <div>
          <h1>Promises</h1>
          <p className="muted">
            Every time commitment made to an agency in a reply (“within 2 working days”, “by tomorrow”), with its due time in
            the agency's time zone. You are alerted before one is due; it is kept if the agency hears from us in time.
          </p>
        </div>
        <div className="toggle">
          <button className={scope === "mine" ? "on" : ""} onClick={() => setScope("mine")}>
            Mine
          </button>
          <button className={scope === "all" ? "on" : ""} onClick={() => setScope("all")}>
            Everyone
          </button>
        </div>
      </header>
      {data.loading && !d && <Loading />}
      {data.error && <ErrorBox message={data.error} onRetry={data.reload} />}
      {d && (
        <>
          <div className="card">
            <div className="card-head">
              <h3>Open ({d.open.length})</h3>
            </div>
            {d.open.length === 0 ? <p className="muted small">Nothing promised right now.</p> : group(d.open)}
          </div>
          <div className="card">
            <div className="card-head">
              <h3>Closed in the last 7 days</h3>
            </div>
            {d.recent.length === 0 ? <p className="muted small">None.</p> : group(d.recent)}
          </div>
          {d.by_agent.length > 0 && (
            <div className="card table-card">
              <table className="queue">
                <thead>
                  <tr>
                    <th>Kept rate, last 30 days</th>
                    <th className="num">Kept</th>
                    <th className="num">Broken</th>
                    <th className="num">Rate</th>
                  </tr>
                </thead>
                <tbody>
                  {d.by_agent.map((a) => (
                    <tr key={a.name}>
                      <td>{a.name}</td>
                      <td className="num">{a.kept}</td>
                      <td className="num">{a.broken}</td>
                      <td className="num">{a.kept_rate == null ? "—" : `${Math.round(a.kept_rate * 100)}%`}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </div>
  );
}
