import { Fragment, useState } from "react";
import { useApi } from "../api/client";
import type { ScoreRow, Scorecard } from "../api/types";
import { pct } from "../components/charts";
import { formatMoney } from "../components/Money";
import { PointsLost, ScoreMeter, WatchBadge } from "../components/Scorecard";
import { Empty, ErrorBox, Loading } from "../components/ui";

function reply(row: ScoreRow): string {
  if (row.median_reply_hours == null) return "—";
  const h = row.median_reply_hours;
  return h < 1 ? `${Math.round(h * 60)} min` : `${h}h`;
}

function Table({ rows, kind, deskNoShow }: { rows: ScoreRow[]; kind: "supplier" | "hotel"; deskNoShow: number | null }) {
  const [open, setOpen] = useState<string | null>(null);
  if (rows.length === 0) return <Empty title={`No ${kind} data in this period`} />;
  return (
    <div className="card table-card">
      <table className="queue themes">
        <thead>
          <tr>
            <th>{kind === "supplier" ? "Supplier" : "Hotel"}</th>
            <th>Reliability</th>
            <th className="num">Tickets</th>
            <th className="num" title={`Desk-wide: ${pct(deskNoShow, 1)}`}>Hotel can't find</th>
            <th className="num">Not confirmed</th>
            <th className="num">SLA breached</th>
            <th className="num">Median reply</th>
            <th className="num">Waiting replies</th>
            {kind === "supplier" && <th className="num">Cancellations</th>}
            <th className="num">Open value</th>
            <th><span className="sr-only">Actions</span></th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <Fragment key={r.name}>
              <tr className={open === r.name ? "row-open" : ""}>
                <td>
                  <div className="theme-name">
                    {r.name} <WatchBadge row={r} />
                  </div>
                </td>
                <td>
                  <ScoreMeter score={r.score} />
                </td>
                <td className="num">{r.tickets.toLocaleString()}</td>
                <td className="num">
                  {pct(r.no_show_rate, 1)}
                  {r.no_show_vs_desk != null && r.no_show_vs_desk >= 1.25 && (
                    <div className="small delta-bad">{r.no_show_vs_desk}× the desk</div>
                  )}
                </td>
                <td className="num">{pct(r.unconfirmed_rate, 1)}</td>
                <td className="num">{pct(r.breach_rate, 1)}</td>
                <td className="num">
                  {reply(r)}
                  {r.replies_measured > 0 && <div className="muted small">{r.replies_measured} measured</div>}
                </td>
                <td className="num">{r.replies_waiting || "—"}</td>
                {kind === "supplier" && <td className="num">{r.cancellations || "—"}</td>}
                <td className="num">{r.open_value_inr ? formatMoney(r.open_value_inr, "INR") : "—"}</td>
                <td>
                  <button className="btn btn-small btn-ghost" aria-expanded={open === r.name} onClick={() => setOpen(open === r.name ? null : r.name)}>
                    {open === r.name ? "Hide" : "Why"}
                  </button>
                </td>
              </tr>
              {open === r.name && (
                <tr className="detail-row">
                  <td colSpan={kind === "supplier" ? 11 : 10}>
                    <h4>Where the points went</h4>
                    <PointsLost row={r} />
                  </td>
                </tr>
              )}
            </Fragment>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function SuppliersPage() {
  const [days, setDays] = useState(30);
  const [kind, setKind] = useState<"supplier" | "hotel">("supplier");
  const data = useApi<Scorecard>(`/suppliers?days=${days}`);
  const d = data.data;
  const watching = d ? [...d.suppliers, ...d.hotels].filter((r) => r.watch) : [];

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Suppliers and hotels</h1>
          <p className="muted">
            Reliability from the tickets themselves: how often the hotel can't find a booking, breaches, cancellations
            and how fast they answer side conversations. Internal to TBO.
          </p>
        </div>
        <div className="row flush">
          <div className="toggle" role="radiogroup" aria-label="Show">
            <button type="button" className={kind === "supplier" ? "on" : ""} onClick={() => setKind("supplier")}>
              Suppliers
            </button>
            <button type="button" className={kind === "hotel" ? "on" : ""} onClick={() => setKind("hotel")}>
              Hotels
            </button>
          </div>
          <div className="toggle" role="radiogroup" aria-label="Period">
            {[30, 90].map((n) => (
              <button key={n} type="button" className={days === n ? "on" : ""} onClick={() => setDays(n)}>
                {n} days
              </button>
            ))}
          </div>
        </div>
      </header>

      {data.loading && !d && <Loading label="Scoring suppliers…" />}
      {data.error && <ErrorBox message={data.error} onRetry={data.reload} />}
      {d && watching.length > 0 && (
        <div className="paused-banner">
          ▲ On watch: {watching.map((r) => r.name).join(", ")}. Worth raising in the next supplier review.
        </div>
      )}
      {d && <Table rows={kind === "supplier" ? d.suppliers : d.hotels} kind={kind} deskNoShow={d.desk.no_show_rate} />}
      {d && (
        <details className="card">
          <summary className="small">How the score works</summary>
          <ul className="small muted">
            {Object.values(d.formula).map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}
