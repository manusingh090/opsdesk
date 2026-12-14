import { useState, type FormEvent } from "react";
import { api, useApi } from "../api/client";
import LearnedReplies from "../components/LearnedReplies";
import { useAuth } from "../app/auth";
import { ErrorBox, Loading, fmt } from "../components/ui";
import type { Meta, ReplyTemplate } from "../api/types";

interface Listing {
  templates: ReplyTemplate[];
  fields: Record<string, string>;
}

type Draft = Pick<ReplyTemplate, "name" | "body" | "intent" | "channel">;
const EMPTY: Draft = { name: "", body: "", intent: null, channel: "agency" };
const CHANNEL_LABEL = { agency: "Agency reply", supplier: "Supplier and hotel" } as const;

function Editor({
  initial,
  fields,
  intents,
  onSave,
  onCancel,
}: {
  initial: Draft;
  fields: Record<string, string>;
  intents: Meta["intents"];
  onSave: (d: Draft) => Promise<void>;
  onCancel: () => void;
}) {
  const [d, setD] = useState<Draft>(initial);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await onSave(d);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="form tpl-editor" onSubmit={submit}>
      <div className="row wrap">
        <label className="grow">
          Name
          <input value={d.name} onChange={(e) => setD({ ...d, name: e.target.value })} maxLength={80} required autoFocus />
        </label>
        <label>
          Used in
          <select value={d.channel} onChange={(e) => setD({ ...d, channel: e.target.value as Draft["channel"] })}>
            <option value="agency">{CHANNEL_LABEL.agency}</option>
            <option value="supplier">{CHANNEL_LABEL.supplier}</option>
          </select>
        </label>
        <label>
          Suggested for
          <select value={d.intent ?? ""} onChange={(e) => setD({ ...d, intent: e.target.value || null })}>
            <option value="">Any issue</option>
            {intents.map((i) => (
              <option key={i.key} value={i.key}>
                {i.label}
              </option>
            ))}
          </select>
        </label>
      </div>
      <label>
        Text
        <textarea value={d.body} onChange={(e) => setD({ ...d, body: e.target.value })} rows={7} maxLength={5000} required />
      </label>
      <p className="muted small">
        Fields filled from the ticket:{" "}
        {Object.entries(fields).map(([k, label], i) => (
          <span key={k} title={label}>
            {i > 0 && ", "}
            <code>{`{${k}}`}</code>
          </span>
        ))}
        . A field the ticket has no value for shows as <code>[field]</code> for the agent to fill in.
      </p>
      {error && <div className="form-error">{error}</div>}
      <div className="row">
        <button className="btn btn-small btn-primary" disabled={busy}>
          Save
        </button>
        <button type="button" className="btn btn-small btn-ghost" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

export default function TemplatesPage() {
  const { user } = useAuth();
  const canEdit = user?.role === "lead" || user?.role === "em";
  const data = useApi<Listing>("/templates");
  const meta = useApi<Meta>("/meta");
  const [editing, setEditing] = useState<number | "new" | null>(null);
  const [error, setError] = useState<string | null>(null);

  if (data.loading && !data.data) return <Loading />;
  if (data.error) return <ErrorBox message={data.error} onRetry={data.reload} />;
  const d = data.data;
  if (!d) return null;
  const intents = meta.data?.intents ?? [];
  const intentLabel = (k: string | null) => (k ? intents.find((i) => i.key === k)?.label ?? k : "Any issue");

  const save = async (id: number | "new", draft: Draft) => {
    if (id === "new") await api("/templates", { method: "POST", body: draft });
    else await api(`/templates/${id}`, { method: "PATCH", body: draft });
    setEditing(null);
    data.reload();
  };
  const setActive = async (t: ReplyTemplate, active: boolean) => {
    setError(null);
    try {
      await api(`/templates/${t.id}`, { method: "PATCH", body: { active } });
      data.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  const groups = (["agency", "supplier"] as const).map((ch) => [ch, d.templates.filter((t) => t.channel === ch)] as const);

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Reply templates</h1>
          <p className="muted">
            Saved replies agents insert from the reply box, with the ticket's details filled in. Agents always edit
            before sending; nothing goes out on its own.
            {!canEdit && " Only an ops lead or EM can change them."}
          </p>
        </div>
        {canEdit && editing === null && (
          <button className="btn btn-primary btn-small" onClick={() => setEditing("new")}>
            New template
          </button>
        )}
      </header>
      {error && <div className="form-error">{error}</div>}
      {canEdit && <LearnedReplies onApproved={data.reload} />}
      {editing === "new" && (
        <div className="card">
          <h3>New template</h3>
          <Editor initial={EMPTY} fields={d.fields} intents={intents} onSave={(draft) => save("new", draft)} onCancel={() => setEditing(null)} />
        </div>
      )}
      {groups.map(([ch, list]) => (
        <section key={ch} className="card">
          <h3>{CHANNEL_LABEL[ch]}</h3>
          {list.length === 0 && <p className="muted small">No templates yet.</p>}
          <ul className="tpl-list">
            {list.map((t) => (
              <li key={t.id} className={t.active ? "" : "tpl-retired"}>
                {editing === t.id ? (
                  <Editor
                    initial={{ name: t.name, body: t.body, intent: t.intent, channel: t.channel }}
                    fields={d.fields}
                    intents={intents}
                    onSave={(draft) => save(t.id, draft)}
                    onCancel={() => setEditing(null)}
                  />
                ) : (
                  <>
                    <div className="tpl-row">
                      <strong>{t.name}</strong>
                      <span className="chip">{intentLabel(t.intent)}</span>
                      {!t.active && <span className="chip">Retired</span>}
                      {canEdit && (
                        <span className="push-right row-actions">
                          <button className="btn btn-small btn-ghost" onClick={() => setEditing(t.id)} disabled={editing !== null}>
                            Edit
                          </button>
                          <button className="btn btn-small btn-ghost" onClick={() => setActive(t, !t.active)}>
                            {t.active ? "Retire" : "Restore"}
                          </button>
                        </span>
                      )}
                    </div>
                    <p className="pre small tpl-body">{t.body}</p>
                    <p className="muted small">
                      Last changed by {t.updated_by_label} · {fmt(t.updated_at)}
                    </p>
                  </>
                )}
              </li>
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}
