import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api, useApi } from "../api/client";
import { useAuth } from "../app/auth";
import { Formula, TERM_COLOR, TERM_LABEL } from "../components/RoutingBreakdown";
import { ErrorBox, Loading, PriorityPill, fmt } from "../components/ui";
import type { RoutingConfigOut, RoutingPreview, RoutingTerm, Weights } from "../api/types";

const TERMS: RoutingTerm[] = ["region", "skill", "load", "owner"];
const HELP: Record<RoutingTerm, string> = {
  region: "Agent covers the agency's region",
  skill: "Agent is cleared for the ticket's priority",
  load: "Share of the agent's capacity still free",
  owner: "Agent already owns a ticket in the same case",
};

function normalize(w: Weights): Weights | null {
  const total = TERMS.reduce((s, t) => s + w[t], 0);
  if (total <= 0) return null;
  return Object.fromEntries(TERMS.map((t) => [t, w[t] / total])) as Weights;
}

const same = (a: Weights, b: Weights) => TERMS.every((t) => Math.abs(a[t] - b[t]) < 0.0015);

export default function RoutingPage() {
  const { user } = useAuth();
  const canEdit = user?.role === "lead";
  const config = useApi<RoutingConfigOut>("/routing/config");
  const [draft, setDraft] = useState<Weights | null>(null);
  const [preview, setPreview] = useState<RoutingPreview | null>(null);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  useEffect(() => {
    if (config.data && draft === null) setDraft(config.data.weights);
  }, [config.data, draft]);

  const proposed = useMemo(() => (draft ? normalize(draft) : null), [draft]);
  const dirty = !!(proposed && config.data && !same(proposed, config.data.weights));

  // Debounced what-if preview.
  useEffect(() => {
    if (!proposed) return;
    const id = window.setTimeout(() => {
      api<RoutingPreview>("/routing/preview", { method: "POST", body: proposed })
        .then((p) => {
          setPreview(p);
          setPreviewError(null);
        })
        .catch((e) => setPreviewError(e instanceof Error ? e.message : String(e)));
    }, 350);
    return () => window.clearTimeout(id);
  }, [proposed]);

  const save = async () => {
    if (!proposed) return;
    setSaving(true);
    setMessage(null);
    try {
      const out = await api<RoutingConfigOut>("/routing/config", { method: "PUT", body: proposed });
      config.setData(out);
      setDraft(out.weights);
      setMessage("Saved. New tickets and re-routes use these weights.");
    } catch (e) {
      setMessage(e instanceof Error ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  if (config.loading && !config.data) return <Loading />;
  if (config.error) return <ErrorBox message={config.error} onRetry={config.reload} />;
  if (!config.data || !draft) return null;

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Routing</h1>
          <p className="muted">
            Not FIFO or LIFO: every ticket goes to the best-scoring eligible agent, and the reason is saved on the
            ticket. {canEdit ? "Tune the weights and preview the effect before saving." : "Only an ops lead can change the weights."}
          </p>
        </div>
      </header>

      <div className="routing-grid">
        <div className="card">
          <h3>Live weights</h3>
          <Formula weights={config.data.weights} />
          <p className="muted small">
            Last changed by {config.data.updated_by}
            {config.data.updated_at ? ` · ${fmt(config.data.updated_at)}` : ""}
          </p>

          <h4>Eligibility (checked before scoring)</h4>
          <ul className="stance">
            <li>
              <strong>Availability:</strong> agents marked unavailable are skipped. Change it on{" "}
              <Link to="/agents">Team</Link>.
            </li>
            <li>
              <strong>Time window:</strong> only agents inside their shift (UTC) are scored, so a region that is off
              shift hands over to the next one instead of leaving tickets waiting.
            </li>
            <li>
              <strong>Capacity:</strong> agents at capacity are skipped.
            </li>
          </ul>
        </div>

        <div className="card">
          <h3>{canEdit ? "Adjust weights" : "Try other weights"}</h3>
          <div className="weights">
            {TERMS.map((t) => (
              <label key={t} className="weight">
                <span className="weight-head">
                  <span className="swatch" style={{ background: TERM_COLOR[t] }} aria-hidden />
                  {TERM_LABEL[t]}
                  <strong className="push-right">{proposed ? `${Math.round(proposed[t] * 100)}%` : "—"}</strong>
                </span>
                <input
                  type="range"
                  min={0}
                  max={100}
                  value={Math.round(draft[t] * 100)}
                  onChange={(e) => setDraft({ ...draft, [t]: Number(e.target.value) / 100 })}
                  aria-label={`${TERM_LABEL[t]} weight`}
                />
                <span className="muted small">{HELP[t]}</span>
              </label>
            ))}
          </div>
          {!proposed && <div className="form-error">At least one weight must be above zero.</div>}
          <div className="row">
            {canEdit && (
              <button className="btn btn-primary" disabled={!dirty || saving || !proposed} onClick={save}>
                {saving ? "Saving…" : "Save weights"}
              </button>
            )}
            <button className="btn btn-ghost" disabled={!dirty} onClick={() => setDraft(config.data!.weights)}>
              Undo changes
            </button>
            <button className="btn btn-ghost" onClick={() => setDraft(config.data!.defaults)}>
              Defaults
            </button>
          </div>
          {message && <p className="small">{message}</p>}
        </div>
      </div>

      <div className="card table-card">
        <div className="card-head pad">
          <h3>
            What-if on the {preview?.tickets.length ?? 0} most urgent open tickets
            {preview && preview.changed > 0 && <span className="count count-warn">{preview.changed} would change</span>}
          </h3>
          <span className="muted small">Preview only. Nothing is reassigned.</span>
        </div>
        {previewError && <ErrorBox message={previewError} />}
        {!preview && !previewError && <Loading label="Scoring tickets…" />}
        {preview && preview.tickets.length === 0 && <p className="muted pad">No open tickets to preview.</p>}
        {preview && preview.tickets.length > 0 && (
          <table className="queue">
            <thead>
              <tr>
                <th>#</th>
                <th>Ticket</th>
                <th>Pri</th>
                <th>Owner now</th>
                <th>Live weights pick</th>
                <th>These weights pick</th>
              </tr>
            </thead>
            <tbody>
              {preview.tickets.map((r) => (
                <tr key={r.id} className={r.changed ? "changed" : ""}>
                  <td className="mono">
                    <Link to={`/tickets/${r.id}`}>#{r.id}</Link>
                  </td>
                  <td>
                    {r.title}
                    <div className="muted small">
                      {r.agency} · {r.region}
                    </div>
                  </td>
                  <td>
                    <PriorityPill p={r.priority} />
                  </td>
                  <td>{r.owner ?? <span className="muted">Triage</span>}</td>
                  <td>
                    {r.current_pick ?? <span className="muted">Triage</span>}
                    {r.current_score != null && <span className="muted small"> · {r.current_score.toFixed(2)}</span>}
                  </td>
                  <td>
                    {r.changed && <span className="tag-change">Changes</span>}
                    {r.proposed_pick ?? <span className="muted">Triage</span>}
                    {r.proposed_score != null && <span className="muted small"> · {r.proposed_score.toFixed(2)}</span>}
                    <div className="muted small">{r.proposed_reason}</div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
