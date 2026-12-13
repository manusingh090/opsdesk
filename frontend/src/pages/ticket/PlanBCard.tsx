import { useState } from "react";
import { api } from "../../api/client";
import type { TicketDetail } from "../../api/types";
import { formatMoney } from "../../components/Money";
import { duration } from "../../components/ui";

interface Option {
  inventory_id: number;
  hotel_name: string;
  stars: number;
  supplier_name: string;
  distance_km: number;
  nights: number;
  total_in_booking: number;
  difference: number;
  currency: string;
  rooms_left: number;
  lower_stars: boolean;
  liability: "supplier" | "agency";
  who_pays: string;
}

interface Rebooking {
  id: number;
  status: "held" | "confirmed" | "released";
  hotel_name: string;
  stars: number;
  distance_km: number;
  nights: number;
  total_in_booking: number;
  difference: number;
  currency: string;
  liability: string;
  hold_expires_at: string;
  new_tboh: string | null;
  held_by: string;
  claim: number | null;
}

interface PlanB {
  booking: { tboh: string; hotel_name: string; city: string; stars: number | null; nights: number; paid: number | null; currency: string; status: string };
  liability: "supplier" | "agency";
  options: Option[];
  rebookings: Rebooking[];
}

const stars = (n: number) => "★".repeat(n);

/** Find an equivalent room nearby, hold it, confirm it: the stay is solved, not just tracked. */
export default function PlanBCard({ t, now, onChanged }: { t: TicketDetail; now: number; onChanged: () => void }) {
  const [data, setData] = useState<PlanB | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!t.tboh) return null;
  const closed = t.status === "resolved" || t.status === "closed";

  const call = async (path: string, method = "GET", body?: unknown) => {
    setBusy(true);
    setError(null);
    try {
      setData(await api<PlanB>(path, { method, body }));
      if (method !== "GET") onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const active = data?.rebookings.find((r) => r.status === "held" || r.status === "confirmed");
  return (
    <div className="card planb">
      <div className="card-head">
        <h3>Plan B: a room nearby</h3>
        {!data && (
          <button className="btn btn-small" disabled={busy} onClick={() => call(`/tickets/${t.id}/planb`)}>
            {busy ? "Searching…" : "Find rooms"}
          </button>
        )}
      </div>
      {!data && <p className="muted small">Guest refused, booking lost or the supplier cancelled? Find an equivalent room nearby for the same dates.</p>}
      {error && <div className="form-error">{error}</div>}
      {data && (
        <>
          <p className="small muted">
            {data.booking.hotel_name} {data.booking.stars ? stars(data.booking.stars) : ""} · {data.booking.city} · {data.booking.nights} night
            {data.booking.nights === 1 ? "" : "s"}
            {data.booking.paid != null ? ` · paid ${formatMoney(data.booking.paid, data.booking.currency)}` : ""} ·{" "}
            <strong>{data.liability === "supplier" ? "Supplier at fault: TBO covers any difference and claims it back" : "Any difference is agreed with the agency"}</strong>
          </p>
          {active ? (
            <div className={`planb-active planb-${active.status}`}>
              <div>
                <strong>
                  {active.status === "held" ? "Held" : "Rebooked"}: {active.hotel_name} {stars(active.stars)}
                </strong>{" "}
                <span className="muted small">
                  {active.distance_km} km · {formatMoney(active.total_in_booking, active.currency)} for {active.nights} night
                  {active.nights === 1 ? "" : "s"}
                </span>
              </div>
              {active.status === "held" ? (
                <>
                  <div className="small muted">
                    Held by {active.held_by}; released automatically in {duration((Date.parse(active.hold_expires_at) - now) / 1000)} unless confirmed.
                  </div>
                  {!closed && (
                    <div className="row">
                      <button className="btn btn-primary btn-small" disabled={busy} onClick={() => call(`/rebookings/${active.id}/confirm`, "POST")}>
                        Confirm and tell the agency
                      </button>
                      <button className="btn btn-ghost btn-small" disabled={busy} onClick={() => call(`/rebookings/${active.id}/release`, "POST")}>
                        Release
                      </button>
                    </div>
                  )}
                </>
              ) : (
                <div className="small">
                  New booking <span className="mono">{active.new_tboh}</span>; the agency has the details in the conversation.
                  {active.claim ? ` Supplier claim recorded: ${formatMoney(active.claim, active.currency)}.` : ""}
                </div>
              )}
            </div>
          ) : (
            <ul className="planb-options">
              {data.options.length === 0 && <li className="muted small">No equivalent rooms free nearby.</li>}
              {data.options.map((o, i) => (
                <li key={o.inventory_id}>
                  <div className="grow">
                    <strong>{o.hotel_name}</strong> <span className="stars">{stars(o.stars)}</span>
                    {i === 0 && <span className="chip chip-ok">Best match</span>}
                    {o.lower_stars && <span className="chip chip-flag">one star lower</span>}
                    <div className="small muted">
                      {o.distance_km} km away · {formatMoney(o.total_in_booking, o.currency)} for {o.nights} night{o.nights === 1 ? "" : "s"} · {o.rooms_left} room
                      {o.rooms_left === 1 ? "" : "s"} left
                    </div>
                    <div className={`small ${o.difference > 0 ? "warn-text" : "good"}`}>{o.who_pays}</div>
                  </div>
                  {!closed && (
                    <button className="btn btn-small" disabled={busy} onClick={() => call(`/tickets/${t.id}/planb/hold`, "POST", { inventory_id: o.inventory_id })}>
                      Hold room
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}
