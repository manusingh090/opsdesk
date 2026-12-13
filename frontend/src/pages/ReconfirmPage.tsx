import { useEffect, useState, type FormEvent } from "react";
import { useParams } from "react-router-dom";
import HotelTime from "../components/HotelTime";

interface View {
  recipient: string;
  status: string;
  confirmation_number: string | null;
  booking: { tboh: string; hotel_name: string | null; check_in: string | null; hotel_tz: string | null; supplier_name: string | null };
}

/** What a hotel sees behind a reconfirmation link. No sign-in. */
export default function ReconfirmPage() {
  const { token = "" } = useParams();
  const url = `/api/public/reconfirm/${encodeURIComponent(token)}`;
  const [data, setData] = useState<View | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [mode, setMode] = useState<"ok" | "problem">("ok");
  const [number, setNumber] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    fetch(url)
      .then(async (r) => {
        const body = await r.json().catch(() => null);
        if (!r.ok) throw new Error(body?.detail ?? "This link is invalid or has expired.");
        setData(body as View);
      })
      .catch((e: Error) => setError(e.message));
  }, [url]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const r = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ confirmed: mode === "ok", confirmation_number: number || null, note: note || null }),
    });
    const body = await r.json().catch(() => null);
    if (r.ok) setData(body as View);
    else setError(typeof body?.detail === "string" ? body.detail : "Something went wrong");
    setBusy(false);
  };

  const answered = data && data.status !== "requested" && data.status !== "no_answer";
  return (
    <div className="public-track">
      <div className="card">
        <div className="muted small">TBO Ops Desk · reconfirmation before arrival{data ? ` · for ${data.recipient}` : ""}</div>
        {!data && !error && <p className="muted">Loading…</p>}
        {!data && error && <p className="form-error">{error}</p>}
        {data && (
          <>
            <h1>Please reconfirm booking {data.booking.tboh}</h1>
            <p>
              <strong>{data.booking.hotel_name}</strong>
              {data.booking.check_in && data.booking.hotel_tz && (
                <>
                  {" "}· guest arrives <HotelTime ts={data.booking.check_in} tz={data.booking.hotel_tz} compact />
                </>
              )}
              {data.booking.supplier_name ? <span className="muted"> · via {data.booking.supplier_name}</span> : null}
            </p>
            {answered ? (
              <div className={`advice ${data.status === "confirmed" ? "advice-ok" : "advice-bad"}`}>
                {data.status === "confirmed"
                  ? `Thank you: reconfirmed (confirmation number ${data.confirmation_number}).`
                  : "Thank you. TBO has opened a case and will contact you shortly."}
              </div>
            ) : (
              <form className="form" onSubmit={submit}>
                <div className="toggle portal-actions" role="radiogroup" aria-label="Your answer">
                  <button type="button" className={mode === "ok" ? "on" : ""} onClick={() => setMode("ok")}>
                    The room is ready
                  </button>
                  <button type="button" className={mode === "problem" ? "on" : ""} onClick={() => setMode("problem")}>
                    There is a problem
                  </button>
                </div>
                {mode === "ok" ? (
                  <label>
                    Hotel confirmation number
                    <input value={number} onChange={(e) => setNumber(e.target.value)} maxLength={60} required />
                  </label>
                ) : (
                  <label>
                    What is the problem?
                    <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={3} maxLength={2000} required />
                  </label>
                )}
                {error && <div className="form-error">{error}</div>}
                <div>
                  <button className="btn btn-primary" disabled={busy}>
                    {busy ? "Sending…" : "Send to TBO"}
                  </button>
                </div>
              </form>
            )}
          </>
        )}
      </div>
    </div>
  );
}
