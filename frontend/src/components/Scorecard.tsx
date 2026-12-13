import type { ScoreFactor, ScoreRow } from "../api/types";
import { pct } from "./charts";

/** 0-100 meter: accent fill on a lighter step of the same ramp; the number is always printed. */
export function ScoreMeter({ score }: { score: number }) {
  return (
    <span className="score-meter" aria-label={`Reliability ${score} out of 100`}>
      <span className="score-track">
        <span className="score-fill" style={{ width: `${score}%` }} />
      </span>
      <strong className="tabular">{score}</strong>
    </span>
  );
}

export function WatchBadge({ row }: { row: ScoreRow }) {
  if (row.watch)
    return (
      <span className="badge-rising" title="Score under 70 on at least 20 tickets">
        <span aria-hidden>▲</span> Watch
      </span>
    );
  if (row.low_volume) return <span className="muted small">low volume</span>;
  return null;
}

function factorValue(f: ScoreFactor): string {
  if (f.value == null) return "no replies recorded";
  if (f.key === "reply") return f.value < 1 ? `${Math.round(f.value * 60)} min` : `${f.value}h`;
  return pct(f.value, f.value < 0.1 ? 1 : 0);
}

/** Where the points went: one line per factor, so the score explains itself. */
export function PointsLost({ row }: { row: ScoreRow }) {
  return (
    <ul className="points-lost">
      {row.factors.map((f) => (
        <li key={f.key}>
          <span>{f.label}</span>
          <span className="muted">{factorValue(f)}</span>
          <span className={f.points_lost > 0 ? "lost" : "muted"}>
            {f.points_lost > 0 ? `−${f.points_lost}` : "0"} / {f.max_points}
          </span>
        </li>
      ))}
    </ul>
  );
}
