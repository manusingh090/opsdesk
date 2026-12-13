import { useEffect, useState, type FormEvent } from "react";
import { useParams } from "react-router-dom";
import HotelTime from "../components/HotelTime";
import { fmt } from "../components/ui";

interface PortalView {
  you: { name: string; kind: string };
  subject: string;
  status: string;
  closed: boolean;
  booking: { tboh: string | null; hotel_name: string | null; check_in: string | null; hotel_tz: string | null };
  messages: { at: string; from: string; mine: boolean; body: string }[];
}

type Action = "confirmed" | "cannot_honour" | "more_time" | "reply";
const ACTIONS: { key: Action; label: string; hint: string }[] = [
  { key: "confirmed", label: "Confirm the booking", hint: "Give the hotel confirmation number." },
  { key: "cannot_honour", label: "Cannot honour it", hint: "Tell us why, and any alternative you can offer." },
  { key: "more_time", label: "Need more time", hint: "When will you have an answer?" },
  { key: "reply", label: "Just reply", hint: "Write your message." },
];

async function call(token: string, init?: RequestInit): Promise<PortalView> {
  const r = await fetch(`/api/public/supplier/${encodeURIComponent(token)}`, init);
  const body = await r.json().catch(() => null);
  if (!r.ok) {
    const detail = body?.detail;
    throw new Error(typeof detail === "string" ? detail : Array.isArray(detail) ? detail[0]?.msg ?? "Something went wrong" : "Something went wrong");
  }
  return body as PortalView;
}

/** What a supplier or hotel sees behind a reply link. No sign-in; this one conversation only. */
export default function SupplierPortalPage() {
  const { token = "" } = useParams();
  const [data, setData] = useState<PortalView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [action, setAction] = useState<Action>("confirmed");
  const [number, setNumber] = useState("");
  const [until, setUntil] = useState("");
  const [body, setBody] = useState("");
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);

  useEffect(() => {
    call(token).then(setData, (e: Error) => setError(e.message));
  }, [token]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      setData(
        await call(token, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ action, body, confirmation_number: number || null, until: until || null }),
        }),
      );
      setSent(true);
      setBody("");
      setNumber("");
      setUntil("");
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="public-track supplier-portal">
      <div className="card">
        <div className="muted small">TBO Ops Desk · supplier reply{data ? ` · for ${data.you.name}` : ""}</div>
        {!data && !error && <p className="muted">Loading…</p>}
        {!data && error && <p className="form-error">{error}</p>}
        {data && (
          <>
            <h1>{data.subject}</h1>
            {data.booking.tboh && (
              <p className="small">
                Booking <span className="mono">{data.booking.tboh}</span>
                {data.booking.hotel_name ? ` · ${data.booking.hotel_name}` : ""}
                {data.booking.check_in && data.booking.hotel_tz && (
                  <>
                    {" "}· check-in <HotelTime ts={data.booking.check_in} tz={data.booking.hotel_tz} compact />
                  </>
                )}
              </p>
            )}
            <ul className="portal-messages">
              {data.messages.map((m, i) => (
                <li key={i} className={m.mine ? "mine" : ""}>
                  <div className="small">
                    <strong>{m.mine ? "You" : m.from}</strong> <span className="muted">{fmt(m.at)}</span>
                  </div>
                  <p className="pre">{m.body}</p>
                </li>
              ))}
            </ul>
            {sent && <div className="advice advice-ok">Thank you. TBO has your answer; the agent handling this booking has been told.</div>}
            {data.closed ? (
              <p className="muted small">This request is closed. Nothing more is needed.</p>
            ) : (
              <form className="form" onSubmit={submit}>
                <div className="toggle portal-actions" role="radiogroup" aria-label="Your answer">
                  {ACTIONS.map((a) => (
                    <button type="button" key={a.key} className={action === a.key ? "on" : ""} onClick={() => setAction(a.key)}>
                      {a.label}
                    </button>
                  ))}
                </div>
                <p className="muted small">{ACTIONS.find((a) => a.key === action)?.hint}</p>
                {action === "confirmed" && (
                  <label>
                    Hotel confirmation number
                    <input value={number} onChange={(e) => setNumber(e.target.value)} maxLength={60} required />
                  </label>
                )}
                {action === "more_time" && (
                  <label>
                    Answer expected by
                    <input value={until} onChange={(e) => setUntil(e.target.value)} maxLength={60} placeholder="e.g. today 18:00 hotel time" required />
                  </label>
                )}
                <label>
                  {action === "confirmed" || action === "more_time" ? "Anything to add (optional)" : "Message"}
                  <textarea value={body} onChange={(e) => setBody(e.target.value)} rows={3} maxLength={5000} required={action === "cannot_honour" || action === "reply"} />
                </label>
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
