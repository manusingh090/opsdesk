import { useState } from "react";
import { api, useApi } from "../api/client";
import StaffingCard from "../components/StaffingCard";
import { useAuth } from "../app/auth";
import { useLiveReload, usePollMs } from "../app/live";
import { Empty, ErrorBox, Loading } from "../components/ui";
import type { Agent } from "../api/types";
import { LANGUAGE_NAMES, languageName } from "../components/Language";

/** The lead edits an agent's languages: routing prefers a speaker for tickets not in English. */
function Languages({
  a,
  canEdit,
  onSaved,
}: {
  a: Agent;
  canEdit: boolean;
  onSaved: (a: Agent) => void;
}) {
  const [editing, setEditing] = useState(false);
  const [picked, setPicked] = useState<string[]>(a.languages);
  const [error, setError] = useState<string | null>(null);
  const save = async () => {
    setError(null);
    try {
      onSaved(
        await api<Agent>(`/agents/${a.id}`, {
          method: "PATCH",
          body: { languages: picked },
        }),
      );
      setEditing(false);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };
  if (!editing) {
    return (
      <div className="lang-chips">
        {a.languages.map((l) => (
          <span key={l} className="lang-chip">
            {languageName(l)}
          </span>
        ))}
        {canEdit && (
          <button
            className="btn btn-ghost btn-small"
            onClick={() => {
              setPicked(a.languages);
              setEditing(true);
            }}
          >
            Edit
          </button>
        )}
      </div>
    );
  }
  return (
    <div className="lang-edit">
      <div className="lang-chips">
        {Object.entries(LANGUAGE_NAMES).map(([code, label]) => (
          <label key={code} className="small check-inline">
            <input
              type="checkbox"
              checked={picked.includes(code)}
              onChange={(e) =>
                setPicked((p) =>
                  e.target.checked ? [...p, code] : p.filter((x) => x !== code),
                )
              }
            />{" "}
            {label}
          </label>
        ))}
      </div>
      <div className="row" style={{ marginTop: 6 }}>
        <button
          className="btn btn-primary btn-small"
          onClick={save}
          disabled={picked.length === 0}
        >
          Save
        </button>
        <button
          className="btn btn-ghost btn-small"
          onClick={() => setEditing(false)}
        >
          Cancel
        </button>
      </div>
      {error && <div className="form-error">{error}</div>}
    </div>
  );
}

export default function AgentsPage() {
  const { user } = useAuth();
  const agents = useApi<Agent[]>("/agents", usePollMs());
  useLiveReload(agents.reload);
  const [error, setError] = useState<string | null>(null);

  const toggle = async (a: Agent) => {
    setError(null);
    try {
      const updated = await api<Agent>(`/agents/${a.id}`, {
        method: "PATCH",
        body: { available: !a.available },
      });
      agents.setData(
        (agents.data ?? []).map((x) => (x.id === a.id ? updated : x)),
      );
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
            Routing only considers agents who are on shift, available and under
            capacity. Toggle availability to see routing change. A ticket not in
            English goes to an agent who speaks its language when one is free.
          </p>
        </div>
      </header>
      {error && <ErrorBox message={error} />}
      {agents.loading && !agents.data && <Loading />}
      {agents.error && (
        <ErrorBox message={agents.error} onRetry={agents.reload} />
      )}
      {agents.data?.length === 0 && <Empty title="No agents configured" />}
      {agents.data && agents.data.length > 0 && (
        <div className="card table-card">
          <table className="queue">
            <thead>
              <tr>
                <th>Name</th>
                <th>Role</th>
                <th>Regions</th>
                <th>Priority skills</th>
                <th>Languages</th>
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
                    <Languages
                      a={a}
                      canEdit={user?.role === "lead"}
                      onSaved={(u) =>
                        agents.setData(
                          (agents.data ?? []).map((x) =>
                            x.id === u.id ? u : x,
                          ),
                        )
                      }
                    />
                  </td>
                  <td>
                    <div className="load">
                      <div
                        className="load-bar"
                        style={{
                          width: `${Math.min(100, (a.load / Math.max(a.capacity, 1)) * 100)}%`,
                        }}
                      />
                    </div>
                    <span className="small">
                      {a.load}/{a.capacity}
                    </span>
                  </td>
                  <td className="small">{a.shift}</td>
                  <td>
                    {user?.role === "lead" || user?.id === a.id ? (
                      <button
                        className={`btn btn-small ${a.available ? "" : "btn-ghost"}`}
                        onClick={() => toggle(a)}
                      >
                        {a.available
                          ? a.on_shift
                            ? "On shift"
                            : "Off shift"
                          : "Unavailable"}
                      </button>
                    ) : (
                      <span className="small">
                        {a.available
                          ? a.on_shift
                            ? "On shift"
                            : "Off shift"
                          : "Unavailable"}
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {(user?.role === "lead" || user?.role === "em") && <StaffingCard />}
    </div>
  );
}
