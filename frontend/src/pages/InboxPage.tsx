import { Fragment, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api, useApi } from "../api/client";
import FlowPath from "../components/FlowPath";
import { Empty, ErrorBox, Loading, ago, useNow } from "../components/ui";
import { useLiveReload } from "../app/live";
import type { FlowStep, InboxEmail, InboxResult, Meta } from "../api/types";

const STATUS: Record<InboxEmail["status"], { label: string; kind: string }> = {
  ticket_created: { label: "New ticket", kind: "status-new" },
  appended: { label: "Added to ticket", kind: "status-open" },
  duplicate: { label: "Duplicate", kind: "status-pending" },
  unmatched: { label: "Unknown sender", kind: "p2" },
  held: { label: "Held (intake paused)", kind: "status-pending" },
  reading: { label: "Reading", kind: "status-pending" },
  converted: { label: "Placed by agent", kind: "status-resolved" },
};

const READING: FlowStep[] = [{ key: "read", state: "pending", label: "Read", value: "Reading the email", detail: "Usually a few seconds" }];

/** The steps to draw for an email: its saved trace, or a moving step while it is still being read. */
function stepsFor(e: InboxEmail): FlowStep[] {
  if (e.status === "reading") return READING;
  return e.trace;
}

/** The opened email: how it was handled on the left; what the agency needs and the email itself on the right. */
function EmailDetail({ email, id }: { email: InboxEmail; id: string }) {
  return (
    <tr className="inbox-detail" id={id}>
      <td colSpan={5}>
        <div className="inbox-detail-grid">
          <section>
            <h4>How this email was handled</h4>
            <FlowPath steps={stepsFor(email)} label={`How email ${email.id} was handled`} />
          </section>
          <section>
            {email.summary && (
              <>
                <h4>What the agency needs</h4>
                <p className="reading-quote">{email.summary}</p>
              </>
            )}
            <h4>The email</h4>
            <p className="inbox-body">{email.body || "(empty email)"}</p>
          </section>
        </div>
      </td>
    </tr>
  );
}

interface Preset {
  label: string;
  email: { from_email: string; from_name: string; subject: string; body: string; in_reply_to?: string; message_id?: string };
}

function presets(lastFromSkyline: InboxEmail | undefined): Preset[] {
  const out: Preset[] = [
    {
      label: "New: Skyline refund",
      email: {
        from_email: "ops@skyline.demo",
        from_name: "Farah",
        subject: "Refund still pending for TBOH 4471950",
        body: "Hello team,\n\nThe price-difference refund for TBOH 4471950 has still not reached our wallet. Please check.\n\nThanks\n-- \nFarah\nSkyline Travels",
      },
    },
    {
      label: "Urgent: guest at reception",
      email: {
        from_email: "desk@globetrek.demo",
        from_name: "Arjun",
        subject: "URGENT guest at reception, booking not found",
        body: "Our guest is at the front desk of Marine Lights Hotel right now and they cannot find booking 5520999. Please help asap.",
      },
    },
    {
      label: "Unknown sender",
      email: {
        from_email: "bookings@brightway-travel.example",
        from_name: "Brightway Travel",
        subject: "Cancellation request",
        body: "Please cancel our booking for next week.",
      },
    },
  ];
  if (lastFromSkyline) {
    out.splice(1, 0, {
      label: "Reply to the last Skyline email",
      email: {
        from_email: "ops@skyline.demo",
        from_name: "Farah",
        subject: `Re: ${lastFromSkyline.subject}`,
        body: "Any update on this?\n\nOn Monday, OpsDesk wrote:\n> We are looking into it.",
        in_reply_to: lastFromSkyline.message_id,
      },
    });
    out.push({
      label: "Same email delivered twice",
      email: {
        from_email: lastFromSkyline.from_email,
        from_name: lastFromSkyline.from_name,
        subject: lastFromSkyline.subject,
        body: lastFromSkyline.body || "(same message)",
        message_id: lastFromSkyline.message_id,
      },
    });
  }
  return out;
}

function Simulator({ inbox, onDone }: { inbox: InboxEmail[]; onDone: (r: InboxResult) => void }) {
  const lastSky = inbox.find((e) => e.from_email === "ops@skyline.demo" && e.ticket_id && e.status !== "duplicate");
  const [form, setForm] = useState<Preset["email"]>(presets(undefined)[0].email);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const set = (k: keyof Preset["email"], v: string) => setForm({ ...form, [k]: v });

  const send = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onDone(await api<InboxResult>("/inbox/simulate", { method: "POST", body: form }));
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="card form" onSubmit={send}>
      <div className="card-head">
        <h3>Send a test email to the support mailbox</h3>
        <span className="muted small">What a mail provider would post to /api/inbound/email</span>
      </div>
      <div className="suggest">
        <span className="muted small">Try:</span>
        {presets(lastSky).map((p) => (
          <button key={p.label} type="button" className="suggest-btn" onClick={() => setForm(p.email)}>
            {p.label}
          </button>
        ))}
      </div>
      <div className="row wrap">
        <label className="grow">
          From
          <input value={form.from_email} onChange={(e) => set("from_email", e.target.value)} required />
        </label>
        <label className="grow">
          Name
          <input value={form.from_name} onChange={(e) => set("from_name", e.target.value)} />
        </label>
      </div>
      <label>
        Subject
        <input value={form.subject} onChange={(e) => set("subject", e.target.value)} />
      </label>
      <label>
        Body
        <textarea rows={4} value={form.body} onChange={(e) => set("body", e.target.value)} required />
      </label>
      {(form.in_reply_to || form.message_id) && (
        <p className="muted small mono">
          {form.in_reply_to && <>In-Reply-To: {form.in_reply_to} </>}
          {form.message_id && <>Message-ID: {form.message_id}</>}
        </p>
      )}
      {error && <div className="form-error">{error}</div>}
      <div>
        <button className="btn btn-primary" disabled={busy}>
          {busy ? "Delivering…" : "Deliver email"}
        </button>
      </div>
    </form>
  );
}

/** What OpsDesk read in the email, in one line: issue, how sure, booking numbers, urgency. */
function ReadLine({ r }: { r: NonNullable<InboxEmail["reading"]> }) {
  const sure = r.confidence !== null ? `${Math.round(r.confidence * 100)}% sure` : null;
  const by = r.source === "llm" ? "AI" : "keyword rules";
  return (
    <div className="muted small read-line">
      Read by {by}: {[r.intent_label ?? "issue unclear", sure, r.booking ? `booking ${r.booking}` : "no booking found", r.urgent ? "urgent" : null]
        .filter(Boolean)
        .join(" · ")}
    </div>
  );
}

/**
 * Corrections after intake has acted (it never waits for a person):
 * - an email merged into an open ticket as the same issue can be split off into its own ticket;
 * - an email that opened its own ticket can be joined to another ticket as one case.
 */
function Fix({ email, onDone }: { email: InboxEmail; onDone: () => void }) {
  const [target, setTarget] = useState("");
  const [joining, setJoining] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async (path: string, body?: unknown) => {
    setBusy(true);
    setError(null);
    try {
      await api(`/inbox/${email.id}/${path}`, { method: "POST", body });
      setJoining(false);
      onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="inbox-fix">
      {email.can_split && (
        <button
          type="button"
          className="btn btn-small"
          disabled={busy}
          onClick={() => {
            if (window.confirm(`Give this email its own ticket instead of #${email.ticket_id}? Its message stays on #${email.ticket_id}, with a note saying where it went.`)) run("split");
          }}
        >
          Wrong ticket? Make it separate
        </button>
      )}
      {email.can_join && !joining && (
        <button type="button" className="btn btn-small" disabled={busy} onClick={() => setJoining(true)}>
          Belongs with another ticket?
        </button>
      )}
      {joining && (
        <form
          className="row"
          onSubmit={(ev: FormEvent) => {
            ev.preventDefault();
            run("join", { ticket_id: Number(target.replace("#", "")) });
          }}
        >
          <label className="small" htmlFor={`join-${email.id}`}>
            Join #{email.ticket_id} to ticket
          </label>
          <input
            id={`join-${email.id}`}
            value={target}
            onChange={(ev) => setTarget(ev.target.value)}
            inputMode="numeric"
            pattern="#?[0-9]+"
            placeholder="#1002"
            required
            size={7}
          />
          <button className="btn btn-small btn-primary" disabled={busy || !target.trim()}>
            Join
          </button>
          <button type="button" className="btn btn-small btn-ghost" onClick={() => setJoining(false)}>
            Cancel
          </button>
        </form>
      )}
      {error && <span className="form-error small">{error}</span>}
    </div>
  );
}

function Convert({ email, onDone }: { email: InboxEmail; onDone: () => void }) {
  const agencies = useApi<{ id: number; name: string }[]>("/agencies");
  const [agency, setAgency] = useState("");
  const [error, setError] = useState<string | null>(null);
  const go = async () => {
    setError(null);
    try {
      await api(`/inbox/${email.id}/convert`, { method: "POST", body: { agency_id: Number(agency) } });
      onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };
  return (
    <div className="row">
      <select value={agency} onChange={(e) => setAgency(e.target.value)} aria-label="Agency">
        <option value="">Place with agency…</option>
        {agencies.data?.map((a) => (
          <option key={a.id} value={a.id}>
            {a.name}
          </option>
        ))}
      </select>
      <button className="btn btn-small" disabled={!agency} onClick={go}>
        Create ticket
      </button>
      {error && <span className="form-error small">{error}</span>}
    </div>
  );
}

export default function InboxPage() {
  const meta = useApi<Meta>("/meta");
  const data = useApi<{ intake_enabled: boolean; counts: Record<string, number>; emails: InboxEmail[] }>("/inbox");
  const [result, setResult] = useState<InboxResult | null>(null);
  const [open, setOpen] = useState<Set<number>>(new Set());
  const toggle = (id: number) =>
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  const now = useNow();
  useLiveReload(data.reload, (ev) => ev.type === "inbox" || ev.type === "automations");

  const d = data.data;
  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Inbox</h1>
          <p className="muted">
            Emails to the support mailbox become tickets, or replies on the right ticket, without waiting for anyone.
            Each row shows what OpsDesk read; if it got one wrong, split the email off or join its ticket to another.
            The same email delivered twice is recorded once (Message-ID). Unknown senders wait here; intake never
            guesses an agency.
          </p>
        </div>
      </header>
      {d && !d.intake_enabled && (
        <div className="paused-banner">❚❚ Email intake is paused. New emails are held and processed when it resumes (Automations).</div>
      )}
      {d && meta.data?.demo_mode && <Simulator inbox={d.emails} onDone={(r) => { setResult(r); setOpen((prev) => new Set(prev).add(r.id)); data.reload(); }} />}
      {result && (
        <div className="state">
          <strong>{result.duplicate ? "Duplicate delivery ignored." : STATUS[result.status].label + "."}</strong>{" "}
          {result.note}
          {result.ticket_id && (
            <Link to={`/tickets/${result.ticket_id}`} className="btn btn-small">
              Open #{result.ticket_id}
            </Link>
          )}
        </div>
      )}
      {data.loading && !d && <Loading />}
      {data.error && <ErrorBox message={data.error} onRetry={data.reload} />}
      {d && d.emails.length === 0 && <Empty title="No emails yet" />}
      {d && d.emails.length > 0 && (
        <table className="queue">
          <thead>
            <tr>
              <th>Received</th>
              <th>From</th>
              <th>Subject</th>
              <th>Result</th>
              <th>Ticket</th>
            </tr>
          </thead>
          <tbody>
            {d.emails.map((e) => {
              const shown = open.has(e.id);
              const hasFlow = e.trace.length > 0 || e.status === "reading";
              const detailId = `email-${e.id}-detail`;
              return (
                <Fragment key={e.id}>
                  <tr>
                    <td className="small">{ago(e.received_at, now)}</td>
                    <td>
                      {e.from_name || e.from_email}
                      <div className="muted small">{e.from_email}</div>
                      {e.agency && <div className="muted small">{e.agency}</div>}
                    </td>
                    <td>
                      {e.subject || <span className="muted">(no subject)</span>}
                      <div className="muted small">{e.body.slice(0, 90)}</div>
                    </td>
                    <td>
                      <span className={`pill pill-${STATUS[e.status].kind}`}>{STATUS[e.status].label}</span>
                      {hasFlow ? (
                        <div>
                          <button type="button" className="row-toggle" aria-expanded={shown} aria-controls={detailId} onClick={() => toggle(e.id)}>
                            {shown ? "Hide" : "How it was handled"}
                          </button>
                        </div>
                      ) : (
                        <div className="muted small">{e.note}</div>
                      )}
                      {e.reading && <ReadLine r={e.reading} />}
                      {e.status === "unmatched" && <Convert email={e} onDone={data.reload} />}
                      {(e.can_split || e.can_join) && <Fix email={e} onDone={data.reload} />}
                    </td>
                    <td>{e.ticket_id ? <Link to={`/tickets/${e.ticket_id}`}>#{e.ticket_id}</Link> : "—"}</td>
                  </tr>
                  {shown && hasFlow && <EmailDetail email={e} id={detailId} />}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      )}
    </div>
  );
}
