import { useState } from "react";
import { api, useApi } from "../api/client";
import { useAuth } from "../app/auth";
import { ErrorBox, Loading } from "../components/ui";

type Action = { type: "template" | "reminder" | "status"; name?: string; channel?: string; hours?: number; status?: string } | null;

interface Step {
  id?: number;
  position?: number;
  text: string;
  required: boolean;
  action: Action;
}

interface Side {
  tickets: number;
  median_hours: number | null;
  sla_met: number | null;
  rated: number;
  csat: number | null;
  not_solved: number | null;
}

interface Pb {
  id: number;
  intent: string;
  name: string;
  active: boolean;
  updated_by: string;
  steps: Step[];
  metrics: { followed?: Side; skipped?: Side };
}

const pct = (v: number | null | undefined) => (v == null ? "—" : `${Math.round(v * 100)}%`);
const hrs = (v: number | null | undefined) => (v == null ? "—" : `${v}h`);

function describe(a: Action): string {
  if (!a) return "";
  if (a.type === "template") return `fills “${a.name}”`;
  if (a.type === "reminder") return `reminder in ${a.hours}h`;
  return `moves to ${a.status}`;
}

function Compare({ m }: { m: Pb["metrics"] }) {
  const f = m.followed;
  const s = m.skipped;
  if (!f && !s) return <p className="muted small">No resolved tickets with this theme in the period.</p>;
  const rows: [string, (x?: Side) => string][] = [
    ["Tickets", (x) => String(x?.tickets ?? 0)],
    ["Median time to resolve", (x) => hrs(x?.median_hours)],
    ["SLA met", (x) => pct(x?.sla_met)],
    ["CSAT", (x) => (x?.rated ? `${pct(x.csat)} of ${x.rated}` : "—")],
    ["Not solved", (x) => (x?.rated ? pct(x.not_solved) : "—")],
  ];
  return (
    <table className="queue compare">
      <thead>
        <tr>
          <th><span className="sr-only">Playbook</span></th>
          <th className="num">All required steps done</th>
          <th className="num">Some skipped</th>
        </tr>
      </thead>
      <tbody>
        {rows.map(([label, fn]) => (
          <tr key={label}>
            <td>{label}</td>
            <td className="num">{fn(f)}</td>
            <td className="num">{fn(s)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function Editor({ pb, onSaved, onCancel }: { pb: Pb; onSaved: () => void; onCancel: () => void }) {
  const [name, setName] = useState(pb.name);
  const [steps, setSteps] = useState<Step[]>(pb.steps.map((s) => ({ ...s })));
  const [error, setError] = useState<string | null>(null);
  const set = (i: number, patch: Partial<Step>) => setSteps((xs) => xs.map((x, j) => (j === i ? { ...x, ...patch } : x)));
  const move = (i: number, d: number) =>
    setSteps((xs) => {
      const j = i + d;
      if (j < 0 || j >= xs.length) return xs;
      const next = [...xs];
      [next[i], next[j]] = [next[j], next[i]];
      return next;
    });
  const save = async () => {
    setError(null);
    try {
      await api(`/playbooks/${pb.id}`, { method: "PUT", body: { name, active: pb.active, steps } });
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };
  return (
    <div className="form playbook-editor">
      <label>
        Name
        <input value={name} onChange={(e) => setName(e.target.value)} maxLength={100} />
      </label>
      {steps.map((s, i) => (
        <div key={s.id ?? `new-${i}`} className="row step-edit flush">
          <span className="muted small">{i + 1}.</span>
          <input className="grow" value={s.text} onChange={(e) => set(i, { text: e.target.value })} maxLength={300} />
          <label className="check small">
            <input type="checkbox" checked={s.required} onChange={(e) => set(i, { required: e.target.checked })} /> required
          </label>
          {s.action && <span className="muted small">{describe(s.action)}</span>}
          <button type="button" className="btn btn-ghost btn-small" onClick={() => move(i, -1)} aria-label="Move up">
            ↑
          </button>
          <button type="button" className="btn btn-ghost btn-small" onClick={() => move(i, 1)} aria-label="Move down">
            ↓
          </button>
          <button type="button" className="btn btn-ghost btn-small" onClick={() => setSteps((xs) => xs.filter((_, j) => j !== i))}>
            Remove
          </button>
        </div>
      ))}
      <div className="row">
        <button type="button" className="btn btn-small" onClick={() => setSteps((xs) => [...xs, { text: "", required: false, action: null }])}>
          Add step
        </button>
        <span className="grow" />
        <button type="button" className="btn btn-ghost btn-small" onClick={onCancel}>
          Cancel
        </button>
        <button type="button" className="btn btn-primary btn-small" onClick={save} disabled={steps.some((s) => s.text.trim().length < 3)}>
          Save
        </button>
      </div>
      {error && <div className="form-error">{error}</div>}
    </div>
  );
}

export default function PlaybooksPage() {
  const { user } = useAuth();
  const canEdit = user?.role === "lead";
  const [days, setDays] = useState(90);
  const data = useApi<{ days: number; playbooks: Pb[] }>(`/playbooks?days=${days}`);
  const [editing, setEditing] = useState<number | null>(null);
  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Playbooks</h1>
          <p className="muted">
            The steps that resolve each kind of problem, shown on every ticket of that theme. Required steps are the ones that,
            skipped, bring the agency back. Each playbook compares tickets that did every required step with those that did not.
          </p>
        </div>
        <select value={days} onChange={(e) => setDays(Number(e.target.value))} className="narrow-select">
          {[30, 90, 180].map((n) => (
            <option key={n} value={n}>
              Last {n} days
            </option>
          ))}
        </select>
      </header>
      {data.loading && !data.data && <Loading />}
      {data.error && <ErrorBox message={data.error} onRetry={data.reload} />}
      <div className="two-col">
        {data.data?.playbooks.map((pb) => (
          <div key={pb.id} className="card">
            <div className="card-head">
              <h3>{pb.name}</h3>
              {canEdit && editing !== pb.id && (
                <button className="btn btn-ghost btn-small" onClick={() => setEditing(pb.id)}>
                  Edit
                </button>
              )}
            </div>
            {editing === pb.id ? (
              <Editor
                pb={pb}
                onCancel={() => setEditing(null)}
                onSaved={() => {
                  setEditing(null);
                  data.reload();
                }}
              />
            ) : (
              <ol className="playbook-steps readonly">
                {pb.steps.map((s) => (
                  <li key={s.id}>
                    {s.text}
                    {s.required && <span className="req"> required</span>}
                    {s.action && <span className="muted small"> · {describe(s.action)}</span>}
                  </li>
                ))}
              </ol>
            )}
            <Compare m={pb.metrics} />
          </div>
        ))}
      </div>
    </div>
  );
}
