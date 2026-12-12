import { useApi } from "../../api/client";
import type { Meta, TicketDetail, Triage } from "../../api/types";
import FlowPath from "../../components/FlowPath";
import { Icon } from "../../components/icons";

/** Why the classifier read the complaint instead of the AI (backend llm Outcome status). */
const FALLBACK: Record<string, string> = {
  off: "AI not set up",
  switched_off: "AI switched off by a lead",
  timeout: "AI took too long",
  invalid: "AI answer was unusable",
  error: "AI call failed",
  budget: "AI over today's budget",
  limit: "AI over today's call limit",
};

/** "check_in" or "check-in date" as the AI wrote it, shown as "Check in" / "Check-in date". */
function dateTerm(what: string): string {
  const words = what.replace(/_/g, " ").trim();
  return words ? words[0].toUpperCase() + words.slice(1) : "Date";
}

/** Full ISO dates as "20 Dec 2026"; anything else (e.g. "next Friday") as written. */
function dateValue(date: string): string {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) return date;
  return new Date(`${date}T00:00:00Z`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
}

function readBy(r: Triage): { who: string; why: string | null } {
  if (r.source === "llm") return { who: "AI", why: null };
  return { who: "Classifier", why: r.fallback ? FALLBACK[r.fallback] ?? null : null };
}

/** How the complaint was read: the AI's summary, the issue and how sure it is, booking numbers, dates, urgency. Staff only. */
export default function ReadingCard({ t }: { t: TicketDetail }) {
  const meta = useApi<Meta>("/meta");
  const r = t.triage;
  if (!t.reading && !r) return null; // tickets from before reading was recorded

  const label = (key: string) => meta.data?.intents.find((i) => i.key === key)?.label ?? key;
  const by = r ? readBy(r) : null;
  return (
    <div className="card">
      <h3>
        <Icon name="zap" size={16} className="teal" /> What the agency needs
      </h3>

      {t.reading || !r ? (
        <FlowPath
          label="Reading the complaint"
          steps={[{ key: "read", state: "pending", label: "Read", value: "Reading the complaint", detail: "Usually a few seconds; this updates by itself" }]}
        />
      ) : (
        <>
          {r.summary && <p className="reading-quote">{r.summary}</p>}
          <dl className="reading-facts">
            <dt>Issue</dt>
            <dd>
              {label(r.intent)} <span className="note">{Math.round(r.confidence * 100)}% sure</span>
              {t.intent && t.intent !== r.intent && (
                <div className="note">
                  {t.intent_source === "agent" ? "Changed by an agent to " : "The agency chose "}
                  {t.intent_label}
                </div>
              )}
              {t.intent === r.intent && t.intent_source === "auto_low" && <div className="note warn-text">Not sure enough; please check</div>}
            </dd>
            <dt>Booking</dt>
            <dd>{r.booking_refs.length ? r.booking_refs.join(", ") : <span className="note">None in the text</span>}</dd>
            {r.dates.map((d) => (
              <Fact key={`${d.what}-${d.date}`} term={dateTerm(d.what)} value={dateValue(d.date)} />
            ))}
            {r.urgent && (
              <>
                <dt>Urgent</dt>
                <dd>
                  <span className="urgent-pill">{r.urgency_reason ?? "Yes"}</span>
                </dd>
              </>
            )}
            <dt>Read by</dt>
            <dd>
              {by?.who}
              {by?.why && <div className="note">{by.why}</div>}
            </dd>
          </dl>
        </>
      )}
    </div>
  );
}

/** One more term and value in the facts list. */
function Fact({ term, value }: { term: string; value: string }) {
  return (
    <>
      <dt>{term}</dt>
      <dd>{value}</dd>
    </>
  );
}
