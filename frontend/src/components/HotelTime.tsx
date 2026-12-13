import { fmt } from "./ui";

const BASE: Intl.DateTimeFormatOptions = { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" };

/** True when the browser knows this IANA zone (e.g. "Asia/Dubai"). */
export function validZone(tz: string | null | undefined): tz is string {
  if (!tz) return false;
  try {
    new Intl.DateTimeFormat(undefined, { timeZone: tz });
    return true;
  } catch {
    return false;
  }
}

/** "Asia/Ho_Chi_Minh" as "Ho Chi Minh". */
export function zoneCity(tz: string): string {
  return (tz.split("/").pop() ?? tz).replace(/_/g, " ");
}

export interface TravelTimeParts {
  hotel: string; // in the hotel's zone, with the date
  local: string; // in the viewer's zone; the date only when it differs from the hotel's
  city: string;
  same: boolean; // the viewer is on the hotel's clock
}

/** Split a timestamp into hotel time and the viewer's time. Null when there is no usable zone. */
export function travelTime(ts: string | null | undefined, tz: string | null | undefined): TravelTimeParts | null {
  if (!ts || !validZone(tz)) return null;
  const d = new Date(ts);
  if (Number.isNaN(d.getTime())) return null;
  const hotel = d.toLocaleString(undefined, { ...BASE, timeZone: tz });
  const localFull = d.toLocaleString(undefined, BASE);
  const sameDay =
    d.toLocaleDateString(undefined, { timeZone: tz }) === d.toLocaleDateString(undefined);
  const local = sameDay ? d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }) : localFull;
  return { hotel, local, city: zoneCity(tz), same: hotel === localFull };
}

/**
 * A travel date in the hotel's own time, with yours beside it: "14 Dec, 14:30 Dubai · 13:30 yours".
 * Falls back to your local time alone when the hotel zone is missing or unknown.
 */
export default function HotelTime({ ts, tz, compact = false }: { ts: string | null | undefined; tz: string | null | undefined; compact?: boolean }) {
  const parts = travelTime(ts, tz);
  if (!parts) return <>{fmt(ts)}</>;
  const yours = parts.same ? "same as yours" : `${parts.local} yours`;
  if (compact) {
    return (
      <span title={parts.same ? `Hotel time (${parts.city}), same as yours` : `Hotel time (${parts.city}). Yours: ${parts.local}`}>
        {parts.hotel} {parts.city} time
      </span>
    );
  }
  return (
    <span className="hotel-time">
      <span>
        {parts.hotel} <span className="muted">{parts.city}</span>
      </span>
      <span className="muted small">{yours}</span>
    </span>
  );
}
