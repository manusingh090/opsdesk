import type { FlowStep } from "../api/types";

const MARK: Record<FlowStep["state"], { glyph: string; said: string }> = {
  ok: { glyph: "✓", said: "done" },
  warn: { glyph: "!", said: "needs a look" },
  stop: { glyph: "×", said: "stopped here" },
  skip: { glyph: "–", said: "skipped" },
  pending: { glyph: "", said: "in progress" },
};

/** Steps top to bottom on a line: a mark for each step's state, its name, the outcome in bold and why. */
export default function FlowPath({ steps, label }: { steps: FlowStep[]; label: string }) {
  return (
    <ol className="flow" aria-label={label}>
      {steps.map((s, i) => (
        <li key={`${s.key}-${i}`} className={`flow-step flow-${s.state}${i === steps.length - 1 ? " flow-last" : ""}`}>
          <span className="flow-dot" aria-hidden="true">
            {MARK[s.state].glyph}
          </span>
          <span className="flow-label">
            {s.label}
            <span className="sr-only">, {MARK[s.state].said}</span>
          </span>
          <div>
            <div className="flow-value">{s.value}</div>
            {s.detail && <div className="flow-detail">{s.detail}</div>}
          </div>
        </li>
      ))}
    </ol>
  );
}
