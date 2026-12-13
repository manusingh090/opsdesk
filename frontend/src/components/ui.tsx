import { useEffect, useState, type ReactNode } from "react";
import type { Sla } from "../api/types";

export function useNow(intervalMs = 15000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = window.setInterval(() => setNow(Date.now()), intervalMs);
    return () => window.clearInterval(id);
  }, [intervalMs]);
  return now;
}

export function Loading({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="state">
      <span className="spinner" aria-hidden /> {label}
    </div>
  );
}

export function ErrorBox({ message, onRetry }: { message: string; onRetry?: () => void }) {
  return (
    <div className="state state-error" role="alert">
      <strong>Something went wrong.</strong> {message}
      {onRetry && (
        <button className="btn btn-small" onClick={onRetry}>
          Retry
        </button>
      )}
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="state state-empty">
      <strong>{title}</strong>
      {children && <div className="muted">{children}</div>}
    </div>
  );
}

export function Pill({ kind, children }: { kind: string; children: ReactNode }) {
  return <span className={`pill pill-${kind}`}>{children}</span>;
}

export function PriorityPill({ p }: { p: string }) {
  return <Pill kind={p.toLowerCase()}>{p}</Pill>;
}

const STATUS_LABEL: Record<string, string> = {
  new: "New",
  open: "Open",
  pending: "Pending",
  escalated: "Escalated",
  resolved: "Resolved",
  closed: "Closed",
};

export function StatusPill({ s }: { s: string }) {
  return <Pill kind={`status-${s}`}>{STATUS_LABEL[s] ?? s}</Pill>;
}

export function duration(seconds: number): string {
  const s = Math.abs(Math.round(seconds));
  const d = Math.floor(s / 86400);
  const h = Math.floor((s % 86400) / 3600);
  const m = Math.floor((s % 3600) / 60);
  if (d > 0) return `${d}d ${h}h`;
  if (h > 0) return `${h}h ${String(m).padStart(2, "0")}m`;
  return `${m}m`;
}

/** Live SLA state, recomputed client-side with the server's rules so countdowns stay current. */
export function liveSla(sla: Sla, createdAt: string, status: string, now: number) {
  if (!sla.due_at || sla.state === "none") return { state: "none", text: "No SLA" };
  if (status === "resolved" || status === "closed") {
    return { state: sla.state, text: sla.state === "met" ? "SLA met" : "SLA missed" };
  }
  if (sla.state === "paused") {
    // Waiting on the agency: the clock is stopped, so show what will be left when it restarts.
    return { state: "paused", text: `Paused · ${duration(sla.remaining_seconds ?? 0)} left` };
  }
  const due = Date.parse(sla.due_at);
  const created = Date.parse(createdAt);
  const remaining = (due - now) / 1000;
  const elapsed = due > created ? (now - created) / (due - created) : 1;
  if (remaining <= 0) return { state: "breached", text: `Breached ${duration(remaining)} ago` };
  const state = remaining < 7200 || elapsed >= 0.7 ? "at_risk" : "on_track";
  return { state, text: `${duration(remaining)} left` };
}

export function SlaBadge({ sla, createdAt, status, now }: { sla: Sla; createdAt: string; status: string; now: number }) {
  const live = liveSla(sla, createdAt, status, now);
  const label = { on_track: "", at_risk: " · at risk", breached: "", met: "", missed: "", none: "" }[live.state] ?? "";
  return (
    <span
      className={`sla sla-${live.state}`}
      title={live.state === "paused" ? `Waiting for the agency: the SLA is paused (${sla.basis ?? ""})` : sla.basis ?? undefined}
    >
      {live.text}
      {label}
    </span>
  );
}

export function fmt(ts: string | null | undefined, opts: Intl.DateTimeFormatOptions = {}): string {
  if (!ts) return "—";
  return new Date(ts).toLocaleString(undefined, {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    ...opts,
  });
}

export function ago(ts: string, now: number): string {
  const s = (now - Date.parse(ts)) / 1000;
  return s < 60 ? "just now" : `${duration(s)} ago`;
}

export const initials = (name: string) =>
  name
    .split(/\s+/)
    .map((w) => w[0])
    .join("")
    .slice(0, 2)
    .toUpperCase();
