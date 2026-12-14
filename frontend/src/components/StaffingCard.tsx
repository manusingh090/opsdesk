import { useApi } from "../api/client";
import { ErrorBox, Loading } from "./ui";

interface Slot {
  at: string;
  local_hour: number;
  expected: number;
  needed: number;
  on_shift: number;
  names: string[];
  short: number;
}

interface Region {
  region: string;
  label: string;
  tz_label: string;
  daily: number;
  expected_24h: number;
  slots: Slot[];
  shortfalls: { text: string; short: number }[];
}

interface Staffing {
  from: string;
  regions: Region[];
  shortfalls: { text: string; short: number }[];
  assumptions: string[];
}

/** Team page (lead, EM): tickets expected per region per hour for the next 24 hours, against who is on shift. */
export default function StaffingCard() {
  const data = useApi<Staffing>("/agents/staffing", 300_000);
  if (data.loading && !data.data) return <Loading label="Forecasting the next 24 hours…" />;
  if (data.error) return <ErrorBox message={data.error} onRetry={data.reload} />;
  const d = data.data;
  if (!d) return null;
  return (
    <div className="card staffing">
      <div className="card-head">
        <h3>Staffing forecast · next 24 hours</h3>
        <span className="muted small">expected tickets per hour against agents on shift</span>
      </div>
      {d.shortfalls.length ? (
        <ul className="staffing-short">
          {d.shortfalls.map((w) => (
            <li key={w.text}>{w.text}</li>
          ))}
        </ul>
      ) : (
        <div className="state">Every region is covered for the next 24 hours.</div>
      )}
      <div className="staffing-grid">
        {d.regions.map((r) => (
          <div key={r.region} className="staffing-row">
            <div className="staffing-label">
              <strong>{r.label}</strong>
              <div className="muted small">
                ~{Math.round(r.expected_24h)} tickets · {r.tz_label} time
              </div>
            </div>
            <div className="staffing-strip" role="img" aria-label={`${r.label}: ${r.shortfalls.length ? r.shortfalls.map((w) => w.text).join("; ") : "covered all day"}`}>
              {r.slots.map((s) => (
                <span
                  key={s.at}
                  className={`staffing-cell${s.short ? " short" : s.on_shift === 0 ? " empty" : ""}`}
                  style={{ opacity: s.short ? 1 : 0.35 + Math.min(s.expected / 6, 1) * 0.65 }}
                  title={`${String(s.local_hour).padStart(2, "0")}:00 ${r.tz_label}: ~${s.expected} tickets, needs ${s.needed} agent(s), ${s.on_shift} on shift${s.names.length ? ` (${s.names.join(", ")})` : ""}${s.short ? ` · short ${s.short}` : ""}`}
                >
                  {s.local_hour % 6 === 0 ? <i>{String(s.local_hour).padStart(2, "0")}</i> : null}
                </span>
              ))}
            </div>
          </div>
        ))}
      </div>
      <details>
        <summary className="small">What this forecast assumes</summary>
        <ul className="small muted">
          {d.assumptions.map((a) => (
            <li key={a}>{a}.</li>
          ))}
        </ul>
      </details>
    </div>
  );
}
