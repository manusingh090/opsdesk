import { Link } from "react-router-dom";
import { useApi } from "../../api/client";
import type { Scorecard, TicketDetail } from "../../api/types";
import { pct } from "../../components/charts";
import { ScoreMeter, WatchBadge } from "../../components/Scorecard";

/** Staff-only: the supplier's and hotel's 30-day record, next to the case they are part of. */
export default function SupplierCard({ t }: { t: TicketDetail }) {
  const data = useApi<Scorecard>(t.supplier_name || t.hotel_name ? "/suppliers?days=30" : null);
  const d = data.data;
  if (!d) return null;
  const rows = [
    t.supplier_name ? d.suppliers.find((r) => r.name === t.supplier_name) : undefined,
    t.hotel_name ? d.hotels.find((r) => r.name === t.hotel_name) : undefined,
  ].filter((r): r is NonNullable<typeof r> => !!r);
  if (rows.length === 0) return null;
  return (
    <div className="card">
      <h3>Supplier record · 30 days</h3>
      {rows.map((r) => (
        <div key={r.name} className="supplier-line">
          <div className="theme-name">
            {r.name} <WatchBadge row={r} />
          </div>
          <ScoreMeter score={r.score} />
          <div className="muted small">
            {pct(r.no_show_rate, 1)} hotel can't find · {pct(r.breach_rate, 1)} breached
            {r.median_reply_hours != null ? ` · replies in ${r.median_reply_hours < 1 ? `${Math.round(r.median_reply_hours * 60)} min` : `${r.median_reply_hours}h`}` : ""}
          </div>
        </div>
      ))}
      <Link to="/suppliers" className="small">
        All suppliers and hotels
      </Link>
    </div>
  );
}
