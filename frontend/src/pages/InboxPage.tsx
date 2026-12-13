import { useEffect, useMemo, useState, type FormEvent, type ReactNode } from "react";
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

type Filter = "all" | "agency" | "new" | "added";

const FILTERS: { key: Filter; label: string; match: (e: InboxEmail) => boolean }[] = [
  { key: "all", label: "All", match: () => true },
  { key: "agency", label: "Needs an agency", match: (e) => e.status === "unmatched" },
  { key: "new", label: "New tickets", match: (e) => e.status === "ticket_created" || e.status === "converted" },
  { key: "added", label: "Added to cases", match: (e) => e.status === "appended" },
];

/** What intake did with the email, as a sentence for the detail panel. */
function outcome(e: InboxEmail): string {
  const t = e.ticket_id ? `#${e.ticket_id}` : "";
  switch (e.status) {
    case "ticket_created":
      return `Opened ticket ${t}`;
    case "appended":
      return `Added to case ${t}`;
    case "converted":
      return t ? `Placed on ticket ${t} by staff` : "Placed by staff";
    case "duplicate":
      return "Ignored: the same email arrived before";
    case "unmatched":
      return "Waiting: sender not recognised";
    case "held":
      return "Held while intake is paused";
    case "reading":
      return "Reading now";
  }
}

/** One row of "What OpsDesk read". */
function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="inbox-fact">
      <span className="inbox-fact-label">{label}</span>
      <span>{children}</span>
    </div>
  );
}

/** The selected email: the message itself, what OpsDesk read, and what staff can do about it. */
function Detail({ email, onDone, onBack }: { email: InboxEmail; onDone: () => void; onBack: () => void }) {
  const [flow, setFlow] = useState(false);
  const r = email.reading;
  const hasFlow = email.trace.length > 0 || email.status === "reading";
  useEffect(() => setFlow(false), [email.id]);

  return (
    <article className="inbox-detail" aria-label={`Email: ${email.subject || "no subject"}`}>
      <button type="button" className="btn btn-ghost btn-small inbox-back" onClick={onBack}>
        Back to the list
      </button>
      <header>
        <h2>{email.subject || "(no subject)"}</h2>
        <p className="muted">
          From {email.from_name ? `${email.from_name} <${email.from_email}>` : email.from_email}
          {email.agency ? `, ${email.agency}` : ""} · {new Date(email.received_at).toLocaleString()}
        </p>
      </header>
      <p className="inbox-body">{email.body || "(empty email)"}</p>

      <section className="inbox-read">
        <h3>What OpsDesk read</h3>
        {email.summary && <p className="reading-quote">{email.summary}</p>}
        {r ? (
          <>
            <Fact label="Type">
              {r.intent_label ?? "Unclear"}
              {r.urgent && <span className="pill pill-p1 inbox-urgent">Urgent</span>}
            </Fact>
            <Fact label="Sure">
              {r.confidence !== null ? `${Math.round(r.confidence * 100)}%` : "Not given"}, read by {r.source === "llm" ? "AI" : "keyword rules"}
            </Fact>
            <Fact label="Booking found">{r.booking ?? "None"}</Fact>
          </>
        ) : (
          <p className="muted">Not read for an issue: {email.status === "unmatched" ? "the sender is not a known agency." : "it was handled as a reply or a duplicate."}</p>
        )}
        <Fact label="What intake did">
          {email.ticket_id ? <Link to={`/tickets/${email.ticket_id}`}>{outcome(email)}</Link> : outcome(email)}
        </Fact>
        {hasFlow && (
          <button type="button" className="row-toggle" aria-expanded={flow} onClick={() => setFlow(!flow)}>
            {flow ? "Hide the steps" : "How it was handled, step by step"}
          </button>
        )}
        {flow && <FlowPath steps={stepsFor(email)} label={`How email ${email.id} was handled`} />}
      </section>

      <Actions email={email} onDone={onDone} />
    </article>
  );
}

/**
 * The big buttons under the email. Intake has already acted (it never waits for a person),
 * so these open the result or correct it: split an email off a merged case, join its new
 * ticket to another, or place an unknown sender's email with an agency.
 */
function Actions({ email, onDone }: { email: InboxEmail; onDone: () => void }) {
  const [target, setTarget] = useState("");
  const [joining, setJoining] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setJoining(false);
    setTarget("");
    setError(null);
  }, [email.id]);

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
    <div className="inbox-actions">
      {email.ticket_id && (
        <Link className="inbox-action inbox-action-primary" to={`/tickets/${email.ticket_id}`}>
          <span>Open ticket #{email.ticket_id}</span>
          <span className="inbox-action-hint">See the case and reply</span>
        </Link>
      )}
      {email.can_split && (
        <button
          type="button"
          className="inbox-action"
          disabled={busy}
          onClick={() => {
            if (window.confirm(`Give this email its own ticket instead of #${email.ticket_id}? Its message stays on #${email.ticket_id}, with a note saying where it went.`)) run("split");
          }}
        >
          <span>Wrong ticket? Make it separate</span>
          <span className="inbox-action-hint">Opens a new ticket for this email</span>
        </button>
      )}
      {email.can_join && !joining && (
        <button type="button" className="inbox-action" disabled={busy} onClick={() => setJoining(true)}>
          <span>Belongs with another ticket?</span>
          <span className="inbox-action-hint">Join #{email.ticket_id} to it as one case</span>
        </button>
      )}
      {joining && (
        <form
          className="inbox-join"
          onSubmit={(ev: FormEvent) => {
            ev.preventDefault();
            run("join", { ticket_id: Number(target.replace("#", "")) });
          }}
        >
          <label htmlFor={`join-${email.id}`}>Join #{email.ticket_id} to ticket</label>
          <input
            id={`join-${email.id}`}
            value={target}
            onChange={(ev) => setTarget(ev.target.value)}
            inputMode="numeric"
            pattern="#?[0-9]+"
            placeholder="#1002"
            required
            autoFocus
          />
          <button className="btn btn-primary" disabled={busy || !target.trim()}>
            Join
          </button>
          <button type="button" className="btn btn-ghost" onClick={() => setJoining(false)}>
            Cancel
          </button>
        </form>
      )}
      {email.status === "unmatched" && <Convert email={email} onDone={onDone} />}
      {error && <div className="form-error">{error}</div>}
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
    <div className="inbox-convert">
      <label htmlFor={`agency-${email.id}`}>Which agency sent this? Intake never guesses.</label>
      <div className="row">
        <select id={`agency-${email.id}`} value={agency} onChange={(e) => setAgency(e.target.value)}>
          <option value="">Choose an agency…</option>
          {agencies.data?.map((a) => (
            <option key={a.id} value={a.id}>
              {a.name}
            </option>
          ))}
        </select>
        <button className="btn btn-primary" disabled={!agency} onClick={go}>
          Create ticket
        </button>
      </div>
      {error && <div className="form-error">{error}</div>}
    </div>
  );
}

const wide = () => typeof window !== "undefined" && window.matchMedia("(min-width: 900px)").matches;

export default function InboxPage() {
  const meta = useApi<Meta>("/meta");
  const data = useApi<{ intake_enabled: boolean; counts: Record<string, number>; emails: InboxEmail[] }>("/inbox");
  const [result, setResult] = useState<InboxResult | null>(null);
  const [testing, setTesting] = useState(false);
  const [filter, setFilter] = useState<Filter>("all");
  const [selected, setSelected] = useState<number | null>(null);
  const now = useNow();
  useLiveReload(data.reload, (ev) => ev.type === "inbox" || ev.type === "automations");

  const d = data.data;
  // Unknown senders first (they are the only emails waiting on a person), then newest first.
  const emails = useMemo(
    () => (d ? [...d.emails].sort((a, b) => Number(b.status === "unmatched") - Number(a.status === "unmatched")) : []),
    [d],
  );
  const today = useMemo(() => {
    const start = new Date();
    start.setHours(0, 0, 0, 0);
    return emails.filter((e) => new Date(e.received_at) >= start);
  }, [emails]);
  const count = (f: Filter) => emails.filter(FILTERS.find((x) => x.key === f)!.match).length;
  const shown = emails.filter(FILTERS.find((x) => x.key === filter)!.match);
  const current = shown.find((e) => e.id === selected) ?? null;

  // On a wide screen, always show something on the right.
  useEffect(() => {
    if (!current && shown.length && wide()) setSelected(shown[0].id);
  }, [current, shown]);

  const n = (f: Filter) => today.filter(FILTERS.find((x) => x.key === f)!.match).length;

  return (
    <div className="page inbox-page">
      <header className="page-head">
        <div>
          <h1>Inbox</h1>
          <p className="muted">
            {today.length === 0
              ? "No emails today yet."
              : `Today: ${today.length} email${today.length === 1 ? "" : "s"}. ${n("added")} added to cases, ${n("new")} new tickets${n("agency") ? `, ${n("agency")} need${n("agency") === 1 ? "s" : ""} an agency` : ""}.`}{" "}
            OpsDesk files every email by itself; fix any it got wrong here.
          </p>
        </div>
        {meta.data?.demo_mode && (
          <button type="button" className="btn" aria-expanded={testing} onClick={() => setTesting(!testing)}>
            {testing ? "Close test email" : "Send a test email"}
          </button>
        )}
      </header>
      {d && !d.intake_enabled && (
        <div className="paused-banner">❚❚ Email intake is paused. New emails are held and processed when it resumes (Automations).</div>
      )}
      {d && testing && (
        <Simulator
          inbox={d.emails}
          onDone={(r) => {
            setResult(r);
            setFilter("all");
            setSelected(r.id);
            setTesting(false);
            data.reload();
          }}
        />
      )}
      {result && (
        <div className="state">
          <strong>{result.duplicate ? "Duplicate delivery ignored." : STATUS[result.status].label + "."}</strong> {result.note}
          <button type="button" className="btn btn-small btn-ghost" onClick={() => setResult(null)}>
            Dismiss
          </button>
        </div>
      )}
      {data.loading && !d && <Loading />}
      {data.error && <ErrorBox message={data.error} onRetry={data.reload} />}
      {d && emails.length === 0 && <Empty title="No emails yet" />}
      {d && emails.length > 0 && (
        <>
          <div className="inbox-filters" role="group" aria-label="Show">
            {FILTERS.map((f) => (
              <button key={f.key} type="button" aria-pressed={filter === f.key} className={`chip${filter === f.key ? " on" : ""}`} onClick={() => setFilter(f.key)}>
                {f.label} · {count(f.key)}
              </button>
            ))}
          </div>
          <div className={`inbox-panes${current ? " has-sel" : ""}`}>
            <ul className="inbox-list" aria-label="Emails">
              {shown.length === 0 && <li className="muted inbox-none">Nothing here.</li>}
              {shown.map((e) => (
                <li key={e.id}>
                  <button type="button" className={`inbox-item${e.id === current?.id ? " sel" : ""}`} aria-current={e.id === current?.id} onClick={() => setSelected(e.id)}>
                    <span className="inbox-item-top">
                      <span className="inbox-from">{e.from_name || e.from_email}</span>
                      <span className="muted small">{ago(e.received_at, now)}</span>
                    </span>
                    <span className="inbox-subject">{e.subject || "(no subject)"}</span>
                    <span className="inbox-snippet">{e.body.replace(/\s+/g, " ").slice(0, 120)}</span>
                    <span className="inbox-item-foot">
                      <span className={`pill pill-${STATUS[e.status].kind}`}>{STATUS[e.status].label}</span>
                      {e.ticket_id && <span className="muted small">#{e.ticket_id}</span>}
                      {e.reading?.urgent && <span className="pill pill-p1">Urgent</span>}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
            {current ? (
              <Detail email={current} onDone={data.reload} onBack={() => setSelected(null)} />
            ) : (
              <div className="inbox-detail inbox-detail-empty muted">Choose an email to see what OpsDesk read.</div>
            )}
          </div>
        </>
      )}
    </div>
  );
}
