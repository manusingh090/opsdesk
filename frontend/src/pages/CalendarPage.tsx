import { useState, type FormEvent } from "react";
import { api, useApi } from "../api/client";
import { useAuth } from "../app/auth";
import { ErrorBox, Loading, fmt } from "../components/ui";

interface Region {
  code: string;
  label: string;
  tz: string;
  holidays: { id: number; day: string; name: string; past: boolean }[];
  preview: Record<string, { due_at: string; basis: string; added_hours: number }>;
}

interface Calendar {
  priorities: string[];
  regions: Region[];
}

const dayLabel = (d: string) =>
  new Date(`${d}T00:00:00`).toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short", year: "numeric" });

export default function CalendarPage() {
  const { user } = useAuth();
  const canEdit = user?.role === "lead";
  const cal = useApi<Calendar>("/calendar");
  const [region, setRegion] = useState("EU");
  const [day, setDay] = useState("");
  const [name, setName] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const add = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      const r = await api<{ tickets_updated: number }>("/calendar", { method: "POST", body: { region, day, name } });
      setNote(`Added. ${r.tickets_updated} open P3/P4 ticket(s) in that region got a new deadline.`);
      setName("");
      setDay("");
      cal.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };
  const remove = async (id: number, label: string) => {
    if (!window.confirm(`Remove ${label}? Open P3/P4 tickets in that region are recalculated.`)) return;
    try {
      const r = await api<{ tickets_updated: number }>(`/calendar/${id}`, { method: "DELETE" });
      setNote(`Removed. ${r.tickets_updated} ticket(s) got a new deadline.`);
      cal.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>SLA calendar</h1>
          <p className="muted">
            P3 and P4 targets skip the public holidays of the agency's region (midnight to midnight, local time). P1 and
            P2 are travel emergencies and run every day, and check-in and the last cancellation date are never moved.
            While a ticket is Pending (waiting for the agency) its priority clock is paused too.
          </p>
        </div>
      </header>
      {error && <ErrorBox message={error} />}
      {note && <div className="state">{note}</div>}
      {canEdit && cal.data && (
        <form className="card calendar-add" onSubmit={add}>
          <label>
            Region
            <select value={region} onChange={(e) => setRegion(e.target.value)}>
              {cal.data.regions.map((r) => (
                <option key={r.code} value={r.code}>
                  {r.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            Day
            <input type="date" value={day} onChange={(e) => setDay(e.target.value)} required />
          </label>
          <label className="calendar-name">
            Name
            <input value={name} onChange={(e) => setName(e.target.value)} maxLength={100} placeholder="e.g. Eid al-Fitr" required />
          </label>
          <button className="btn btn-primary">Add holiday</button>
        </form>
      )}
      {cal.loading && !cal.data && <Loading />}
      {cal.error && <ErrorBox message={cal.error} onRetry={cal.reload} />}
      <div className="calendar-grid">
        {cal.data?.regions.map((r) => (
          <div key={r.code} className="card">
            <div className="card-head">
              <h3>{r.label}</h3>
              <span className="muted small">{r.tz}</span>
            </div>
            <div className="small calendar-preview">
              A ticket raised now:{" "}
              {cal.data!.priorities.map((p) => (
                <div key={p}>
                  <strong>{p}</strong> due {fmt(r.preview[p].due_at)}
                  {r.preview[p].added_hours > 0 && <span className="warn-text"> (+{r.preview[p].added_hours}h for holidays)</span>}
                </div>
              ))}
            </div>
            <ul className="holiday-list">
              {r.holidays.filter((h) => !h.past).slice(0, 8).map((h) => (
                <li key={h.id}>
                  <span>{dayLabel(h.day)}</span>
                  <span className="grow">{h.name}</span>
                  {canEdit && (
                    <button className="btn btn-ghost btn-small" onClick={() => remove(h.id, `${h.name} (${h.day})`)}>
                      Remove
                    </button>
                  )}
                </li>
              ))}
              {r.holidays.filter((h) => !h.past).length === 0 && <li className="muted">No holidays set</li>}
            </ul>
          </div>
        ))}
      </div>
    </div>
  );
}
