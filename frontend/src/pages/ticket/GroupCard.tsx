import { useState } from "react";
import { Link } from "react-router-dom";
import { api, useApi } from "../../api/client";
import type { TicketDetail } from "../../api/types";
import { ErrorBox } from "../../components/ui";

interface Room {
  tboh: string;
  status: string;
  status_label: string;
  confirmed: boolean;
  nights: number | null;
  reconfirmation: string | null;
  ticket_id: number | null;
  this: boolean;
}

interface Group {
  group_ref: string;
  hotel_name: string;
  city: string | null;
  rooms: Room[];
  counts: { rooms: number; confirmed: number; asked: number };
  can_reconfirm: number;
}

/** Staff ticket page: every room of a group booking, and one action to ask the hotel to reconfirm the rest. */
export default function GroupCard({ t, onChanged }: { t: TicketDetail; onChanged: () => void }) {
  const g = useApi<Group | null>(t.tboh ? `/tickets/${t.id}/group` : null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const d = g.data;
  if (!d) return null;

  const reconfirm = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await api<{ asked: number }>(`/tickets/${t.id}/group/reconfirm`, { method: "POST" });
      setNote(r.asked ? `Asked ${d.hotel_name} to reconfirm ${r.asked} room(s) by no-login link.` : "Every unconfirmed room was already asked.");
      g.reload();
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card group-card">
      <div className="card-head">
        <h3>
          Group booking {d.group_ref} · {d.hotel_name}
        </h3>
        <span className="muted small">
          {d.counts.confirmed} of {d.counts.rooms} rooms confirmed{d.counts.asked ? ` · ${d.counts.asked} asked to reconfirm` : ""}
        </span>
      </div>
      <ul className="group-rooms">
        {d.rooms.map((r) => (
          <li key={r.tboh} className={`group-room${r.confirmed ? " ok" : " open"}${r.this ? " this" : ""}`}>
            <span className="tboh">{r.tboh}</span>
            <span className="small">{r.confirmed ? "Confirmed" : r.status_label}</span>
            {r.reconfirmation === "requested" && <span className="small muted">asked</span>}
            {r.ticket_id && !r.this && (
              <Link className="small" to={`/tickets/${r.ticket_id}`}>
                #{r.ticket_id}
              </Link>
            )}
            {r.this && <span className="small muted">this ticket</span>}
          </li>
        ))}
      </ul>
      {error && <ErrorBox message={error} />}
      {note && <div className="state">{note}</div>}
      <div className="actions">
        <button className="btn btn-small btn-primary" disabled={busy || d.can_reconfirm === 0} onClick={reconfirm}>
          {d.can_reconfirm
            ? `Ask the hotel to reconfirm ${d.can_reconfirm} unconfirmed room${d.can_reconfirm === 1 ? "" : "s"}`
            : "Every unconfirmed room has been asked"}
        </button>
        <span className="muted small">Tickets about any room of the group join this case.</span>
      </div>
    </div>
  );
}
