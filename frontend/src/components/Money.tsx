import type { MoneyAtStake } from "../api/types";
import { duration } from "./ui";

export function formatMoney(amount: number, currency: string): string {
  try {
    return amount.toLocaleString(undefined, { style: "currency", currency, maximumFractionDigits: 0 });
  } catch {
    return `${currency} ${Math.round(amount).toLocaleString()}`;
  }
}

/** Queue-row badge: the value, flagged when this problem puts it at risk. Text, never colour alone. */
export function MoneyBadge({ m }: { m: MoneyAtStake | null | undefined }) {
  if (!m) return null;
  return (
    <span className={`money-badge ${m.at_risk ? "money-risk" : ""}`} title={`${m.label} (≈ ${formatMoney(m.amount_usd, "USD")})`}>
      {formatMoney(m.amount, m.currency)}
      {m.at_risk ? " at stake" : ""}
    </span>
  );
}

/** Ticket sidebar card: what the booking is worth and what this problem risks, with its deadline. */
export function MoneyCard({ m, now }: { m: MoneyAtStake | null | undefined; now: number }) {
  if (!m) return null;
  const left = m.deadline ? (Date.parse(m.deadline) - now) / 1000 : null;
  return (
    <div className={`card money-card ${m.at_risk ? "money-card-risk" : ""}`}>
      <h3>{m.at_risk ? "Money at stake" : "Booking value"}</h3>
      <div className="money-amount">{formatMoney(m.amount, m.currency)}</div>
      <div className="small">{m.label}</div>
      {left != null && (
        <div className="small muted">{left > 0 ? `Deadline in ${duration(left)}` : `Deadline passed ${duration(left)} ago`}</div>
      )}
      {m.currency !== "USD" && <div className="small muted">≈ {formatMoney(m.amount_usd, "USD")}</div>}
    </div>
  );
}
