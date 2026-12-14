import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, useApi } from "../api/client";
import type { AlertItem, AlertKind, AlertList } from "../api/types";
import { useLiveReload, usePollMs } from "../app/live";
import { Icon } from "./icons";
import { ago, useNow } from "./ui";

const KIND_LABEL: Record<AlertKind, string> = {
  assigned: "Assigned to you",
  agency_reply: "Agency replied",
  sla_at_risk: "SLA at risk",
  sla_breached: "SLA breached",
  escalated: "Escalation",
  mention: "Mentioned you",
  reminder: "Reminder",
  supplier_reply: "Supplier answered",
  low_csat: "Low satisfaction",
  handover: "Shift handover",
  promise_due: "Promise due",
  promise_broken: "Promise broken",
  arrival_risk: "Arrival at risk",
  supplier_silent: "Supplier silent",
};
const URGENT = new Set<AlertKind>(["sla_at_risk", "sla_breached", "escalated", "promise_due", "promise_broken", "arrival_risk", "supplier_silent"]);

/** Your own alerts (staff only). The server tells this tab when the list changes; polling is the fallback. */
export default function AlertBell() {
  const alerts = useApi<AlertList>("/alerts?limit=20", usePollMs());
  useLiveReload(alerts.reload, (ev) => ev.type === "alerts");
  const [open, setOpen] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const navigate = useNavigate();
  const now = useNow(30_000);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (!box.current?.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        button.current?.focus();
      }
    };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDown);
      document.removeEventListener("keydown", onKey);
    };
  }, [open]);

  const unread = alerts.data?.unread ?? 0;
  const items = alerts.data?.items ?? [];

  const act = async (fn: () => Promise<unknown>) => {
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not update alerts");
    }
    alerts.reload();
  };

  const openAlert = (a: AlertItem) => {
    setOpen(false);
    navigate(`/tickets/${a.ticket_id}`);
    if (!a.read) void act(() => api(`/alerts/${a.id}/read`, { method: "POST" }));
  };

  return (
    <div className="bell" ref={box}>
      <button
        ref={button}
        type="button"
        className="btn btn-ghost btn-small bell-button"
        aria-haspopup="true"
        aria-expanded={open}
        aria-label={unread ? `Alerts, ${unread} unread` : "Alerts"}
        title="Alerts"
        onClick={() => setOpen((o) => !o)}
      >
        <Icon name="bell" size={16} />
        {unread > 0 && <span className="bell-count">{unread > 99 ? "99+" : unread}</span>}
      </button>
      {open && (
        <div className="bell-panel" role="region" aria-label="Alerts">
          <div className="bell-head">
            <strong>Alerts</strong>
            {unread > 0 && (
              <button type="button" className="btn btn-ghost btn-small" onClick={() => act(() => api("/alerts/read-all", { method: "POST" }))}>
                Mark all read
              </button>
            )}
          </div>
          {error && <div className="bell-error">{error}</div>}
          {alerts.error && !alerts.data && <div className="bell-error">{alerts.error}</div>}
          {items.length === 0 && !alerts.error && <div className="bell-empty">Nothing yet. Assignments, agency replies and SLA warnings show up here.</div>}
          <ul className="bell-list">
            {items.map((a) => (
              <li key={a.id}>
                <button type="button" className={`bell-item ${a.read ? "" : "unread"}`} onClick={() => openAlert(a)}>
                  <span className={`bell-kind ${URGENT.has(a.kind) ? "urgent" : ""}`}>{KIND_LABEL[a.kind] ?? a.kind}</span>
                  <span className="bell-ticket">
                    #{a.ticket_id} {a.ticket_title}
                  </span>
                  <span className="bell-text">{a.text}</span>
                  <span className="bell-when">{ago(a.created_at, now)}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
