import { useEffect, useRef, useState, type FormEvent } from "react";
import { api, newKey, useApi } from "../../api/client";
import { Translated, isForeign, languageName } from "../../components/Language";
import type { EmailDelivery, ReplyDraft, TicketDetail } from "../../api/types";
import { ago } from "../../components/ui";
import TemplatePicker, { stillMissing, TopTemplate } from "../../components/TemplatePicker";
import { usePresence } from "../../app/presence";
import { composerKeys, useShortcuts } from "../../app/shortcuts";
import { useMentions, withMentions } from "./Mentions";
import { TypingWarning } from "./Presence";
import type { Act } from "./shared";
import SideThreads from "./SideThreads";

type Tab = "agency" | "supplier" | "internal";

/** Agency replies, side conversations with suppliers and hotels, and internal notes, one tab each. */
export default function Threads({ t, staff, busy, act, now }: { t: TicketDetail; staff: boolean; busy: boolean; act: Act; now: number }) {
  const [tab, setTab] = useState<Tab>("agency");
  const pane = useRef<HTMLDivElement>(null);
  const [focusAsk, setFocusAsk] = useState(0); // bumped by r and n: put the cursor in the box once the tab shows
  useEffect(() => {
    if (!focusAsk) return;
    const area = pane.current?.querySelector<HTMLTextAreaElement>(".composer textarea");
    if (area) area.focus();
    else pane.current?.scrollIntoView({ block: "nearest" }); // closed ticket: no box, just show the tab
  }, [focusAsk]);
  const goTo = (next: Tab, focus: boolean) => {
    setTab(next);
    if (focus) setFocusAsk((n) => n + 1);
    else window.requestAnimationFrame(() => pane.current?.scrollIntoView({ block: "nearest" }));
  };
  useShortcuts(
    "Ticket",
    [
      { keys: ["r"], label: "Reply to the agency", run: () => goTo("agency", true) },
      { keys: ["n"], label: "Add an internal note", run: () => goTo("internal", true) },
      { keys: ["s"], label: "Show supplier and hotel threads", run: () => goTo("supplier", false) },
    ],
    staff,
  );
  const external = t.comments.filter((c) => c.visibility !== "internal");
  const internal = t.comments.filter((c) => c.visibility === "internal");
  const tabs: [Tab, string, number][] = [
    ["agency", "Agency", external.length],
    ["supplier", "Supplier and hotel", t.side_threads.length],
    ["internal", "Internal", internal.length],
  ];

  return (
    <div className="card threads" ref={pane}>
      <div className="tabs" role={staff ? "tablist" : undefined}>
        {staff ? (
          tabs.map(([k, label, n]) => (
            <button key={k} type="button" role="tab" aria-selected={tab === k} className={`tab tab-${k}${tab === k ? " on" : ""}`} onClick={() => setTab(k)}>
              {label} <span className="tab-count">{n}</span>
            </button>
          ))
        ) : (
          <span className="tab on">Conversation</span>
        )}
      </div>
      <div className="threads-body">
        {tab === "supplier" && staff ? (
          <SideThreads t={t} busy={busy} act={act} now={now} bare />
        ) : (
          <Messages
            key={tab}
            items={tab === "internal" ? internal : external}
            internal={tab === "internal"}
            placeholder={tab === "internal" ? "Add an internal note (only TBO staff see this). Type @ to mention someone" : staff ? `Reply to ${t.agency_name}` : "Write to the TBO ops desk"}
            closed={t.status === "closed"}
            busy={busy}
            now={now}
            onSend={(body, key, mentions, translated) =>
              act(
                "/comments",
                { body, visibility: tab === "internal" ? "internal" : "external", ...(mentions.length ? { mentions } : {}), ...(translated ?? {}) },
                "POST",
                key,
              )
            }
            templatesFor={staff && tab === "agency" ? t.id : null}
            staff={staff}
            replyLanguage={staff && tab === "agency" && isForeign(t.language) ? t.language! : null}
          />
        )}
      </div>
    </div>
  );
}

function Messages({
  items,
  internal,
  placeholder,
  closed,
  busy,
  now,
  onSend,
  templatesFor,
  staff,
  replyLanguage,
}: {
  items: TicketDetail["comments"];
  internal: boolean;
  placeholder: string;
  closed: boolean;
  busy: boolean;
  now: number;
  onSend: (body: string, key: string, mentions: number[], translated?: { original: string; language: string }) => Promise<boolean>;
  templatesFor: number | null; // ticket id: offer reply templates (staff, agency tab)
  staff: boolean;
  replyLanguage: string | null; // staff writing to an agency that wrote in another language
}) {
  const [body, setBody] = useState("");
  const { typing } = usePresence();
  const box = internal ? "internal" : "agency";
  const [missing, setMissing] = useState<string[]>([]);
  const toFill = stillMissing(body, missing);
  const [key, setKey] = useState(newKey); // one key per draft: retries and double-clicks post once
  useEffect(() => setKey(newKey()), [body]);
  const area = useRef<HTMLTextAreaElement>(null);
  const mention = useMentions(internal, body, setBody, area); // @name in internal notes only

  const insertTemplate = (text: string, miss: string[]) => {
    setBody((b) => (b.trim() ? `${b.trimEnd()}\n\n${text}` : text));
    typing(box);
    setMissing((m) => [...new Set([...m, ...miss])]);
  };

  const [drafting, setDrafting] = useState(false);
  const [draftNote, setDraftNote] = useState<string | null>(null);
  const draft = async () => {
    if (templatesFor === null) return;
    if (body.trim() && !window.confirm("Replace what you have typed with a draft?")) return;
    setDrafting(true);
    setDraftNote(null);
    try {
      const d = await api<ReplyDraft>(`/tickets/${templatesFor}/draft`, { method: "POST" });
      if (d.text) {
        setBody(d.text);
        setMissing(d.missing);
        typing(box);
      }
      setDraftNote(d.source === "ai" ? `AI draft. ${d.note}` : d.note);
    } catch (e) {
      setDraftNote((e as Error).message);
    } finally {
      setDrafting(false);
    }
  };

  // Reply in the agency's language: preview the translation, edit it if needed, then send.
  const [translated, setTranslated] = useState<string | null>(null);
  const [translating, setTranslating] = useState(false);
  const [translateNote, setTranslateNote] = useState<string | null>(null);
  const translateOn = useApi<{ enabled: boolean }>(replyLanguage ? "/translate/status" : null);
  useEffect(() => setTranslated(null), [body]);
  const translate = async () => {
    if (!replyLanguage) return;
    setTranslating(true);
    setTranslateNote(null);
    try {
      const r = await api<{ translation: string }>("/translate", { method: "POST", body: { text: body, target: replyLanguage } });
      setTranslated(r.translation);
    } catch (err) {
      setTranslateNote((err as Error).message);
    } finally {
      setTranslating(false);
    }
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const extra = translated && replyLanguage ? { original: body, language: replyLanguage } : undefined;
    if (await onSend(translated && replyLanguage ? translated : body, key, mention.ids(), extra)) {
      setTranslated(null);
      setTranslateNote(null);
      setBody("");
      setMissing([]);
      setDraftNote(null);
      setKey(newKey());
      mention.reset();
    }
  };

  return (
    <>
      {items.length === 0 && <p className="muted small empty-thread">{internal ? "No internal notes yet." : "No replies yet."}</p>}
      {items.length > 0 && (
        <ul className="comments">
          {items.map((c) => (
            <li key={c.id} className={`comment${internal ? " internal" : ""}${c.source === "auto_status" ? " auto" : ""}`}>
              <div className="comment-head">
                <strong>{c.author_label}</strong>
                {c.source === "auto_status" && staff && (
                  <span className="chip auto-chip" title="OpsDesk answered a request for an update with the case's status. It is not a reply from the owner.">
                    Automatic · not a reply from us
                  </span>
                )}
                <span className="muted small push-right">{ago(c.at, now)}</span>
              </div>
              <p className="pre">{internal && c.mentions?.length ? withMentions(c.body, c.mentions, mention.staff) : c.body}</p>
              {staff && c.translation && c.translation_status === "sent" && (
                <Translated text={c.translation} from="en" label={`Sent in ${languageName(c.language)} · the English it was written in`} />
              )}
              {staff && c.translation && c.translation_status === "done" && <Translated text={c.translation} from={c.language} />}
              {staff && !c.translation && isForeign(c.language) && (
                <p className="muted small">Written in {languageName(c.language)}; not translated.</p>
              )}
              {c.email && <EmailLine e={c.email} />}
            </li>
          ))}
        </ul>
      )}
      {!closed && (
        <form onSubmit={submit} className="composer">
          {templatesFor !== null && !body.trim() && <TopTemplate ticketId={templatesFor} onInsert={insertTemplate} />}
          <textarea
            ref={area}
            value={body}
            onChange={(e) => {
              setBody(e.target.value);
              mention.track(e.target.value, e.target.selectionStart);
              typing(box);
            }}
            onKeyDown={(e) => mention.onKeyDown(e) || composerKeys(e)}
            onBlur={() => mention.track("", 0)}
            {...mention.textareaProps}
            rows={Math.min(12, Math.max(3, body.split("\n").length + 1))}
            placeholder={placeholder}
            className={internal ? "internal" : ""}
            required
          />
          {toFill.length > 0 && (
            <p className="small fill-hint">
              Fill in before sending: {toFill.map((f) => `[${f}]`).join(", ")}
            </p>
          )}
          {draftNote && <p className="small draft-note">{draftNote}</p>}
          {translated !== null && replyLanguage && (
            <div className="translated outgoing">
              <span className="translated-label">The agency will read this ({languageName(replyLanguage)}). Edit it if needed:</span>
              <textarea value={translated} onChange={(e) => setTranslated(e.target.value)} rows={Math.min(10, translated.split("\n").length + 2)} />
            </div>
          )}
          {translateNote && <p className="small draft-note">{translateNote}</p>}
          {mention.list}
          <TypingWarning box={box} />
          <div className="composer-foot">
            {templatesFor !== null && (
              <TemplatePicker
                ticketId={templatesFor}
                channel="agency"
                onInsert={insertTemplate}
              />
            )}
            {templatesFor !== null && (
              <button type="button" className="btn btn-ghost btn-small" disabled={drafting} onClick={draft}>
                {drafting ? "Drafting…" : "Draft reply"}
              </button>
            )}
            {replyLanguage && (
              <button
                type="button"
                className="btn btn-ghost btn-small"
                disabled={translating || !body.trim() || translateOn.data?.enabled === false}
                title={
                  translateOn.data?.enabled === false
                    ? "Machine translation is off: it needs an AI provider and the Machine translation switch on"
                    : `Write in English; preview the reply in ${languageName(replyLanguage)} before sending`
                }
                onClick={translate}
              >
                {translating ? "Translating…" : `Reply in ${languageName(replyLanguage)}`}
              </button>
            )}
            <button className={`btn btn-small ${internal ? "btn-amber" : "btn-primary"}`} disabled={busy || !body.trim()}>
              {internal ? "Save note" : translated && replyLanguage ? `Send in ${languageName(replyLanguage)}` : "Send reply"}
            </button>
          </div>
        </form>
      )}
    </>
  );
}

/** One line under a staff reply: was it emailed to the agency, and if not, why. */
function EmailLine({ e }: { e: EmailDelivery }) {
  const redirected = e.sent_to && e.sent_to !== e.to_email;
  const text = {
    sent: redirected ? `Emailed to ${e.sent_to} (test redirect for ${e.to_email})` : `Emailed to ${e.to_email}`,
    queued: e.attempts > 0 ? `Email to ${e.to_email} failed ${e.attempts} of 5 tries, retrying` : `Email to ${e.to_email} waiting to send`,
    sending: `Sending email to ${e.to_email}`,
    failed: `Email to ${e.to_email} failed after ${e.attempts} tries`,
    off: `Not emailed to ${e.to_email}`,
  }[e.status];
  const why = e.status === "sent" ? "" : e.last_error;
  return (
    <p className={`email-line email-${e.status}`}>
      {text}
      {why && <span className="muted">: {why}</span>}
    </p>
  );
}
