import { useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { ApiError, api, newKey, useApi } from "../api/client";
import { isStaff, useAuth } from "../app/auth";
import HotelTime from "../components/HotelTime";
import type { Booking, Meta, TicketDetail, TrackView } from "../api/types";
import { TierBadge, hours } from "../components/Tier";
import { TrackerCard } from "../components/Tracker";

interface Suggestion {
  intent: string;
  label: string;
  confidence: number;
}

export default function NewTicketPage() {
  const { user } = useAuth();
  const staff = isStaff(user);
  const navigate = useNavigate();
  const meta = useApi<Meta>("/meta");
  const agencies = useApi<{ id: number; name: string; region: string }[]>(staff ? "/agencies" : null);
  const account = useApi<{ tier: string; tier_label: string; targets: Record<string, number> }>(staff ? null : "/accounts/mine");

  const [agencyId, setAgencyId] = useState("");
  const [tboh, setTboh] = useState("");
  const [booking, setBooking] = useState<Booking | null>(null);
  const [bookingMsg, setBookingMsg] = useState<string | null>(null);
  const [tracked, setTracked] = useState<TrackView | null>(null);
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [priority, setPriority] = useState("P3");
  const [intent, setIntent] = useState("");
  const [suggestion, setSuggestion] = useState<Suggestion | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // One key per version of the form: retrying or double-clicking never creates a second ticket.
  const [submitKey, setSubmitKey] = useState(newKey);
  useEffect(() => setSubmitKey(newKey()), [title, description, tboh, priority, intent, agencyId]);

  // Live intent suggestion while typing.
  useEffect(() => {
    const text = `${title}\n${description}`.trim();
    if (text.length < 12) {
      setSuggestion(null);
      return;
    }
    const id = window.setTimeout(() => {
      api<Suggestion[]>("/intents/suggest", { method: "POST", body: { text } })
        .then((s) => setSuggestion(s[0] ?? null))
        .catch(() => setSuggestion(null));
    }, 400);
    return () => window.clearTimeout(id);
  }, [title, description]);

  const lookup = async () => {
    setBooking(null);
    setBookingMsg(null);
    setTracked(null);
    const ref = tboh.trim();
    if (!ref) return;
    if (!/^\d{5,12}$/.test(ref)) {
      setBookingMsg("A TBOH is 5–12 digits.");
      return;
    }
    try {
      setBooking(await api<Booking>(`/bookings/${ref}`));
      // Self-service first: if the answer is already known, say so before they write.
      api<TrackView>(`/track/${ref}?source=new_ticket`).then(setTracked, () => setTracked(null));
    } catch (e) {
      setBookingMsg(e instanceof ApiError && e.status === 404 ? "No booking with this TBOH for your agency." : String(e));
    }
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const t = await api<TicketDetail>("/tickets", {
        method: "POST",
        idempotencyKey: submitKey,
        body: {
          title,
          description,
          priority,
          tboh: tboh.trim() || null,
          intent: intent || null,
          agency_id: staff ? Number(agencyId) || null : null,
        },
      });
      navigate(`/tickets/${t.id}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="page narrow">
      <header className="page-head">
        <div>
          <h1>New ticket</h1>
          <p className="muted">Give us the TBOH and we pull the hotel, check-in and last cancellation date for you.</p>
          {account.data && (
            <p className="small service-level">
              <TierBadge tier={account.data.tier} /> Your service level: we aim to resolve{" "}
              {["P1", "P2", "P3", "P4"].map((p) => `${p} within ${hours(account.data!.targets[p])}`).join(", ")}, and
              sooner when check-in or the last cancellation date is close.
            </p>
          )}
        </div>
      </header>

      <form onSubmit={submit} className="card form">
        {staff && (
          <label>
            Agency
            <select value={agencyId} onChange={(e) => setAgencyId(e.target.value)} required>
              <option value="">Choose an agency…</option>
              {agencies.data?.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name} ({a.region})
                </option>
              ))}
            </select>
          </label>
        )}

        <label>
          Booking reference (TBOH)
          <input
            value={tboh}
            onChange={(e) => setTboh(e.target.value)}
            onBlur={lookup}
            inputMode="numeric"
            placeholder="e.g. 4471882"
          />
        </label>
        {bookingMsg && <div className="form-error">{bookingMsg}</div>}
        {booking && (
          <div className="booking">
            <strong>{booking.hotel_name}</strong>, {booking.city} · {booking.supplier_name}
            <div className="muted small">
              Check-in <HotelTime ts={booking.check_in} tz={booking.hotel_tz} compact /> · LCD{" "}
              <HotelTime ts={booking.lcd} tz={booking.hotel_tz} compact /> · booking {booking.status}
            </div>
          </div>
        )}

        {tracked && (tracked.refund || tracked.open_cases.length > 0) && (
          <div className="tracker-hint">
            <div className="small">
              <strong>{tracked.advice.needs_ticket ? "Before you write:" : "You may not need a ticket."}</strong>
            </div>
            <TrackerCard v={tracked} compact share={!staff} />
          </div>
        )}

        <label>
          Subject
          <input value={title} onChange={(e) => setTitle(e.target.value)} maxLength={200} required />
        </label>
        <label>
          What happened?
          <textarea value={description} onChange={(e) => setDescription(e.target.value)} rows={5} maxLength={5000} required />
        </label>

        <div className="row">
          <label className="grow">
            Intent
            <select value={intent} onChange={(e) => setIntent(e.target.value)}>
              <option value="">Auto-detect{suggestion ? `: ${suggestion.label}` : ""}</option>
              {meta.data?.intents.map((i) => (
                <option key={i.key} value={i.key}>
                  {i.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            Priority
            <select value={priority} onChange={(e) => setPriority(e.target.value)}>
              {(staff ? meta.data?.priorities : meta.data?.agency_priorities)?.map((p) => (
                <option key={p}>{p}</option>
              ))}
            </select>
          </label>
        </div>
        {!staff && (
          <div className="muted small">
            Agencies choose P2 to P4. A ticket becomes P1 automatically within 24 hours of check-in or the last
            cancellation date.
          </div>
        )}
        {suggestion && !intent && (
          <div className="muted small">
            Looks like <strong>{suggestion.label}</strong> ({Math.round(suggestion.confidence * 100)}% confident).
          </div>
        )}

        {error && <div className="form-error">{error}</div>}
        <div>
          <button className="btn btn-primary" disabled={busy}>
            {busy ? "Creating…" : "Create ticket"}
          </button>
        </div>
      </form>
    </div>
  );
}
