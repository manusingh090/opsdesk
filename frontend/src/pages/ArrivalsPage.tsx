import { useState } from "react";
import { Link } from "react-router-dom";
import { api, useApi } from "../api/client";
import { useLiveReload } from "../app/live";
import { StatTile } from "../components/charts";
import HotelTime from "../components/HotelTime";
import { TierBadge } from "../components/Tier";
import { ErrorBox, Loading, ago, duration, useNow } from "../components/ui";

interface Rec {
  id: number;
  status: "requested" | "confirmed" | "problem" | "no_answer";
  recipient: string;
  requested_at: string;
  requested_by: string;
  answered_at: string | null;
  confirmation_number: string | null;
  note: string | null;
}

interface Arrival {
  tboh: string;
  agency: string | null;
  agency_tier: string | null;
  hotel_name: string;
  city: string;
  supplier_name: string;
  check_in: string;
  hotel_tz: string;
  status: string;
  risk: number;
  level: "high" | "medium" | "low";
  reasons: string[];
  case_id: number | null;
  reconfirmation: Rec | null;
}

interface Radar {
  hours: number;
  auto: boolean;
  kpis: { arrivals: number; high: number; medium: number; asked: number; reconfirmed: number; problems: number };
  arrivals: Arrival[];
}

const REC_LABEL: Record<Rec["status"], string> = {
  requested: "Asked, waiting",
  confirmed: "Reconfirmed",
  problem: "Problem reported",
  no_answer: "No answer",
};

export default function ArrivalsPage() {
  const [hours, setHours] = useState(24);
  const data = useApi<Radar>(`/arrivals?hours=${hours}`, 30_000);
  useLiveReload(data.reload, (ev) => ev.type === "ticket");
  const now = useNow(30_000);
  const [links, setLinks] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const ask = async (tboh: string) => {
    setBusy(tboh);
    setError(null);
    try {
      const r = await api<{ path: string }>(`/arrivals/${tboh}/reconfirm`, { method: "POST" });
      const url = `${window.location.origin}${r.path}`;
      setLinks((l) => ({ ...l, [tboh]: url }));
      await navigator.clipboard?.writeText(url).catch(() => undefined);
      data.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };
  const askAll = async () => {
    setBusy("all");
    try {
      const r = await api<{ asked: number }>("/arrivals/reconfirm-high", { method: "POST" });
      setMsg(`Asked ${r.asked} hotel(s) to reconfirm.`);
      data.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const d = data.data;
  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Arrival radar</h1>
          <p className="muted">
            Every guest arriving soon, ranked by what could go wrong at the desk. Hotels reconfirm by a no-login link; a problem,
            or silence 4 hours before check-in, opens a case.
            {d && (d.auto ? " Automatic reconfirmation is on for high-risk arrivals." : " Automatic reconfirmation is paused.")}
          </p>
        </div>
        <div className="row flush">
          <select value={hours} onChange={(e) => setHours(Number(e.target.value))} className="narrow-select">
            {[12, 24, 48].map((h) => (
              <option key={h} value={h}>
                Next {h} hours
              </option>
            ))}
          </select>
          <button className="btn btn-primary" disabled={busy === "all" || !d?.kpis.high} onClick={askAll}>
            Reconfirm all high-risk
          </button>
        </div>
      </header>
      {error && <ErrorBox message={error} />}
      {msg && <div className="state">{msg}</div>}
      {data.loading && !d && <Loading />}
      {data.error && <ErrorBox message={data.error} onRetry={data.reload} />}
      {d && (
        <>
          <div className="kpis">
            <StatTile label={`Arrivals, next ${d.hours}h`} value={String(d.kpis.arrivals)} note={`${d.kpis.high} high risk, ${d.kpis.medium} medium`} />
            <StatTile label="Hotels asked" value={String(d.kpis.asked)} note="waiting for their answer" />
            <StatTile label="Reconfirmed" value={String(d.kpis.reconfirmed)} note="with the hotel's confirmation number" />
            <StatTile label="Problems" value={String(d.kpis.problems)} note="reported, or no answer 4h before check-in" />
          </div>
          <div className="card table-card">
            <table className="queue radar">
              <thead>
                <tr>
                  <th>Risk</th>
                  <th>Arrival</th>
                  <th>Booking</th>
                  <th>Why</th>
                  <th>Hotel reconfirmation</th>
                </tr>
              </thead>
              <tbody>
                {d.arrivals.map((a) => (
                  <tr key={a.tboh} className={`radar-${a.level}`}>
                    <td>
                      <span className={`risk risk-${a.level}`}>{a.level}</span>
                      <div className="muted small">{a.risk} pts</div>
                    </td>
                    <td className="small">
                      in {duration((Date.parse(a.check_in) - now) / 1000)}
                      <div className="muted">
                        <HotelTime ts={a.check_in} tz={a.hotel_tz} compact />
                      </div>
                    </td>
                    <td>
                      <strong>{a.hotel_name}</strong>, {a.city}
                      <div className="muted small">
                        <span className="mono">{a.tboh}</span> · {a.agency} <TierBadge tier={a.agency_tier} quiet /> · {a.supplier_name}
                        {a.case_id && (
                          <>
                            {" · "}
                            <Link to={`/tickets/${a.case_id}`}>case #{a.case_id}</Link>
                          </>
                        )}
                      </div>
                    </td>
                    <td className="small">
                      {a.reasons.length ? (
                        <div className="lang-chips">
                          {a.reasons.slice(0, 3).map((r) => (
                            <span key={r} className={`chip ${a.reconfirmation?.status === "confirmed" ? "chip-ok" : "chip-flag"}`}>
                              {r}
                            </span>
                          ))}
                          {a.reasons.length > 3 && (
                            <span className="chip" title={a.reasons.slice(3).join("\n")}>
                              +{a.reasons.length - 3} more
                            </span>
                          )}
                        </div>
                      ) : (
                        <span className="muted">Nothing unusual</span>
                      )}
                    </td>
                    <td className="small">
                      {a.reconfirmation ? (
                        <>
                          <span className={`rec rec-${a.reconfirmation.status}`}>{REC_LABEL[a.reconfirmation.status]}</span>
                          {a.reconfirmation.confirmation_number && <span className="mono"> {a.reconfirmation.confirmation_number}</span>}
                          <div className="muted">
                            {a.reconfirmation.recipient} · {a.reconfirmation.requested_by}, {ago(a.reconfirmation.requested_at, now)}
                          </div>
                          {a.reconfirmation.note && <div className="pre">“{a.reconfirmation.note}”</div>}
                          {a.reconfirmation.status === "requested" && (
                            <button className="btn btn-ghost btn-small" disabled={busy === a.tboh} onClick={() => ask(a.tboh)}>
                              {links[a.tboh] ? "Link copied" : "Copy hotel link"}
                            </button>
                          )}
                        </>
                      ) : (
                        <button className="btn btn-small" disabled={busy === a.tboh} onClick={() => ask(a.tboh)}>
                          Ask hotel to reconfirm
                        </button>
                      )}
                      {links[a.tboh] && (
                        <div>
                          <a href={links[a.tboh]} target="_blank" rel="noreferrer" className="mono">
                            {links[a.tboh].replace(/^https?:\/\//, "").slice(0, 34)}…
                          </a>
                        </div>
                      )}
                    </td>
                  </tr>
                ))}
                {d.arrivals.length === 0 && (
                  <tr>
                    <td colSpan={5} className="muted">
                      No arrivals in this window.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
