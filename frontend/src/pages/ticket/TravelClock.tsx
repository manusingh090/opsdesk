import type { TicketDetail } from "../../api/types";
import HotelTime from "../../components/HotelTime";
import { Icon } from "../../components/icons";
import { SlaBadge, liveSla } from "../../components/ui";

/** The deadline, how much of it is used, and the travel dates it comes from. */
export default function TravelClock({ t, now }: { t: TicketDetail; now: number }) {
  const live = liveSla(t.sla, t.created_at, t.status, now);
  const due = t.sla.due_at ? Date.parse(t.sla.due_at) : null;
  const created = Date.parse(t.created_at);
  const used = due && due > created ? Math.min(1, Math.max(0, (now - created) / (due - created))) : null;
  const running = live.state === "on_track" || live.state === "at_risk" || live.state === "breached";
  const hot = live.state === "at_risk" || live.state === "breached";
  return (
    <div className="card">
      <h3>
        <Icon name="timer" size={16} className="teal" /> Travel clock
      </h3>
      <div className="clock-row">
        <span className="small clock-due">
          <span className="muted">Due</span> <HotelTime ts={t.sla.due_at} tz={t.hotel_tz} />
        </span>
        <SlaBadge sla={t.sla} createdAt={t.created_at} status={t.status} now={now} />
      </div>
      {used !== null && running && (
        <div className="meter" role="meter" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(used * 100)} aria-label="Share of the travel clock used">
          <span className={hot ? "hot" : ""} style={{ width: `${Math.max(4, used * 100)}%` }} />
        </div>
      )}
      <dl className="facts">
        <dt>Check-in</dt>
        <dd>
          <HotelTime ts={t.check_in} tz={t.hotel_tz} />
        </dd>
        <dt>LCD</dt>
        <dd>
          <HotelTime ts={t.lcd} tz={t.hotel_tz} />
        </dd>
        {t.hotel_name && (
          <>
            <dt>Hotel</dt>
            <dd>{t.hotel_name}</dd>
          </>
        )}
      </dl>
      <details className="more">
        <summary className="muted small">More details</summary>
        <dl className="facts">
          <dt>Basis</dt>
          <dd>{t.sla.basis ?? "—"}</dd>
          {t.hotel_name && (
            <>
              <dt>Supplier</dt>
              <dd>{t.supplier_name}</dd>
              <dt>Hotel TZ</dt>
              <dd>{t.hotel_tz}</dd>
            </>
          )}
        </dl>
      </details>
    </div>
  );
}
