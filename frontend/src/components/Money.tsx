import type { MoneyAtStake } from "../api/types";
import { duration } from "./ui";

/** The desk works in Indian rupees; other currencies appear only where a booking or hotel is priced in one. */
export const BASE_CURRENCY = "INR";

/** ₹1,16,400 for rupees (Indian grouping), "AED 4,850" style for anything else. */
export function formatMoney(amount: number, currency: string = BASE_CURRENCY, digits = 0): string {
  const locale = currency === "INR" ? "en-IN" : undefined;
  try {
    return amount.toLocaleString(locale, {
      style: "currency",
      currency,
      maximumFractionDigits: digits,
      minimumFractionDigits: digits,
    });
  } catch {
    return `${currency} ${Math.round(amount).toLocaleString(locale)}`;
  }
}

/** Queue-row badge: the value, flagged when this problem puts it at risk. Text, never colour alone. */
export function MoneyBadge({ m }: { m: MoneyAtStake | null | undefined }) {
  if (!m) return null;
  const foreign = m.currency !== BASE_CURRENCY;
  return (
    <span
      className={`money-badge ${m.at_risk ? "money-risk" : ""}`}
      title={foreign ? `${m.label} (${formatMoney(m.amount, m.currency)})` : m.label}
    >
      {formatMoney(foreign ? m.amount_inr : m.amount)}
      {m.at_risk ? " at stake" : ""}
    </span>
  );
}

/** Ticket sidebar card: what the booking is worth and what this problem risks, with its deadline. */
export function MoneyCard({ m, now }: { m: MoneyAtStake | null | undefined; now: number }) {
  if (!m) return null;
  const left = m.deadline ? (Date.parse(m.deadline) - now) / 1000 : null;
  const foreign = m.currency !== BASE_CURRENCY;
  return (
    <div className={`card money-card ${m.at_risk ? "money-card-risk" : ""}`}>
      <h3>{m.at_risk ? "Money at stake" : "Booking value"}</h3>
      <div className="money-amount">{formatMoney(foreign ? m.amount_inr : m.amount)}</div>
      <div className="small">{m.label}</div>
      {left != null && (
        <div className="small muted">{left > 0 ? `Deadline in ${duration(left)}` : `Deadline passed ${duration(left)} ago`}</div>
      )}
      {foreign && <div className="small muted">Booked in {formatMoney(m.amount, m.currency)}</div>}
    </div>
  );
}
