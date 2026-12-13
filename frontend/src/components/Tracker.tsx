import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { RefundView, TrackView } from "../api/types";
import HotelTime from "./HotelTime";
import { Icon } from "./icons";
import { formatMoney } from "./Money";
import { fmt } from "./ui";

const day = (ts: string) => fmt(ts, { weekday: "short", day: "numeric", month: "short", hour: undefined, minute: undefined });

/** The refund's four stages as a stepper, with the expected date and lateness. */
export function RefundSteps({ r }: { r: RefundView }) {
  return (
    <div className="refund">
      <ol className="steps">
        {r.steps.map((s) => (
          <li key={s.key} className={`${s.done ? "done" : ""} ${s.current ? "current" : ""} ${s.current && r.late ? "late" : ""}`}>
            <span className="dot">{s.done ? <Icon name="check" size={12} /> : null}</span>
            <span className="step-label">{s.label}</span>
            <span className="muted small">{s.at ? day(s.at) : " "}</span>
          </li>
        ))}
      </ol>
      <div className="small">
        {r.status === "credited" ? (
          <span className="good">Credited{r.amount != null && r.currency ? `: ${formatMoney(r.amount, r.currency)}` : ""}.</span>
        ) : r.eta ? (
          <>
            Expected by <strong>{day(r.eta)}</strong>
            {r.amount != null && r.currency ? ` · ${formatMoney(r.amount, r.currency)}` : ""}
            {r.late && <span className="pill pill-p1 late-pill">{r.late_by} late</span>}
          </>
        ) : null}
      </div>
    </div>
  );
}

function ShareLink({ tboh }: { tboh: string }) {
  const [url, setUrl] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const make = async () => {
    setError(null);
    try {
      const r = await api<{ path: string; expires_at: string }>(`/track/${tboh}/link`, { method: "POST" });
      const full = `${window.location.origin}${r.path}`;
      setUrl(full);
      await navigator.clipboard?.writeText(full).then(() => setCopied(true), () => setCopied(false));
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };
  return (
    <div className="share">
      {!url ? (
        <button className="btn btn-small" onClick={make} title="A read-only page for your traveller: no amount, supplier or case details. Expires in 14 days.">
          <Icon name="link" size={13} /> Share status with the traveller
        </button>
      ) : (
        <div className="small">
          {copied ? "Link copied. " : "Read-only link: "}
          <a href={url} target="_blank" rel="noreferrer" className="mono">
            {url.replace(/^https?:\/\//, "").slice(0, 48)}…
          </a>
          <span className="muted"> · expires in 14 days, shows no amounts</span>
        </div>
      )}
      {error && <div className="form-error">{error}</div>}
    </div>
  );
}

/** One booking's status, refund and advice. */
export function TrackerCard({ v, compact = false, share = true }: { v: TrackView; compact?: boolean; share?: boolean }) {
  return (
    <div className={`card tracker ${compact ? "compact" : ""}`}>
      <div className="tracker-head">
        <div>
          <span className="mono">TBOH {v.tboh}</span>
          {v.agency && <span className="muted small"> · {v.agency}</span>}
          <div>
            <strong>{v.hotel_name}</strong>, {v.city}
            <span className="muted small">
              {" "}
              · check-in <HotelTime ts={v.check_in} tz={v.hotel_tz} compact />
            </span>
          </div>
        </div>
        <span className={`pill ${v.status === "confirmed" ? "pill-status-resolved" : v.status.includes("cancel") ? "pill-status-pending" : "pill-p2"}`}>
          {v.status_label}
        </span>
      </div>
      {v.refund && <RefundSteps r={v.refund} />}
      <div className={`advice advice-${v.advice.tone}`}>
        <Icon name={v.advice.tone === "bad" ? "alert" : "check"} size={14} />
        <span>{v.advice.text}</span>
      </div>
      {v.open_cases.length > 0 && (
        <div className="small">
          {v.open_cases.map((c) => (
            <div key={c.id}>
              <Link to={`/tickets/${c.id}`}>#{c.id}</Link> {c.title} <span className="muted">({c.status})</span>
            </div>
          ))}
        </div>
      )}
      {share && <ShareLink tboh={v.tboh} />}
    </div>
  );
}
