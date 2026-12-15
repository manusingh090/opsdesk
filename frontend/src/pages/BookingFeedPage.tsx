import { useState } from "react";
import { Link } from "react-router-dom";
import { api, useApi } from "../api/client";
import { useAuth } from "../app/auth";
import { useLiveReload } from "../app/live";
import { formatMoney } from "../components/Money";
import { Empty, ErrorBox, Loading, fmt } from "../components/ui";

interface FeedBooking {
  tboh: string;
  agency: string | null;
  hotel_name: string;
  supplier_name: string;
  check_in: string;
  lcd: string | null;
  status: string;
  amount: number | null;
  currency: string | null;
  open_ticket_id: number | null;
  proactive: { rule: string; ticket_id: number | null; detected_at: string }[];
}

interface Opened {
  ticket_id: number;
  tboh: string;
  rule: string;
  title: string;
}

const RULE_LABEL: Record<string, string> = {
  unconfirmed_near_checkin: "Unconfirmed near check-in",
  supplier_cancelled: "Supplier cancelled",
};

export default function BookingFeedPage() {
  const { user } = useAuth();
  const feed = useApi<FeedBooking[]>("/booking-feed");
  useLiveReload(feed.reload, (ev) => ev.type === "ticket");
  const [opened, setOpened] = useState<Opened[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const canRun = user?.role === "lead" || user?.role === "em";

  const send = async (tboh: string, status: string) => {
    setBusy(tboh);
    setError(null);
    try {
      const r = await api<{ opened: Opened[] }>(`/booking-feed/${tboh}`, {
        method: "POST",
        body: { status },
      });
      setOpened(r.opened);
      feed.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const runNow = async () => {
    setBusy("run");
    setError(null);
    try {
      const r = await api<{ opened: Opened[] }>("/proactive/run", {
        method: "POST",
      });
      setOpened(r.opened);
      feed.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Booking feed</h1>
          <p className="muted">
            Demo stand-in for the TBO booking system. Change a booking's status
            the way the booking system would report it; the proactive watch
            opens a case before the agency has to write (it also checks every
            minute).
          </p>
        </div>
        {canRun && (
          <button
            className="btn btn-primary"
            disabled={busy === "run"}
            onClick={runNow}
          >
            {busy === "run" ? "Checking…" : "Run the watch now"}
          </button>
        )}
      </header>

      {error && <ErrorBox message={error} />}
      {opened && (
        <div className="state">
          {opened.length === 0 ? (
            <span>
              Nothing new: no booking needs a proactive case right now.
            </span>
          ) : (
            opened.map((o) => (
              <span key={o.ticket_id}>
                <strong>Case opened before the agency wrote:</strong> {o.title}{" "}
                <Link to={`/tickets/${o.ticket_id}`} className="btn btn-small">
                  Open #{o.ticket_id}
                </Link>
              </span>
            ))
          )}
        </div>
      )}

      {feed.loading && !feed.data && <Loading />}
      {feed.error && <ErrorBox message={feed.error} onRetry={feed.reload} />}
      {feed.data && feed.data.length === 0 && <Empty title="No bookings" />}
      {feed.data && feed.data.length > 0 && (
        <div className="card table-card">
          <table className="queue">
            <thead>
              <tr>
                <th>Booking</th>
                <th>Agency</th>
                <th>Check-in</th>
                <th className="num">Value</th>
                <th>Status</th>
                <th>Case</th>
                <th>Report from the booking system</th>
              </tr>
            </thead>
            <tbody>
              {feed.data.map((b) => (
                <tr key={b.tboh}>
                  <td>
                    <span className="mono">{b.tboh}</span>
                    <div className="muted small">
                      {b.hotel_name} · {b.supplier_name}
                    </div>
                  </td>
                  <td>{b.agency}</td>
                  <td className="small">{fmt(b.check_in)}</td>
                  <td className="num">
                    {b.amount != null && b.currency
                      ? formatMoney(b.amount, b.currency)
                      : "—"}
                  </td>
                  <td>
                    <span
                      className={`pill ${b.status === "confirmed" ? "pill-status-resolved" : b.status === "supplier_cancelled" ? "pill-p1" : "pill-p2"}`}
                    >
                      {b.status === "supplier_cancelled"
                        ? "Supplier cancelled"
                        : b.status}
                    </span>
                  </td>
                  <td className="small">
                    {b.proactive.map((p) => (
                      <div key={p.rule}>
                        {p.ticket_id ? (
                          <Link to={`/tickets/${p.ticket_id}`}>
                            #{p.ticket_id}
                          </Link>
                        ) : (
                          "—"
                        )}{" "}
                        opened by OpsDesk · {RULE_LABEL[p.rule] ?? p.rule}
                      </div>
                    ))}
                    {b.proactive.length === 0 &&
                      (b.open_ticket_id ? (
                        <Link to={`/tickets/${b.open_ticket_id}`}>
                          #{b.open_ticket_id} open
                        </Link>
                      ) : (
                        <span className="muted">—</span>
                      ))}
                  </td>
                  {/* oxlint-disable-next-line jsx-a11y/control-has-associated-label -- the buttons inside carry their own text */}
                  <td>
                    <div className="row wrap flush">
                      <button
                        className="btn btn-small"
                        disabled={busy === b.tboh}
                        onClick={() => send(b.tboh, "supplier_cancelled")}
                      >
                        Supplier cancels
                      </button>
                      <button
                        className="btn btn-small"
                        disabled={busy === b.tboh}
                        onClick={() => send(b.tboh, "on request")}
                      >
                        Still on request
                      </button>
                      <button
                        className="btn btn-small btn-ghost"
                        disabled={busy === b.tboh}
                        onClick={() => send(b.tboh, "confirmed")}
                      >
                        Confirmed
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
