import { useMemo, useState } from "react";
import { api, newKey, useApi } from "../../api/client";
import type { ReminderItem, TicketDetail } from "../../api/types";
import { useLiveReload } from "../../app/live";
import { fmt } from "../../components/ui";

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;

interface Preset {
  label: string;
  at: Date;
}

/** The quick choices. Times are in your own time zone; "before check-in" counts back from the real instant. */
export function presets(now: number, checkIn: string | null): Preset[] {
  const tomorrow9 = new Date(now);
  tomorrow9.setDate(tomorrow9.getDate() + 1);
  tomorrow9.setHours(9, 0, 0, 0);
  const list: Preset[] = [
    { label: "In 1 hour", at: new Date(now + HOUR) },
    { label: "In 4 hours", at: new Date(now + 4 * HOUR) },
    { label: "Tomorrow 09:00", at: tomorrow9 },
  ];
  const before = checkIn ? Date.parse(checkIn) - 3 * HOUR : NaN;
  if (before > now + 2 * MINUTE) list.push({ label: "3h before check-in", at: new Date(before) });
  return list;
}

/** "Remind me" on a ticket: only for you, never hides the ticket or pauses its SLA. */
export default function Reminders({ t, onClose }: { t: TicketDetail; onClose: () => void }) {
  const mine = useApi<ReminderItem[]>(`/tickets/${t.id}/reminders`);
  useLiveReload(mine.reload, (ev) => ev.type === "reminders");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [key, setKey] = useState(newKey); // one per reminder being set, reused if the same click is retried
  const choices = useMemo(() => presets(Date.now(), t.check_in), [t.check_in]);

  const set = async (at: Date) => {
    setBusy(true);
    setError(null);
    try {
      await api(`/tickets/${t.id}/reminders`, { method: "POST", body: { due_at: at.toISOString(), note }, idempotencyKey: key });
      setNote("");
      setKey(newKey());
      mine.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not set the reminder");
    } finally {
      setBusy(false);
    }
  };

  const cancel = async (id: number) => {
    setError(null);
    try {
      await api(`/reminders/${id}`, { method: "DELETE" });
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not cancel the reminder");
    }
    mine.reload();
  };

  return (
    <div className="case-panel case-panel-form reminders">
      <label>
        Remind me (only you see this; the ticket stays in the queue and its SLA keeps running)
        <input
          value={note}
          maxLength={300}
          onChange={(e) => setNote(e.target.value)}
          onKeyDown={(e) => e.key === "Escape" && onClose()}
          placeholder="What to follow up on (optional)"
          autoFocus
        />
      </label>
      <div className="row reminder-presets">
        {choices.map((c) => (
          <button key={c.label} type="button" className="btn btn-small" disabled={busy} onClick={() => set(c.at)} title={fmt(c.at.toISOString())}>
            {c.label}
          </button>
        ))}
        <button type="button" className="btn btn-small btn-ghost" onClick={onClose}>
          Close
        </button>
      </div>
      {error && <div className="form-error">{error}</div>}
      {(mine.data ?? []).length > 0 && (
        <ul className="reminder-list">
          {mine.data!.map((r) => (
            <li key={r.id}>
              <span className="tabular">{fmt(r.due_at)}</span>
              <span className="muted">{r.note || "Follow up on this ticket"}</span>
              <button type="button" className="btn btn-ghost btn-small" onClick={() => cancel(r.id)} aria-label={`Cancel the reminder at ${fmt(r.due_at)}`}>
                Cancel
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
