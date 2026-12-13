import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import type { PublicTrack } from "../api/types";
import HotelTime from "../components/HotelTime";
import { RefundSteps } from "../components/Tracker";

/** The traveller's read-only view behind a shared link. No sign-in, no amounts, no case details. */
export default function PublicTrackPage() {
  const { token = "" } = useParams();
  const [data, setData] = useState<PublicTrack | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch(`/api/public/track/${encodeURIComponent(token)}`)
      .then(async (r) => {
        const body = await r.json().catch(() => null);
        if (!r.ok) throw new Error(body?.detail ?? "This link is invalid or has expired.");
        setData(body as PublicTrack);
      })
      .catch((e: Error) => setError(e.message));
  }, [token]);

  return (
    <div className="public-track">
      <div className="card">
        <div className="muted small">Booking status{data?.shared_by ? ` · shared by ${data.shared_by}` : ""}</div>
        {error && <p className="form-error">{error}</p>}
        {!data && !error && <p className="muted">Loading…</p>}
        {data && (
          <>
            <h1>{data.hotel_name}</h1>
            <p>
              {data.city} · check-in <HotelTime ts={data.check_in} tz={data.hotel_tz} compact /> · booking{" "}
              <span className="mono">{data.tboh}</span>
            </p>
            <p>
              <strong>{data.status_label}</strong>
            </p>
            {data.refund && <RefundSteps r={data.refund} />}
            <p className="muted small">
              This page updates as the booking system reports changes. For anything else, contact your travel agency.
            </p>
          </>
        )}
      </div>
    </div>
  );
}
