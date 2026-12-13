import { useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { SurveyForm, SurveyResult, type SurveyAnswer, type SurveyState } from "../components/Survey";

interface View {
  ticket_id: number;
  title: string;
  tboh: string | null;
  status: string;
  survey: SurveyState | null;
}

/** The survey link sent to agencies that wrote in by email. No sign-in. */
export default function PublicSurveyPage() {
  const { token = "" } = useParams();
  const [data, setData] = useState<View | null>(null);
  const [error, setError] = useState<string | null>(null);
  const url = `/api/public/survey/${encodeURIComponent(token)}`;

  useEffect(() => {
    fetch(url)
      .then(async (r) => {
        const body = await r.json().catch(() => null);
        if (!r.ok) throw new Error(body?.detail ?? "This link is invalid or has expired.");
        setData(body as View);
      })
      .catch((e: Error) => setError(e.message));
  }, [url]);

  const submit = async (a: SurveyAnswer): Promise<string | null> => {
    const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(a) });
    const body = await r.json().catch(() => null);
    if (!r.ok) return typeof body?.detail === "string" ? body.detail : "Something went wrong";
    setData(body as View);
    return null;
  };

  return (
    <div className="public-track">
      <div className="card">
        <div className="muted small">TBO Ops Desk · how did we do?</div>
        {error && <p className="form-error">{error}</p>}
        {!data && !error && <p className="muted">Loading…</p>}
        {data && (
          <>
            <h1>{data.title}</h1>
            <p className="small muted">
              Ticket #{data.ticket_id}
              {data.tboh ? ` · booking ${data.tboh}` : ""}
            </p>
            {data.survey?.state === "answered" ? (
              <>
                <div className="advice advice-ok">
                  Thank you.{data.survey.solved === false ? " We have reopened the ticket and will come back to you." : ""}
                </div>
                <SurveyResult s={data.survey} who="Your answer:" />
              </>
            ) : data.survey?.state === "due" ? (
              <SurveyForm onSubmit={submit} />
            ) : (
              <p className="muted">This ticket is open again; we will ask once it is resolved.</p>
            )}
          </>
        )}
      </div>
    </div>
  );
}
