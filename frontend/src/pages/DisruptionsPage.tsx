import { useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { api, useApi } from "../api/client";
import type { IncidentDetail, IncidentSuggestion, IncidentSummary } from "../api/types";
import { useAuth } from "../app/auth";
import { useLiveReload } from "../app/live";
import { Empty, ErrorBox, Loading, PriorityPill, StatusPill, ago, fmt, useNow } from "../components/ui";

interface Overview {
  suggestions: IncidentSuggestion[];
  incidents: IncidentSummary[];
}

function Suggestion({ s, canManage, onDeclared }: { s: IncidentSuggestion; canManage: boolean; onDeclared: (d: IncidentDetail) => void }) {
  const now = useNow();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const declare = async () => {
    setBusy(true);
    setError(null);
    try {
      onDeclared(await api<IncidentDetail>("/incidents", { method: "POST", body: { kind: s.kind, key: s.key } }));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="card suggestion">
      <div className="suggestion-head">
        <span className="badge-rising">
          <span aria-hidden>▲</span> Possible disruption
        </span>
        <span className="muted small">first ticket {ago(s.first_at, now)}, latest {ago(s.last_at, now)}</span>
      </div>
      <h3>{s.title}</h3>
      <p className="small muted">
        {s.kind === "hotel" ? "Same hotel" : "Same supplier"}, supplier-side problems, open, within 48 hours: tickets{" "}
        {s.ticket_ids.map((id, i) => (
          <span key={id}>
            {i > 0 && ", "}
            <Link to={`/tickets/${id}`}>#{id}</Link>
          </span>
        ))}
        .
      </p>
      {error && <div className="form-error">{error}</div>}
      {canManage ? (
        <button className="btn btn-primary btn-small" disabled={busy} onClick={declare}>
          {busy ? "Declaring…" : "Declare incident"}
        </button>
      ) : (
        <span className="muted small">A lead or Escalation Manager can declare it.</span>
      )}
    </div>
  );
}

/** Plan B for everyone in the incident: hold the best free room for each booking, then confirm them all. */
function Rehouse({ id, onDone }: { id: number; onDone: () => void }) {
  const [busy, setBusy] = useState(false);
  const [held, setHeld] = useState<{ ticket_id: number; hotel_name: string; distance_km: number }[] | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const run = async (path: string) => {
    setBusy(true);
    setError(null);
    try {
      if (path === "rehouse") {
        const r = await api<{ held: { ticket_id: number; hotel_name: string; distance_km: number }[] }>(`/incidents/${id}/rehouse`, { method: "POST" });
        setHeld(r.held);
        setMsg(r.held.length ? `Held ${r.held.length} room(s) for 2 hours.` : "Every booking already has a room held or rebooked, or none is free.");
      } else {
        const r = await api<{ confirmed: { ticket_id: number; new_tboh: string; hotel_name: string }[] }>(`/incidents/${id}/confirm-rooms`, { method: "POST" });
        setHeld(null);
        setMsg(`Rebooked ${r.confirmed.length} guest(s); each agency has the new booking in its case.`);
      }
      onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="rehouse">
      <div className="row" style={{ marginTop: 0 }}>
        <button className="btn btn-small" disabled={busy} onClick={() => run("rehouse")}>
          Find rooms for everyone
        </button>
        {held && held.length > 0 && (
          <button className="btn btn-primary btn-small" disabled={busy} onClick={() => run("confirm")}>
            Confirm all {held.length} and tell the agencies
          </button>
        )}
        <span className="muted small">Plan B: the nearest equivalent free room for every affected booking, same dates.</span>
      </div>
      {held && held.length > 0 && (
        <ul className="links small">
          {held.map((h) => (
            <li key={h.ticket_id}>
              #{h.ticket_id} → {h.hotel_name} ({h.distance_km} km)
            </li>
          ))}
        </ul>
      )}
      {msg && <p className="small">{msg}</p>}
      {error && <div className="form-error">{error}</div>}
    </div>
  );
}

function Panel({ id, canManage, onChanged }: { id: number; canManage: boolean; onChanged: () => void }) {
  const data = useApi<IncidentDetail>(`/incidents/${id}`);
  useLiveReload(data.reload, (ev) => ev.type === "ticket");
  const [body, setBody] = useState("");
  const [closing, setClosing] = useState("");
  const [resolveTickets, setResolveTickets] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const now = useNow();

  const call = async (path: string, payload: unknown) => {
    setBusy(true);
    setError(null);
    try {
      data.setData(await api<IncidentDetail>(`/incidents/${id}${path}`, { method: "POST", body: payload }));
      onChanged();
      return true;
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      return false;
    } finally {
      setBusy(false);
    }
  };
  const send = async (e: FormEvent) => {
    e.preventDefault();
    if (await call("/updates", { body })) setBody("");
  };
  const resolve = async (e: FormEvent) => {
    e.preventDefault();
    if (await call("/resolve", { body: closing, resolve_tickets: resolveTickets })) setClosing("");
  };

  if (data.loading && !data.data) return <Loading />;
  if (data.error) return <ErrorBox message={data.error} onRetry={data.reload} />;
  const d = data.data;
  if (!d) return null;
  const open = d.status === "open";

  return (
    <div className="card incident-panel">
      <div className="card-head">
        <h3>
          Incident #{d.id}: {d.title}
        </h3>
        <span className={`pill ${open ? "pill-status-escalated" : "pill-status-resolved"}`}>{open ? "Open" : "Resolved"}</span>
      </div>
      <p className="small muted">
        Owner {d.owner ?? "—"} · declared by {d.created_by} {ago(d.created_at, now)} · {d.tickets} tickets from {d.agencies} agencies,{" "}
        {d.open_tickets} still open
      </p>
      {error && <ErrorBox message={error} />}

      <table className="queue">
        <thead>
          <tr>
            <th>#</th>
            <th>Agency</th>
            <th>Ticket</th>
            <th>Pri</th>
            <th>Status</th>
            <th>Agent</th>
          </tr>
        </thead>
        <tbody>
          {d.members.map((t) => (
            <tr key={t.id}>
              <td className="mono">
                <Link to={`/tickets/${t.id}`}>#{t.id}</Link>
              </td>
              <td>{t.agency_name}</td>
              <td>{t.title}</td>
              <td>
                <PriorityPill p={t.priority} />
              </td>
              <td>
                <StatusPill s={t.status} />
              </td>
              <td>{t.assignee_name ?? <span className="muted">Unassigned</span>}</td>
            </tr>
          ))}
        </tbody>
      </table>

      {open && canManage && <Rehouse id={d.id} onDone={() => { data.reload(); onChanged(); }} />}

      <h4>Updates to every affected agency</h4>
      {d.updates.length === 0 && <p className="muted small">None yet.</p>}
      <ul className="links">
        {d.updates.map((u, i) => (
          <li key={i}>
            <p className="pre">{u.body}</p>
            <div className="muted small">
              {u.actor} · {fmt(u.at)} · sent to {u.tickets} ticket{u.tickets === 1 ? "" : "s"}
            </div>
          </li>
        ))}
      </ul>

      {open && canManage && (
        <>
          <form className="form" onSubmit={send}>
            <label>
              One update to all {d.open_tickets} open tickets (each agency sees it; agencies who emailed get an email)
              <textarea value={body} onChange={(e) => setBody(e.target.value)} rows={3} minLength={3} required />
            </label>
            <div>
              <button className="btn btn-primary" disabled={busy || body.trim().length < 3}>
                Send to {d.agencies} agencies
              </button>
            </div>
          </form>
          <form className="form resolve-form" onSubmit={resolve}>
            <label>
              Closing message
              <textarea value={closing} onChange={(e) => setClosing(e.target.value)} rows={2} minLength={3} required />
            </label>
            <label className="check">
              <input type="checkbox" checked={resolveTickets} onChange={(e) => setResolveTickets(e.target.checked)} /> Resolve every open ticket in
              this incident
            </label>
            <div>
              <button className="btn" disabled={busy || closing.trim().length < 3}>
                Resolve incident
              </button>
            </div>
          </form>
        </>
      )}
    </div>
  );
}

export default function DisruptionsPage() {
  const { user } = useAuth();
  const canManage = user?.role === "lead" || user?.role === "em";
  const data = useApi<Overview>("/incidents", 60_000);
  useLiveReload(data.reload, (ev) => ev.type === "ticket");
  const [params, setParams] = useSearchParams();
  const selected = Number(params.get("i")) || null;
  const select = (id: number) => setParams({ i: String(id) });
  const now = useNow();

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Disruptions</h1>
          <p className="muted">
            When several agencies hit the same hotel or supplier at once, handle it as one incident: one owner, one update
            to everyone, one resolution. Agents keep their tickets.
          </p>
        </div>
      </header>
      {data.loading && !data.data && <Loading />}
      {data.error && <ErrorBox message={data.error} onRetry={data.reload} />}
      {data.data && (
        <>
          {data.data.suggestions.map((s) => (
            <Suggestion
              key={`${s.kind}:${s.key}`}
              s={s}
              canManage={canManage}
              onDeclared={(d) => {
                data.reload();
                select(d.id);
              }}
            />
          ))}
          {data.data.suggestions.length === 0 && data.data.incidents.length === 0 && (
            <Empty title="No disruptions">Nothing suggests a hotel or supplier is hitting several agencies right now.</Empty>
          )}
          {data.data.incidents.length > 0 && (
            <div className="card table-card">
              <table className="queue">
                <thead>
                  <tr>
                    <th>Incident</th>
                    <th>Owner</th>
                    <th className="num">Tickets</th>
                    <th className="num">Agencies</th>
                    <th>Status</th>
                    <th>Declared</th>
                  </tr>
                </thead>
                <tbody>
                  {data.data.incidents.map((i) => (
                    <tr key={i.id} className={selected === i.id ? "row-open" : ""} onClick={() => select(i.id)} style={{ cursor: "pointer" }}>
                      <td>
                        <strong>#{i.id}</strong> {i.title}
                      </td>
                      <td>{i.owner ?? "—"}</td>
                      <td className="num">
                        {i.open_tickets}/{i.tickets} open
                      </td>
                      <td className="num">{i.agencies}</td>
                      <td>
                        <span className={`pill ${i.status === "open" ? "pill-status-escalated" : "pill-status-resolved"}`}>{i.status}</span>
                      </td>
                      <td className="small">{ago(i.created_at, now)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {selected && <Panel key={selected} id={selected} canManage={canManage} onChanged={data.reload} />}
        </>
      )}
    </div>
  );
}
