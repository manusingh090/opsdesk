import { useState, type ReactNode } from "react";

/* Chart roles (light surface #ffffff). Validated with the dataviz palette validator:
   accent #257de0 and de-emphasis #858585 both clear 3:1 and are distinct (normal ΔE 17.3). */
const ACCENT = "#257de0";
const DEEMPH = "#858585";
const SURFACE = "#ffffff";

export function compact(n: number): string {
  if (Math.abs(n) >= 1_000_000) return `${(n / 1_000_000).toFixed(1).replace(/\.0$/, "")}M`;
  if (Math.abs(n) >= 10_000) return `${(n / 1000).toFixed(1).replace(/\.0$/, "")}K`;
  return n.toLocaleString();
}

export function pct(v: number | null | undefined, digits = 0): string {
  return v == null ? "—" : `${(v * 100).toFixed(digits)}%`;
}

/** Signed change. For issue volume, up is worse: red ▲, green ▼. Icon + sign, never color alone. */
export function Delta({ change, upIsGood = false, suffix }: { change: number | null; upIsGood?: boolean; suffix?: string }) {
  if (change == null) return <span className="delta delta-flat">new</span>;
  const pctText = `${change > 0 ? "+" : ""}${Math.round(change * 100)}%`;
  if (Math.abs(change) < 0.005) return <span className="delta delta-flat">± 0%</span>;
  const up = change > 0;
  const good = up === upIsGood;
  return (
    <span className={`delta ${good ? "delta-good" : "delta-bad"}`}>
      <span aria-hidden>{up ? "▲" : "▼"}</span> {pctText}
      {suffix && <span className="delta-suffix"> {suffix}</span>}
    </span>
  );
}

/**
 * Single-series sparkline: 2px de-emphasis line, current period as an 8px accent dot
 * with a 2px surface ring. Each period has a full-height hit column (>= 24px wide in
 * effect) with a tooltip on hover and keyboard focus. Values also appear in the table.
 */
export function Sparkline({
  values,
  labels,
  width = 132,
  height = 32,
  unit = "tickets",
  format = (v: number) => v.toLocaleString(),
}: {
  values: number[];
  labels: string[];
  width?: number;
  height?: number;
  unit?: string;
  format?: (v: number) => string;
}) {
  const [active, setActive] = useState<number | null>(null);
  if (values.length === 0) return null;
  const pad = 5;
  const max = Math.max(...values, 1);
  const step = values.length > 1 ? (width - pad * 2) / (values.length - 1) : 0;
  const x = (i: number) => pad + i * step;
  const y = (v: number) => height - pad - (v / max) * (height - pad * 2);
  const d = values.map((v, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(v).toFixed(1)}`).join(" ");
  const last = values.length - 1;
  const shown = active ?? null;

  return (
    <span className="spark" style={{ width, height }}>
      <svg width={width} height={height} role="img" aria-label={`Trend: ${values.map((v, i) => `${labels[i]} ${v}`).join(", ")}`}>
        <path d={d} fill="none" stroke={DEEMPH} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
        {shown !== null && <line x1={x(shown)} x2={x(shown)} y1={0} y2={height} stroke="#e2e8f0" strokeWidth={1} />}
        <circle cx={x(last)} cy={y(values[last])} r={4} fill={ACCENT} stroke={SURFACE} strokeWidth={2} />
        {shown !== null && shown !== last && (
          <circle cx={x(shown)} cy={y(values[shown])} r={4} fill={DEEMPH} stroke={SURFACE} strokeWidth={2} />
        )}
        {values.map((_, i) => (
          <rect
            key={i}
            x={i === 0 ? 0 : x(i) - step / 2}
            y={0}
            width={i === 0 || i === last ? step / 2 + pad : step}
            height={height}
            fill="transparent"
            tabIndex={0}
            onPointerEnter={() => setActive(i)}
            onPointerLeave={() => setActive(null)}
            onFocus={() => setActive(i)}
            onBlur={() => setActive(null)}
          />
        ))}
      </svg>
      {shown !== null && (
        <span className="spark-tip" style={{ left: Math.min(Math.max(x(shown), 40), width - 40) }}>
          <strong>{format(values[shown])}</strong> {unit}
          <span className="muted">{labels[shown]}</span>
        </span>
      )}
    </span>
  );
}

/** Thin meter: share of the whole, accent fill on a lighter step of the same ramp. */
export function ShareBar({ value }: { value: number | null }) {
  const w = Math.max(0, Math.min(1, value ?? 0)) * 100;
  return (
    <span className="sharebar" aria-hidden>
      <span style={{ width: `${w}%` }} />
    </span>
  );
}

export function StatTile({
  label,
  value,
  delta,
  note,
  trend,
}: {
  label: string;
  value: string;
  delta?: ReactNode;
  note?: string;
  trend?: ReactNode;
}) {
  return (
    <div className="stat">
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      <div className="stat-foot">
        {delta}
        {note && <span className="muted small">{note}</span>}
      </div>
      {trend && <div className="stat-trend">{trend}</div>}
    </div>
  );
}
