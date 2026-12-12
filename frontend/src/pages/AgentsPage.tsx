import { useState } from "react";
import { api, useApi } from "../api/client";
import { useAuth } from "../app/auth";
import { useLiveReload, usePollMs } from "../app/live";
import { Empty, ErrorBox, Loading } from "../components/ui";
import type { Agent } from "../api/types";

export default function AgentsPage() {
  const { user } = useAuth();
  const agents = useApi<Agent[]>("/agents", usePollMs());
  useLiveReload(agents.reload);
  const [error, setError] = useState<string | null>(null);

  const toggle = async (a: Agent) => {
    setError(null);
    try {
      const updated = await api<Agent>(`/agents/${a.id}`, { method: "PATCH", body: { available: !a.available } });
      agents.setData((agents.data ?? []).map((x) => (x.id === a.id ? updated : x)));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Team</h1>
          <p className="muted">
            Routing only considers agents who are on shift, available and under capacity. Toggle availability to see
            routing change.
          </p>
        </div>
      </header>
      {error && <ErrorBox message={error} />}
      {agents.loading && !agents.data && <Loading />}
      {agents.error && <ErrorBox message={agents.error} onRetry={agents.reload} />}
      {agents.data?.length === 0 && <Empty title="No agents configured" />}
      {agents.data && agents.data.length > 0 && (
        <table className="queue">
          <thead>
            <tr>
              <th>Name</th>
              <th>Role</th>
              <th>Regions</th>
              <th>Priority skills</th>
              <th>Load</th>
              <th>Shift</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {agents.data.map((a) => (
              <tr key={a.id}>
                <td>{a.name}</td>
                <td>{a.role === "em" ? "Escalation Manager" : "Agent"}</td>
                <td>{a.regions.join(", ")}</td>
                <td>{a.priority_skills.join(", ") || "—"}</td>
                <td>
                  <div className="load">
                    <div
                      className="load-bar"
                      style={{ width: `${Math.min(100, (a.load / Math.max(a.capacity, 1)) * 100)}%` }}
                    />
                  </div>
                  <span className="small">
                    {a.load}/{a.capacity}
                  </span>
                </td>
                <td className="small">{a.shift}</td>
                <td>
                  {(user?.role === "lead" || user?.id === a.id) ? (
                    <button className={`btn btn-small ${a.available ? "" : "btn-ghost"}`} onClick={() => toggle(a)}>
                      {a.available ? (a.on_shift ? "On shift" : "Off shift") : "Unavailable"}
                    </button>
                  ) : (
                    <span className="small">{a.available ? (a.on_shift ? "On shift" : "Off shift") : "Unavailable"}</span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
