import { useState, type FormEvent } from "react";
import { api, useApi } from "../api/client";
import { useAuth } from "../app/auth";
import { ErrorBox, Loading, fmt } from "../components/ui";
import { useLiveReload } from "../app/live";
import SystemStatusCard from "../components/SystemStatusCard";
import type { AutomationState, Automations } from "../api/types";

function SwitchCard({ a, canEdit, onChanged }: { a: AutomationState; canEdit: boolean; onChanged: (d: Automations) => void }) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const d = await api<Automations>(`/automations/${a.key}`, { method: "PUT", body: { enabled: !a.enabled, reason } });
      onChanged(d);
      setOpen(false);
      setReason("");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={`card automation ${a.enabled ? "" : "automation-paused"}`}>
      <div className="automation-head">
        <h3>{a.name}</h3>
        <span className={`run-state ${a.enabled ? "run-on" : "run-off"}`}>
          <span aria-hidden>{a.enabled ? "●" : "❚❚"}</span> {a.enabled ? "Running" : "Paused"}
        </span>
      </div>
      <p className="small">{a.does}</p>
      <p className="small muted">
        <strong>When paused:</strong> {a.when_paused}
      </p>
      {!a.enabled && a.reason && (
        <div className="why why-esc small">
          <span className="why-label">Paused by {a.updated_by} · {fmt(a.updated_at)}</span>
          {a.reason}
        </div>
      )}
      {a.enabled && a.updated_at && a.updated_by !== "default" && (
        <p className="muted small">
          Last changed by {a.updated_by} · {fmt(a.updated_at)}
        </p>
      )}
      {canEdit && !open && (
        <button className={`btn btn-small ${a.enabled ? "btn-danger" : "btn-primary"}`} onClick={() => setOpen(true)}>
          {a.enabled ? "Pause" : "Resume"}
        </button>
      )}
      {canEdit && open && (
        <form className="form" onSubmit={submit}>
          <label>
            {a.enabled ? "Why pause it? (recorded)" : "Why resume it? (recorded)"}
            <input value={reason} onChange={(e) => setReason(e.target.value)} minLength={3} maxLength={300} required autoFocus />
          </label>
          {error && <div className="form-error">{error}</div>}
          <div className="row">
            <button className={`btn btn-small ${a.enabled ? "btn-danger" : "btn-primary"}`} disabled={busy}>
              {a.enabled ? "Pause now" : "Resume now"}
            </button>
            <button type="button" className="btn btn-small btn-ghost" onClick={() => setOpen(false)}>
              Cancel
            </button>
          </div>
        </form>
      )}
    </div>
  );
}

export default function AutomationsPage() {
  const { user } = useAuth();
  const canEdit = user?.role === "lead";
  const data = useApi<Automations>("/automations");
  const [notice, setNotice] = useState<string | null>(null);
  useLiveReload(data.reload, (ev) => ev.type === "automations");

  if (data.loading && !data.data) return <Loading />;
  if (data.error) return <ErrorBox message={data.error} onRetry={data.reload} />;
  const d = data.data;
  if (!d) return null;

  const changed = (next: Automations) => {
    data.setData(next);
    setNotice(next.released ? `Email intake resumed: ${next.released} held email(s) processed.` : null);
  };

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Automations</h1>
          <p className="muted">
            Every automation that acts on tickets without a person. Pause any of them instantly, with no deploy. Work
            then waits for a person, and each paused step is noted on the ticket.
            {!canEdit && " Only an ops lead can pause or resume."}
          </p>
        </div>
      </header>
      {notice && <div className="state">{notice}</div>}
      {(user?.role === "lead" || user?.role === "em") && <SystemStatusCard />}
      <div className="automations">
        {d.automations.map((a) => (
          <SwitchCard key={a.key} a={a} canEdit={canEdit} onChanged={changed} />
        ))}
      </div>
      <div className="card">
        <h3>Change log</h3>
        {d.history.length === 0 ? (
          <p className="muted small">No changes yet. Everything is running as configured.</p>
        ) : (
          <table className="breakdown-table">
            <thead>
              <tr>
                <th>When</th>
                <th>Automation</th>
                <th>Change</th>
                <th>By</th>
                <th>Reason</th>
              </tr>
            </thead>
            <tbody>
              {d.history.map((h, i) => (
                <tr key={i}>
                  <td className="small">{fmt(h.at)}</td>
                  <td>{h.name}</td>
                  <td>{h.enabled ? "Resumed" : "Paused"}</td>
                  <td>{h.actor}</td>
                  <td className="small">{h.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
