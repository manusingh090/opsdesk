import { useEffect, useState, type FormEvent } from "react";
import { api, newKey, useApi } from "../../api/client";
import type { ContactSuggestion, Recipient, RecipientKind, SideThread, TicketDetail } from "../../api/types";
import { ago, fmt } from "../../components/ui";
import { usePresence } from "../../app/presence";
import { composerKeys } from "../../app/shortcuts";
import { TypingWarning } from "./Presence";
import type { Act } from "./shared";
import TemplatePicker, { stillMissing } from "../../components/TemplatePicker";

const KIND_LABEL: Record<RecipientKind, string> = {
  supplier: "Supplier",
  hotel: "Hotel",
  agency: "Agency",
  internal: "TBO",
};
const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;

/** Magic links: a supplier or hotel answers this conversation in a browser, no account needed. */
function ReplyLinks({ ticketId, th, now }: { ticketId: number; th: SideThread; now: number }) {
  const [links, setLinks] = useState<Record<number, string>>({});
  const [error, setError] = useState<string | null>(null);
  const portalPeople = th.participants.filter((p) => p.kind === "supplier" || p.kind === "hotel");
  if (portalPeople.length === 0) return null;
  const base = (pid: number) => `/tickets/${ticketId}/threads/${th.id}/participants/${pid}/link`;
  const make = async (pid: number) => {
    setError(null);
    try {
      const r = await api<{ path: string }>(base(pid), { method: "POST" });
      const url = `${window.location.origin}${r.path}`;
      setLinks((l) => ({ ...l, [pid]: url }));
      await navigator.clipboard?.writeText(url).catch(() => undefined);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };
  const withdraw = async (pid: number) => {
    if (!window.confirm("Withdraw every reply link given to this person?")) return;
    await api(`${base(pid)}/revoke`, { method: "POST" }).catch((e) => setError(String(e)));
    setLinks((l) => {
      const next = { ...l };
      delete next[pid];
      return next;
    });
  };
  return (
    <div className="reply-links">
      <span className="why-label">Reply links · they answer in a browser, no account, and it lands here</span>
      {portalPeople.map((p) => (
        <div key={p.id} className="reply-link-row small">
          <strong>{p.name}</strong>
          <span className="muted">
            {p.portal_seen_at ? `opened ${ago(p.portal_seen_at, now)}` : p.portal_link_at ? `link given ${ago(p.portal_link_at, now)}, not opened yet` : "no link yet"}
          </span>
          {links[p.id] ? (
            <a className="mono" href={links[p.id]} target="_blank" rel="noreferrer" title="Copied to the clipboard">
              {links[p.id].replace(/^https?:\/\//, "").slice(0, 36)}…
            </a>
          ) : null}
          <span className="push-right row flush">
            <button type="button" className="btn btn-small" onClick={() => make(p.id)}>
              {links[p.id] ? "Copied" : "Copy reply link"}
            </button>
            {(p.portal_link_at || links[p.id]) && (
              <button type="button" className="btn btn-ghost btn-small" onClick={() => withdraw(p.id)}>
                Withdraw
              </button>
            )}
          </span>
        </div>
      ))}
      {error && <div className="form-error">{error}</div>}
    </div>
  );
}

function RecipientChip({ r, onRemove }: { r: Recipient; onRemove?: () => void }) {
  return (
    <span className={`recipient recipient-${r.kind}`} title={r.email}>
      <span className="recipient-kind">{KIND_LABEL[r.kind]}</span>
      {r.name}
      {onRemove && (
        <button type="button" className="recipient-x" onClick={onRemove} aria-label={`Remove ${r.name}`}>
          ×
        </button>
      )}
    </span>
  );
}

/** Explicit recipient list: pick from suggestions or add any address. */
function RecipientPicker({
  ticketId,
  value,
  onChange,
}: {
  ticketId: number;
  value: Recipient[];
  onChange: (next: Recipient[]) => void;
}) {
  const suggestions = useApi<ContactSuggestion[]>(`/contacts?ticket_id=${ticketId}`);
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [kind, setKind] = useState<RecipientKind>("supplier");
  const [error, setError] = useState<string | null>(null);
  const chosen = new Set(value.map((r) => r.email.toLowerCase()));

  const add = (r: Recipient) => {
    if (chosen.has(r.email.toLowerCase())) return;
    if (value.length >= 10) {
      setError("At most 10 recipients.");
      return;
    }
    onChange([...value, r]);
  };

  const addManual = () => {
    const e = email.trim();
    if (!EMAIL.test(e)) {
      setError("Enter a valid email address.");
      return;
    }
    setError(null);
    add({ name: name.trim() || e, email: e, kind });
    setName("");
    setEmail("");
  };

  const open = (suggestions.data ?? []).filter((s) => !chosen.has(s.email.toLowerCase()));

  return (
    <div className="picker">
      <div className="recipients">
        {value.length === 0 && <span className="muted small">No recipients yet. Add at least one.</span>}
        {value.map((r) => (
          <RecipientChip key={r.email} r={r} onRemove={() => onChange(value.filter((x) => x.email !== r.email))} />
        ))}
      </div>
      {open.length > 0 && (
        <div className="suggest">
          <span className="muted small">Suggested:</span>
          {open.map((s) => (
            <button key={s.email} type="button" className="suggest-btn" onClick={() => add(s)} title={`${s.email} · ${s.why}`}>
              + {s.name} <span className="muted">· {s.why}</span>
            </button>
          ))}
        </div>
      )}
      <div className="manual">
        <input placeholder="Name" value={name} onChange={(e) => setName(e.target.value)} />
        <input placeholder="email@example.com" value={email} onChange={(e) => setEmail(e.target.value)} />
        <select value={kind} onChange={(e) => setKind(e.target.value as RecipientKind)} aria-label="Recipient type">
          {Object.entries(KIND_LABEL).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
        <button type="button" className="btn btn-small" onClick={addManual}>
          Add
        </button>
      </div>
      {error && <div className="form-error">{error}</div>}
    </div>
  );
}

function NewThread({ ticketId, busy, act, onDone }: { ticketId: number; busy: boolean; act: Act; onDone: () => void }) {
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [missing, setMissing] = useState<string[]>([]);
  const [recipients, setRecipients] = useState<Recipient[]>([]);
  const { typing } = usePresence();
  const [key, setKey] = useState(newKey);
  useEffect(() => setKey(newKey()), [subject, body, recipients]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (await act("/threads", { subject, recipients, body }, "POST", key)) onDone();
  };

  return (
    <form className="form thread-new" onSubmit={submit}>
      <label>
        Subject
        <input value={subject} onChange={(e) => setSubject(e.target.value)} minLength={3} maxLength={200} required />
      </label>
      <div className="form-label">To</div>
      <RecipientPicker ticketId={ticketId} value={recipients} onChange={setRecipients} />
      <label>
        Message
        <textarea
          value={body}
          onChange={(e) => {
            setBody(e.target.value);
            typing("supplier");
          }}
          onKeyDown={composerKeys}
          rows={3}
          required
        />
      </label>
      <FillHint body={body} missing={missing} />
      <TypingWarning box="supplier" />
      <div className="row">
        <TemplatePicker ticketId={ticketId} channel="supplier" onInsert={(text, miss) => insert(setBody, setMissing, text, miss)} />
        <button className="btn btn-primary" disabled={busy || recipients.length === 0}>
          Send to {recipients.length} recipient{recipients.length === 1 ? "" : "s"}
        </button>
        <button type="button" className="btn btn-ghost" onClick={onDone}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function Thread({ ticketId, th, busy, act, now }: { ticketId: number; th: SideThread; busy: boolean; act: Act; now: number }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<Recipient[]>([]);
  const [mode, setMode] = useState<"send" | "log">("send");
  const [body, setBody] = useState("");
  const [missing, setMissing] = useState<string[]>([]);
  const [from, setFrom] = useState<number | "">("");
  const { typing } = usePresence();
  const [key, setKey] = useState(newKey);
  useEffect(() => setKey(newKey()), [body, mode, from]);
  const base = `/threads/${th.id}`;
  const open = th.status === "open";

  const startEdit = () => {
    setDraft(th.participants.map(({ name, email, kind }) => ({ name, email, kind })));
    setEditing(true);
  };

  const saveRecipients = async () => {
    if (await act(`${base}/recipients`, { recipients: draft }, "PUT")) setEditing(false);
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const payload =
      mode === "send"
        ? { body }
        : { body, direction: "inbound", from_participant_id: from === "" ? null : from };
    if (await act(`${base}/messages`, payload, "POST", key)) {
      setBody("");
      setMissing([]);
      setFrom("");
    }
  };

  return (
    <div className={`thread ${open ? "" : "thread-closed"}`}>
      <div className="thread-head">
        <strong>{th.subject}</strong>
        <span className={`pill ${open ? "pill-status-open" : "pill-status-closed"}`}>{open ? "Open" : "Closed"}</span>
        <span className="muted small">updated {ago(th.updated_at, now)}</span>
        <button className="btn btn-small btn-ghost push-right" disabled={busy} onClick={() => act(base, { status: open ? "closed" : "open" }, "PATCH")}>
          {open ? "Close" : "Reopen"}
        </button>
      </div>

      {th.ladder && (
        <div className={`ladder-line${Date.parse(th.ladder.climbs_at) <= now ? " due" : ""}`}>
          Waiting on <strong>{th.ladder.waiting_on}</strong> since {fmt(th.ladder.since)}.{" "}
          {th.ladder.top
            ? "Everyone on their ladder has been asked: call them."
            : Date.parse(th.ladder.climbs_at) <= now
              ? "The supplier ladder brings in their next contact now."
              : `No reply by ${fmt(th.ladder.climbs_at)} and the supplier ladder brings in their next contact.`}
        </div>
      )}
      <div className="thread-recipients">
        <span className="why-label">Recipients · owned by this thread, unchanged by transfers</span>
        {!editing ? (
          <div className="recipients">
            {th.participants.map((p) => (
              <RecipientChip key={p.id} r={p} />
            ))}
            <button className="btn btn-small btn-ghost" disabled={busy} onClick={startEdit}>
              Edit
            </button>
          </div>
        ) : (
          <>
            <RecipientPicker ticketId={ticketId} value={draft} onChange={setDraft} />
            <div className="row">
              <button className="btn btn-small btn-primary" disabled={busy || draft.length === 0} onClick={saveRecipients}>
                Save recipients
              </button>
              <button className="btn btn-small btn-ghost" onClick={() => setEditing(false)}>
                Cancel
              </button>
            </div>
          </>
        )}
      </div>

      {open && <ReplyLinks ticketId={ticketId} th={th} now={now} />}

      <ul className="thread-messages">
        {th.messages.map((m) => (
          <li key={m.id} className={`tmsg tmsg-${m.direction}`}>
            <div className="comment-head">
              <strong>{m.direction === "inbound" ? `Reply from ${m.author_label}` : m.author_label}</strong>
              {m.via === "portal" && <span className="chip chip-portal">via supplier portal</span>}
              <span className="muted small">{ago(m.at, now)}</span>
            </div>
            <p className="pre">{m.body}</p>
            {m.direction === "outbound" ? (
              <div className="delivered small">
                Delivered to {m.recipients.map((r) => r.name).join(", ")}
              </div>
            ) : (
              <div className="delivered small">From {m.from_email}</div>
            )}
          </li>
        ))}
      </ul>

      <form className="form" onSubmit={submit}>
        <div className="toggle" role="radiogroup" aria-label="Message type">
          <button type="button" className={mode === "send" ? "on" : ""} onClick={() => setMode("send")}>
            Send message
          </button>
          <button type="button" className={mode === "log" ? "on" : ""} onClick={() => setMode("log")}>
            Log a reply received
          </button>
        </div>
        {mode === "log" && (
          <select value={from} onChange={(e) => setFrom(e.target.value ? Number(e.target.value) : "")} required aria-label="Reply from">
            <option value="">Reply from…</option>
            {th.participants.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name}
              </option>
            ))}
          </select>
        )}
        <textarea
          value={body}
          onChange={(e) => {
            setBody(e.target.value);
            if (mode === "send") typing("supplier");
          }}
          onKeyDown={composerKeys}
          rows={2}
          required
          placeholder={mode === "send" ? "Message" : "What did they say?"}
        />
        {mode === "send" && <FillHint body={body} missing={missing} />}
        {mode === "send" && <TypingWarning box="supplier" />}
        <div className="row">
          {mode === "send" && (
            <TemplatePicker ticketId={ticketId} channel="supplier" onInsert={(text, miss) => insert(setBody, setMissing, text, miss)} />
          )}
          <button className="btn btn-primary btn-small" disabled={busy || !body.trim() || (mode === "send" && !open)}>
            {mode === "send" ? `Send to ${th.participants.length} recipient${th.participants.length === 1 ? "" : "s"}` : "Log reply"}
          </button>
          {mode === "send" && !open && <span className="muted small"> Reopen to send.</span>}
        </div>
      </form>
    </div>
  );
}

/** `bare` drops the card and heading, for use inside the ticket page's Supplier tab. */
/** Add a template's text to a message box (after a blank line when there is already text). */
function insert(setBody: (f: (b: string) => string) => void, setMissing: (f: (m: string[]) => string[]) => void, text: string, miss: string[]) {
  setBody((b) => (b.trim() ? `${b.trimEnd()}\n\n${text}` : text));
  setMissing((m) => [...new Set([...m, ...miss])]);
}

function FillHint({ body, missing }: { body: string; missing: string[] }) {
  const toFill = stillMissing(body, missing);
  return toFill.length ? <p className="small fill-hint">Fill in before sending: {toFill.map((f) => `[${f}]`).join(", ")}</p> : null;
}

export default function SideThreads({ t, busy, act, now, bare = false }: { t: TicketDetail; busy: boolean; act: Act; now: number; bare?: boolean }) {
  const [composing, setComposing] = useState(false);
  return (
    <div className={bare ? "side-threads" : "card"}>
      <div className="card-head">
        {bare ? (
          <span />
        ) : (
          <h3>
            Side conversations {t.side_threads.length > 0 && <span className="count">{t.side_threads.length}</span>}
          </h3>
        )}
        {!composing && (
          <button className="btn btn-small" onClick={() => setComposing(true)}>
            New side conversation
          </button>
        )}
      </div>
      <p className="muted small">
        With suppliers, hotels or the agency. Internal to TBO; recipients stay with the thread when the ticket moves.
      </p>
      {composing && <NewThread ticketId={t.id} busy={busy} act={act} onDone={() => setComposing(false)} />}
      {t.side_threads.length === 0 && !composing && <p className="muted small">None yet.</p>}
      {t.side_threads.map((th) => (
        <Thread key={th.id} ticketId={t.id} th={th} busy={busy} act={act} now={now} />
      ))}
    </div>
  );
}
