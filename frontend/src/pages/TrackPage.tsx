import { useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { ApiError, api, useApi } from "../api/client";
import type { TrackView } from "../api/types";
import { isStaff, useAuth } from "../app/auth";
import { useLiveReload } from "../app/live";
import { StatTile } from "../components/charts";
import { TrackerCard } from "../components/Tracker";
import { Empty, ErrorBox, Loading } from "../components/ui";

interface Stats {
  lookups: number;
  avoided: number;
  became_tickets: number;
  traveller_views: number;
  days: number;
}

export default function TrackPage() {
  const { user } = useAuth();
  const staff = isStaff(user);
  const list = useApi<TrackView[]>("/track", 60_000);
  useLiveReload(list.reload, (ev) => ev.type === "ticket");
  const stats = useApi<Stats>(staff ? "/track/stats?days=30" : null);
  const [params, setParams] = useSearchParams();
  const [ref, setRef] = useState(params.get("tboh") ?? "");
  const [found, setFound] = useState<TrackView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const search = async (e: FormEvent) => {
    e.preventDefault();
    const tboh = ref.trim();
    setFound(null);
    setError(null);
    if (!/^\d{5,12}$/.test(tboh)) {
      setError("A TBOH is 5–12 digits.");
      return;
    }
    setBusy(true);
    try {
      setFound(await api<TrackView>(`/track/${tboh}`));
      setParams({ tboh });
    } catch (err) {
      setError(err instanceof ApiError && err.status === 404 ? "No booking with this TBOH for your agency." : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="page narrow">
      <header className="page-head">
        <div>
          <h1>Track a booking or refund</h1>
          <p className="muted">
            Where is the refund, is the booking confirmed, is someone already on it? The answer comes straight from the
            booking system, so you don't need to raise a ticket to ask.
          </p>
        </div>
      </header>

      {staff && stats.data && (
        <div className="kpis">
          <StatTile label={`Agency lookups, ${stats.data.days} days`} value={String(stats.data.lookups)} note="checked here or on New ticket" />
          <StatTile label="Tickets avoided" value={String(stats.data.avoided)} note="no ticket on that booking within a day" />
          <StatTile label="Traveller link views" value={String(stats.data.traveller_views)} note="opened from a shared status link" />
        </div>
      )}

      <form className="card form track-search" onSubmit={search}>
        <label>
          Booking reference (TBOH)
          <div className="row" style={{ marginTop: 0 }}>
            <input className="grow" value={ref} onChange={(e) => setRef(e.target.value)} inputMode="numeric" placeholder="e.g. 4471777" />
            <button className="btn btn-primary" disabled={busy}>
              {busy ? "Checking…" : "Check status"}
            </button>
          </div>
        </label>
        {error && <div className="form-error">{error}</div>}
      </form>
      {found && <TrackerCard v={found} />}

      <h2 className="section-title">{staff ? "Refunds and bookings to watch" : "Your refunds and bookings to watch"}</h2>
      {list.loading && !list.data && <Loading />}
      {list.error && <ErrorBox message={list.error} onRetry={list.reload} />}
      {list.data && list.data.length === 0 && <Empty title="Nothing pending">No refunds in progress and no unconfirmed bookings.</Empty>}
      {list.data?.filter((v) => v.tboh !== found?.tboh).map((v) => <TrackerCard key={v.tboh} v={v} compact />)}
    </div>
  );
}
