import { useState, type FormEvent } from "react";

export interface SurveyState {
  state: "due" | "answered";
  csat?: number;
  effort?: number;
  solved?: boolean;
  comment?: string | null;
  answered_at?: string;
}

export interface SurveyAnswer {
  csat: number;
  effort: number;
  solved: boolean;
  comment: string | null;
}

const CSAT = ["Very poor", "Poor", "OK", "Good", "Excellent"];
const EFFORT = ["Very hard", "Hard", "Neither", "Easy", "Very easy"];

function Scale({ value, onChange, labels, labelledBy }: { value: number; onChange: (n: number) => void; labels: string[]; labelledBy: string }) {
  return (
    <div className="scale" role="radiogroup" aria-labelledby={labelledBy}>
      {labels.map((l, i) => (
        <button key={l} type="button" role="radio" aria-checked={value === i + 1} className={value === i + 1 ? "on" : ""} onClick={() => onChange(i + 1)}>
          <strong>{i + 1}</strong>
          <span>{l}</span>
        </button>
      ))}
    </div>
  );
}

/** Three questions, one click each. "Not solved" reopens the ticket. */
export function SurveyForm({ onSubmit }: { onSubmit: (a: SurveyAnswer) => Promise<string | null> }) {
  const [csat, setCsat] = useState(0);
  const [effort, setEffort] = useState(0);
  const [solved, setSolved] = useState<boolean | null>(null);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(await onSubmit({ csat, effort, solved: solved !== false, comment: comment.trim() || null }));
    setBusy(false);
  };
  return (
    <form className="form survey" onSubmit={submit}>
      <p className="survey-q" id="survey-csat">How did we do?</p>
      <Scale value={csat} onChange={setCsat} labels={CSAT} labelledBy="survey-csat" />
      <p className="survey-q" id="survey-effort">How easy was it to get this sorted?</p>
      <Scale value={effort} onChange={setEffort} labels={EFFORT} labelledBy="survey-effort" />
      <p className="survey-q" id="survey-solved">Is it actually solved?</p>
      <div className="toggle" role="radiogroup" aria-labelledby="survey-solved">
        <button type="button" role="radio" aria-checked={solved === true} className={solved === true ? "on" : ""} onClick={() => setSolved(true)}>
          Yes
        </button>
        <button type="button" role="radio" aria-checked={solved === false} className={solved === false ? "on" : ""} onClick={() => setSolved(false)}>
          No, reopen it
        </button>
      </div>
      <label>
        Anything to add? (optional)
        <textarea value={comment} onChange={(e) => setComment(e.target.value)} rows={2} maxLength={2000} />
      </label>
      {error && <div className="form-error">{error}</div>}
      <div>
        <button className="btn btn-primary" disabled={busy || !csat || !effort || solved === null}>
          {busy ? "Sending…" : solved === false ? "Send and reopen" : "Send"}
        </button>
      </div>
    </form>
  );
}

export function SurveyResult({ s, who }: { s: SurveyState; who: string }) {
  return (
    <div className={`survey-result ${s.csat && s.csat <= 2 ? "low" : ""}`}>
      <div className="small">
        <strong>{who}</strong> {CSAT[(s.csat ?? 1) - 1]} ({s.csat}/5) · effort {EFFORT[(s.effort ?? 1) - 1].toLowerCase()} ({s.effort}/5)
        {s.solved === false && <span className="pill pill-p1 late-pill">not solved</span>}
      </div>
      {s.comment && <p className="pre small">“{s.comment}”</p>}
    </div>
  );
}
