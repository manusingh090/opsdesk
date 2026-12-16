import { Suspense, useEffect, useRef, useState, type FormEvent } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { useApi } from "../api/client";
import { useAuth } from "../app/auth";
import { useLive, useLiveReload, usePollMs } from "../app/live";
import { ShortcutProvider, keyLabel, useOpenShortcutHelp, useShortcuts } from "../app/shortcuts";
import AlertBell from "./AlertBell";
import PageErrorBoundary from "./PageErrorBoundary";
import { Loading, initials } from "./ui";
import { BrandMark, Icon, type IconName } from "./icons";
import type { Automations, Meta, Role } from "../api/types";

interface NavItem {
  to: string;
  label: string;
  icon: IconName;
  stat?: string;
  onlyWhenCounted?: boolean; // hidden while its count is zero
  section: "queues" | "today" | "workspace" | "admin";
  demoOnly?: boolean; // shown only when the server runs in demo mode
}

const NAV: Record<Role, NavItem[]> = {
  requester: [
    { to: "/queue/all", label: "Our tickets", icon: "list", stat: "open", section: "queues" },
    { to: "/track", label: "Track a booking", icon: "search", section: "queues" },
    { to: "/export", label: "Export our tickets", icon: "download", section: "workspace" },
    { to: "/developers", label: "Developers", icon: "branch", section: "workspace" },
  ],
  agent: [
    { to: "/queue/mine", label: "My queue", icon: "user", stat: "mine", section: "queues" },
    { to: "/focus", label: "Focus mode", icon: "zap", section: "queues" },
    { to: "/handover", label: "Shift handover", icon: "transfer", section: "today" },
    { to: "/promises", label: "Promises", icon: "timer", section: "today" },
    { to: "/queue/triage", label: "Triage", icon: "inbox", stat: "triage", section: "queues" },
    { to: "/queue/at_risk", label: "SLA at risk", icon: "clock", stat: "at_risk", section: "queues" },
    { to: "/board", label: "Urgency board", icon: "gauge", section: "queues" },
    { to: "/disruptions", label: "Disruptions", icon: "alert", section: "today" },
    { to: "/arrivals", label: "Arrival radar", icon: "hotel", section: "today" },
    { to: "/inbox", label: "Inbox", icon: "mail", stat: "inbox", onlyWhenCounted: true, section: "queues" },
    { to: "/suppliers", label: "Suppliers", icon: "building", section: "workspace" },
    { to: "/track", label: "Booking tracker", icon: "search", section: "workspace" },
    { to: "/playbooks", label: "Playbooks", icon: "check", section: "workspace" },
  ],
  em: [
    { to: "/briefing", label: "Briefing", icon: "bell", section: "today" },
    { to: "/handover", label: "Shift handover", icon: "transfer", section: "today" },
    { to: "/promises", label: "Promises", icon: "timer", section: "today" },
    { to: "/queue/escalations", label: "Escalations", icon: "alert", stat: "escalations", section: "queues" },
    { to: "/queue/at_risk", label: "SLA at risk", icon: "clock", stat: "at_risk", section: "queues" },
    { to: "/queue/open", label: "All open", icon: "list", stat: "open", section: "queues" },
    { to: "/board", label: "Urgency board", icon: "gauge", section: "queues" },
    { to: "/disruptions", label: "Disruptions", icon: "alert", section: "today" },
    { to: "/arrivals", label: "Arrival radar", icon: "hotel", section: "today" },
    { to: "/inbox", label: "Inbox", icon: "mail", stat: "inbox", section: "queues" },
    { to: "/insights", label: "Insights", icon: "chart", section: "workspace" },
    { to: "/pilot", label: "Pilot gate", icon: "gauge", section: "workspace" },
    { to: "/accounts", label: "Accounts", icon: "building", section: "workspace" },
    { to: "/satisfaction", label: "Satisfaction", icon: "chart", section: "workspace" },
    { to: "/suppliers", label: "Suppliers", icon: "building", section: "workspace" },
    { to: "/track", label: "Booking tracker", icon: "search", section: "workspace" },
    { to: "/export", label: "Data export", icon: "download", section: "admin" },
    { to: "/routing", label: "Routing", icon: "branch", section: "admin" },
    { to: "/calendar", label: "SLA calendar", icon: "clock", section: "admin" },
    { to: "/automations", label: "Automations", icon: "zap", section: "admin" },
    { to: "/booking-feed", label: "Booking feed (demo)", icon: "list", section: "admin", demoOnly: true },
    { to: "/templates", label: "Templates", icon: "template", section: "admin" },
    { to: "/playbooks", label: "Playbooks", icon: "check", section: "admin" },
    { to: "/agents", label: "Team", icon: "users", section: "admin" },
  ],
  lead: [
    { to: "/briefing", label: "Briefing", icon: "bell", section: "today" },
    { to: "/handover", label: "Shift handover", icon: "transfer", section: "today" },
    { to: "/promises", label: "Promises", icon: "timer", section: "today" },
    { to: "/queue/open", label: "All open", icon: "list", stat: "open", section: "queues" },
    { to: "/queue/triage", label: "Triage", icon: "inbox", stat: "triage", section: "queues" },
    { to: "/queue/at_risk", label: "SLA at risk", icon: "clock", stat: "at_risk", section: "queues" },
    { to: "/queue/escalations", label: "Escalations", icon: "alert", stat: "escalations", section: "queues" },
    { to: "/board", label: "Urgency board", icon: "gauge", section: "queues" },
    { to: "/disruptions", label: "Disruptions", icon: "alert", section: "today" },
    { to: "/arrivals", label: "Arrival radar", icon: "hotel", section: "today" },
    { to: "/inbox", label: "Inbox", icon: "mail", stat: "inbox", section: "queues" },
    { to: "/insights", label: "Insights", icon: "chart", section: "workspace" },
    { to: "/pilot", label: "Pilot gate", icon: "gauge", section: "workspace" },
    { to: "/accounts", label: "Accounts", icon: "building", section: "workspace" },
    { to: "/satisfaction", label: "Satisfaction", icon: "chart", section: "workspace" },
    { to: "/suppliers", label: "Suppliers", icon: "building", section: "workspace" },
    { to: "/track", label: "Booking tracker", icon: "search", section: "workspace" },
    { to: "/export", label: "Data export", icon: "download", section: "admin" },
    { to: "/routing", label: "Routing", icon: "branch", section: "admin" },
    { to: "/calendar", label: "SLA calendar", icon: "clock", section: "admin" },
    { to: "/automations", label: "Automations", icon: "zap", section: "admin" },
    { to: "/booking-feed", label: "Booking feed (demo)", icon: "list", section: "admin", demoOnly: true },
    { to: "/templates", label: "Templates", icon: "template", section: "admin" },
    { to: "/playbooks", label: "Playbooks", icon: "check", section: "admin" },
    { to: "/agents", label: "Team", icon: "users", section: "admin" },
  ],
};

const SECTION_LABEL = { queues: "Queues", today: "Today", workspace: "Workspace", admin: "Admin" } as const;
const WARN_STATS = new Set(["at_risk", "escalations"]);

const ROLE_LABEL: Record<Role, string> = {
  requester: "Agency",
  agent: "Ops agent",
  em: "Escalation Manager",
  lead: "Ops lead",
};

const QUEUE_TITLES: Record<string, string> = {
  mine: "My queue",
  triage: "Triage",
  at_risk: "SLA at risk",
  open: "All open",
  escalations: "Escalation queue",
  all: "All tickets",
};

function pageTitle(path: string, role: Role, agency: string | null): string {
  const queue = path.match(/^\/queue\/([a-z_]+)/);
  if (queue) return role === "requester" ? `${agency ?? "Our"} tickets` : QUEUE_TITLES[queue[1]] ?? "Queue";
  const ticket = path.match(/^\/tickets\/(\d+)/);
  if (ticket) return `Case #${ticket[1]}`;
  if (path.startsWith("/export")) return role === "requester" ? "Export our tickets" : "Data export";
  const fixed: Record<string, string> = {
    "/new": "New ticket",
    "/board": "Urgency board",
    "/briefing": "Briefing",
    "/focus": "Focus mode",
    "/inbox": "Inbox",
    "/insights": "Insights",
    "/pilot": "Pilot gate",
    "/disruptions": "Disruptions",
    "/track": role === "requester" ? "Track a booking" : "Booking tracker",
    "/accounts": "Accounts",
    "/developers": "Developers",
    "/satisfaction": "Satisfaction",
    "/calendar": "SLA calendar",
    "/handover": "Shift handover",
    "/playbooks": "Playbooks",
    "/promises": "Promises",
    "/arrivals": "Arrival radar",
    "/suppliers": "Suppliers and hotels",
    "/routing": "Routing",
    "/automations": "Automations",
    "/booking-feed": "Booking feed",
    "/templates": "Reply templates",
    "/agents": "Team",
  };
  return fixed[path] ?? "OpsDesk";
}


/** Opens a case by its number. Cmd+K (Ctrl+K) puts the cursor here from anywhere. */
function JumpToCase() {
  const navigate = useNavigate();
  const ref = useRef<HTMLInputElement>(null);
  const [value, setValue] = useState("");
  useShortcuts("Anywhere", [{ keys: ["mod+k"], label: "Jump to a case by number", run: () => ref.current?.focus() }]);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const id = value.trim().replace(/^#/, "");
    if (!/^\d{1,9}$/.test(id)) return;
    setValue("");
    ref.current?.blur();
    navigate(`/tickets/${id}`);
  };
  return (
    <form className="jump" onSubmit={submit} role="search">
      <Icon name="search" size={14} />
      <input
        ref={ref}
        value={value}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => e.key === "Escape" && e.currentTarget.blur()}
        placeholder="Jump to case #"
        inputMode="numeric"
        aria-label="Jump to case by ticket number"
      />
      <kbd>{keyLabel("mod+k")}</kbd>
    </form>
  );
}

/** Searches the queue on screen (title or TBOH). Off a queue page it searches your home queue. */
function TopSearch({ home }: { home: string }) {
  const location = useLocation();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const onQueue = location.pathname.startsWith("/queue/");
  const urlQ = onQueue ? params.get("q") ?? "" : "";
  const [value, setValue] = useState(urlQ);
  const ref = useRef<HTMLInputElement>(null);
  useShortcuts("Anywhere", [{ keys: ["/"], label: "Search tickets", run: () => ref.current?.focus() }]);
  useEffect(() => setValue(urlQ), [urlQ]);

  useEffect(() => {
    if (!onQueue || value.trim() === urlQ) return;
    const id = window.setTimeout(() => {
      const next = new URLSearchParams(params);
      if (value.trim()) next.set("q", value.trim());
      else next.delete("q");
      next.delete("t");
      setParams(next, { replace: true });
    }, 300);
    return () => window.clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);

  return (
    <form
      className="top-search"
      role="search"
      onSubmit={(e) => {
        e.preventDefault();
        if (!onQueue && value.trim()) navigate(`${home}?q=${encodeURIComponent(value.trim())}`);
      }}
    >
      <Icon name="search" size={14} />
      <input
        ref={ref}
        value={value}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => e.key === "Escape" && e.currentTarget.blur()}
        placeholder="Search title or TBOH"
        aria-label="Search tickets"
      />
    </form>
  );
}

export default function Layout({ home }: { home: string }) {
  return (
    <ShortcutProvider>
      <AppShell home={home} />
    </ShortcutProvider>
  );
}

function AppShell({ home }: { home: string }) {
  const { user, logout } = useAuth();
  const openHelp = useOpenShortcutHelp();
  const location = useLocation();
  const stats = useApi<Record<string, number>>("/stats", usePollMs());
  const { connected } = useLive();
  // Phones: the sidebar is a slide-over menu, closed again on every page change.
  const [navOpen, setNavOpen] = useState(false);
  useEffect(() => setNavOpen(false), [location.pathname]);
  useLiveReload(stats.reload, (ev) => ev.type === "ticket" || ev.type === "inbox");
  const staff = !!user && user.role !== "requester";
  const autos = useApi<Automations>(staff ? "/automations" : null, 120_000);
  const meta = useApi<Meta>("/meta");
  useLiveReload(autos.reload, (ev) => ev.type === "automations");
  const paused = (autos.data?.automations ?? []).filter((a) => !a.enabled);
  if (!user) return null;

  const visible = NAV[user.role].filter(
    (item) => (!item.demoOnly || !!meta.data?.demo_mode) && (!item.onlyWhenCounted || (item.stat && stats.data?.[item.stat]) || location.pathname === item.to),
  );
  const section = (key: NavItem["section"]) => visible.filter((item) => item.section === key);
  const admin = section("admin");
  const adminActive = admin.some((item) => location.pathname.startsWith(item.to));
  const link = (item: NavItem) => {
    const n = item.stat ? stats.data?.[item.stat] : undefined;
    return (
      <NavLink key={item.to} to={item.to} className={({ isActive }) => (isActive ? "nav active" : "nav")}>
        <span className="nav-label">
          <Icon name={item.icon} />
          {item.label}
        </span>
        {n !== undefined && <span className={`count ${WARN_STATS.has(item.stat!) && n ? "count-warn" : ""}`}>{n}</span>}
      </NavLink>
    );
  };

  return (
    <div className={`shell${navOpen ? " nav-open" : ""}`}>
      {navOpen && <div className="nav-backdrop" onClick={() => setNavOpen(false)} aria-hidden />}
      <aside className="sidebar" id="app-nav">
        <div className="brand">
          <BrandMark />
          <div>
            <div className="brand-name">OpsDesk</div>
            <div className="brand-sub">TBO Travel Desk</div>
          </div>
        </div>
        {staff && <JumpToCase />}
        <nav>
          {(["queues", "today", "workspace"] as const).map(
            (key) =>
              section(key).length > 0 && (
                <div className="nav-section" key={key}>
                  <div className="nav-heading">{SECTION_LABEL[key]}</div>
                  {section(key).map(link)}
                </div>
              ),
          )}
          {admin.length > 0 && (
            <details className="nav-section nav-group" open={adminActive}>
              <summary className="nav-heading">{SECTION_LABEL.admin}</summary>
              {admin.map(link)}
            </details>
          )}
        </nav>
        {paused.length > 0 && (
          <NavLink to="/automations" className="paused-note" title="An ops lead paused these automations">
            <span aria-hidden>❚❚</span> Paused: {paused.map((a) => a.name).join(", ")}
          </NavLink>
        )}
        <div className="whoami">
          <span className="avatar" aria-hidden>
            {initials(user.name)}
          </span>
          <div className="who-text">
            <div className="who-name">{user.name}</div>
            <div className="who-role">
              {ROLE_LABEL[user.role]}
              {user.agency_name ? ` · ${user.agency_name}` : ""}
            </div>
          </div>
          <button className="btn btn-ghost btn-small" onClick={logout}>
            Sign out
          </button>
        </div>
      </aside>
      <div className="main-col">
        <header className="topbar">
          <button
            type="button"
            className="btn btn-ghost btn-small menu-btn"
            aria-label="Menu"
            aria-controls="app-nav"
            aria-expanded={navOpen}
            onClick={() => setNavOpen((o) => !o)}
          >
            <Icon name="list" size={18} />
          </button>
          <h1 className="topbar-title">{pageTitle(location.pathname, user.role, user.agency_name)}</h1>
          <div className="topbar-actions">
            <span
              className={`live-status ${connected ? "on" : ""}`}
              title={connected ? "Changes appear as they happen" : "Reconnecting; refreshing every 15 seconds meanwhile"}
            >
              <span className="live-dot" aria-hidden /> {connected ? "Live" : "Reconnecting…"}
            </span>
            <TopSearch home={home} />
            {staff && <AlertBell />}
            <button type="button" className="btn btn-ghost btn-small shortcut-hint" onClick={openHelp} title="Keyboard shortcuts" aria-label="Keyboard shortcuts">
              <kbd>?</kbd>
            </button>
            <Link to="/new" className="btn btn-primary btn-small">
              <Icon name="plus" size={14} /> <span className="hide-narrow">New ticket</span>
            </Link>
          </div>
        </header>
        <main className="main">
          <PageErrorBoundary key={location.pathname}>
            <Suspense fallback={<Loading label="Loading…" />}>
              <Outlet context={{ reloadStats: stats.reload, paused: paused.map((a) => a.key) }} />
            </Suspense>
          </PageErrorBoundary>
        </main>
      </div>
    </div>
  );
}
