import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { useApi } from "../../api/client";
import type { Agent, Meta, TicketDetail } from "../../api/types";
import HotelTime from "../../components/HotelTime";
import { Icon } from "../../components/icons";
import { PriorityPill, SlaBadge, StatusPill } from "../../components/ui";
import { composerKeys, useShortcuts } from "../../app/shortcuts";
import { isForeign, languageName } from "../../components/Language";
import { TierBadge } from "../../components/Tier";
import Reminders from "./Reminders";
import type { Act } from "./shared";

/** The status flow shown under the header. Escalated sits outside it and shows as a chip. */
const FLOW = ["new", "open", "pending", "resolved", "closed"] as const;
const FLOW_LABEL: Record<string, string> = { new: "New", open: "Open", pending: "Pending", resolved: "Resolved", closed: "Closed" };
const WAITING_ON = [
  { key: "agency", label: "The agency", note: "clock paused" },
  { key: "supplier", label: "A supplier", note: "paused up to 1h (P2), 4h (P3), 8h (P4); never P1" },
  { key: "team", label: "Another TBO team", note: "paused up to 1h (P2), 4h (P3), 8h (P4); never P1" },
] as const;
const WAITING_SHORT: Record<string, string> = { agency: "agency", supplier: "supplier", team: "TBO team" };

/** Title, booking facts, intent and priority, staff actions (transfer, escalate) and the status flow. */
export default function CaseHeader({ t, staff, busy, act, now }: { t: TicketDetail; staff: boolean; busy: boolean; act: Act; now: number }) {
  const meta = useApi<Meta>(staff ? "/meta" : null);
  const [editIntent, setEditIntent] = useState(false);
  const [mode, setMode] = useState<"escalate" | "deescalate" | "transfer" | "remind" | null>(null);
  const [pickPending, setPickPending] = useState(false);
  const [text, setText] = useState("");
  const workable = ["new", "open", "pending"].includes(t.status);
  const agents = useApi<Agent[]>(staff && mode === "transfer" ? "/agents" : null);
  const others = (agents.data ?? []).filter((a) => a.role === "agent" && a.id !== t.assignee_id);
  const allowed = new Set(t.allowed_transitions);
  const current = FLOW.indexOf(t.status as (typeof FLOW)[number]);
  // Opens the form only: escalating still needs a reason and a click.
  useShortcuts("Ticket", [{ keys: ["e"], label: "Escalate to an EM (opens the form)", run: () => setMode("escalate") }], staff && t.can_escalate && !busy);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const ok = mode === "escalate" ? await act("/escalate", { reason: text }) : await act("/deescalate", { note: text });
    if (ok) {
      setMode(null);
      setText("");
    }
  };

  return (
    <header className="case-head">
      <div className="case-head-top">
        <div className="case-head-main">
          <div className="case-title-row">
            <span className="case-id tabular">#{t.id}</span>
            <h2 className="case-title">{t.title}</h2>
          </div>
          <div className="case-facts">
            {t.tboh && <span className="tboh">{t.tboh}</span>}
            <span>
              <Icon name="building" size={14} /> {t.agency_name} {staff && <TierBadge tier={t.agency_tier} />} · {t.region}
            </span>
            {t.hotel_name && (
              <span>
                <Icon name="hotel" size={14} /> {t.hotel_name}
              </span>
            )}
            {t.check_in && (
              <span className="strong">
                <Icon name="clock" size={14} className="teal" /> Check-in <HotelTime ts={t.check_in} tz={t.hotel_tz} compact />
              </span>
            )}
          </div>
          <div className="chips">
            {staff && editIntent && meta.data ? (
              <select
                className="chip-select"
                value={t.intent ?? ""}
                disabled={busy}
                autoFocus
                onBlur={() => setEditIntent(false)}
                onKeyDown={(e) => e.key === "Escape" && setEditIntent(false)}
                onChange={async (e) => {
                  if (await act("", { intent: e.target.value }, "PATCH")) setEditIntent(false);
                }}
                aria-label="Intent"
              >
                {!t.intent && <option value="">Choose an intent</option>}
                {meta.data.intents.map((i) => (
                  <option key={i.key} value={i.key}>
                    {i.label}
                  </option>
                ))}
              </select>
            ) : (
              (t.intent_label || staff) && (
                <span className="chip">
                  {t.intent_label ?? "No intent"}
                  {t.intent_source === "auto_low" && <span className="warn-text"> · needs review</span>}
                  {staff && (
                    <button type="button" className="chip-action" onClick={() => setEditIntent(true)} title="Corrections are logged to retrain the classifier">
                      Change
                    </button>
                  )}
                </span>
              )
            )}
            <PriorityPill p={t.priority} />
            <SlaBadge sla={t.sla} createdAt={t.created_at} status={t.status} now={now} />
            {t.channel === "email" && (
              <span className="chip">
                <Icon name="mail" size={12} /> via email
              </span>
            )}
            {isForeign(t.language) && (
              <span className="chip chip-language" title="Detected when the ticket arrived">
                {languageName(t.language)}
              </span>
            )}
            {t.incident && (
              staff ? (
                <Link to={`/disruptions?i=${t.incident.id}`} className="chip chip-incident" title={t.incident.owner ? `Owner: ${t.incident.owner}` : undefined}>
                  <Icon name="alert" size={12} /> Incident #{t.incident.id}: {t.incident.title}
                  {t.incident.status === "resolved" ? " (resolved)" : ""}
                </Link>
              ) : (
                <span className="chip chip-incident">
                  <Icon name="alert" size={12} /> Part of a wider disruption TBO is handling
                </span>
              )
            )}
            {staff && t.agency_health && (
              <span
                className={`chip health-chip health-${t.agency_health.level}`}
                title={`${t.agency_name} health ${t.agency_health.score}/100${t.agency_health.trend === "falling" ? ", falling" : ""}: ${t.agency_health.reasons.join("; ")}`}
              >
                {t.agency_health.level === "at_risk" ? "Agency at risk" : "Agency on watch"}
                {t.agency_health.trend === "falling" ? " ▼" : ""}
              </span>
            )}
            {t.channel === "proactive" && (
              <span className="chip chip-proactive" title="OpsDesk spotted this problem and opened the case before the agency got in touch">
                <Icon name="zap" size={12} /> Opened by OpsDesk
              </span>
            )}
          </div>
        </div>

        {staff && (
          <div className="case-actions">
            <button className="btn btn-small" aria-expanded={mode === "remind"} onClick={() => setMode(mode === "remind" ? null : "remind")}>
              <Icon name="bell" size={14} /> Remind me
            </button>
            {workable && (
              <button className="btn btn-small" disabled={busy} onClick={() => setMode(mode === "transfer" ? null : "transfer")}>
                <Icon name="transfer" size={14} /> Transfer
              </button>
            )}
            {t.can_escalate && (
              <button className="btn btn-small btn-danger" disabled={busy} onClick={() => setMode("escalate")}>
                <Icon name="alert" size={14} /> Escalate to EM
              </button>
            )}
            {t.can_deescalate && (
              <button className="btn btn-small btn-soft-danger" disabled={busy} onClick={() => setMode("deescalate")}>
                <Icon name="check" size={14} /> Return to agent queue
              </button>
            )}
          </div>
        )}
      </div>

      <div className="status-flow" aria-label="Status">
        <span className="status-flow-label">Status</span>
        {!staff || t.status === "escalated" ? <StatusPill s={t.status} /> : null}
        {staff &&
          FLOW.map((s, i) => {
            const isCurrent = s === t.status;
            const done = current >= 0 && i < current;
            return (
              <span key={s} className="status-step">
                <button
                  type="button"
                  className={`step${isCurrent ? " current" : done ? " done" : ""}`}
                  disabled={busy || isCurrent || !allowed.has(s)}
                  title={isCurrent || allowed.has(s) ? undefined : "Not available from the current status"}
                  onClick={() => {
                    if (s === "pending") {
                      setPickPending(true);
                      return;
                    }
                    const open = t.playbook?.missing_required ?? [];
                    if (s === "resolved" && open.length && !window.confirm(`${open.length} required playbook step(s) not done:\n- ${open.join("\n- ")}\n\nResolve anyway?`)) return;
                    act("", { status: s }, "PATCH");
                  }}
                >
                  {s === "pending" && isCurrent && t.pending_on ? `Pending · ${WAITING_SHORT[t.pending_on]}` : FLOW_LABEL[s]}
                </button>
                {s === "pending" && isCurrent && (
                  <button type="button" className="linkish small" disabled={busy} onClick={() => setPickPending(true)}>
                    change
                  </button>
                )}
                {i < FLOW.length - 1 && (
                  <span className="step-sep" aria-hidden>
                    ›
                  </span>
                )}
              </span>
            );
          })}
      </div>

      {staff && pickPending && (
        <div className="case-panel pending-pick">
          <span className="small">Waiting on:</span>
          {WAITING_ON.map((w) => (
            <button
              key={w.key}
              type="button"
              className={`btn btn-small${t.status === "pending" && t.pending_on === w.key ? " btn-primary" : ""}`}
              disabled={busy}
              title={w.note}
              onClick={async () => {
                const body = t.status === "pending" ? { pending_on: w.key } : { status: "pending", pending_on: w.key };
                if (await act("", body, "PATCH")) setPickPending(false);
              }}
            >
              {w.label}
            </button>
          ))}
          <button type="button" className="btn btn-ghost btn-small" onClick={() => setPickPending(false)}>
            Cancel
          </button>
          <span className="muted small">The agency pauses the SLA; a supplier or another team pauses it for a limited time, never for P1.</span>
        </div>
      )}
      {mode === "remind" && <Reminders t={t} onClose={() => setMode(null)} />}
      {mode === "transfer" && (
        <div className="case-panel">
          <select
            value=""
            disabled={busy || agents.loading}
            autoFocus
            onChange={async (e) => {
              if (e.target.value && (await act("/assign", { assignee_id: Number(e.target.value) }))) setMode(null);
            }}
            aria-label="Transfer to"
          >
            <option value="">{agents.loading ? "Loading agents…" : "Transfer to…"}</option>
            {others.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name} · {a.regions.join("/")} · {a.load}/{a.capacity}
                {a.available ? "" : " · unavailable"}
              </option>
            ))}
          </select>
          <span className="muted small">Side conversations and their recipients move with the ticket.</span>
          <button type="button" className="btn btn-small btn-ghost" onClick={() => setMode(null)}>
            Cancel
          </button>
        </div>
      )}
      {(mode === "escalate" || mode === "deescalate") && (
        <form onSubmit={submit} className="form case-panel case-panel-form">
          <label>
            {mode === "escalate" ? "Why does this need an Escalation Manager?" : "Note for the agent"}
            <textarea value={text} onChange={(e) => setText(e.target.value)} onKeyDown={composerKeys} rows={2} minLength={3} required autoFocus />
          </label>
          <div className="row">
            <button className={`btn btn-small ${mode === "escalate" ? "btn-danger" : "btn-primary"}`} disabled={busy}>
              {mode === "escalate" ? "Escalate" : "Return"}
            </button>
            <button type="button" className="btn btn-small btn-ghost" onClick={() => setMode(null)}>
              Cancel
            </button>
          </div>
        </form>
      )}
    </header>
  );
}
