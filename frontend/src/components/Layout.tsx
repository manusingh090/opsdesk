import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useApi } from "../api";
import { useAuth } from "../auth";
import { useLive, useLiveReload, usePollMs } from "../live";
import PageErrorBoundary from "./PageErrorBoundary";
import type { Automations, Role } from "../types";

interface NavItem {
  to: string;
  label: string;
  stat?: string;
  onlyWhenCounted?: boolean; // hidden while its count is zero
}

const NAV: Record<Role, NavItem[]> = {
  requester: [
    { to: "/queue/all", label: "Our tickets", stat: "open" },
    { to: "/new", label: "New ticket" },
    { to: "/export", label: "Export our tickets" },
  ],
  agent: [
    { to: "/queue/mine", label: "My queue", stat: "mine" },
    { to: "/queue/triage", label: "Triage", stat: "triage" },
    { to: "/queue/at_risk", label: "SLA at risk", stat: "at_risk" },
    { to: "/inbox", label: "Inbox", stat: "inbox", onlyWhenCounted: true },
    { to: "/new", label: "New ticket" },
  ],
  em: [
    { to: "/queue/escalations", label: "Escalation queue", stat: "escalations" },
    { to: "/queue/at_risk", label: "SLA at risk", stat: "at_risk" },
    { to: "/queue/open", label: "All open", stat: "open" },
    { to: "/inbox", label: "Inbox", stat: "inbox" },
    { to: "/insights", label: "Insights" },
    { to: "/pilot", label: "Pilot gate" },
    { to: "/export", label: "Data export" },
    { to: "/routing", label: "Routing" },
    { to: "/automations", label: "Automations" },
    { to: "/agents", label: "Team" },
  ],
  lead: [
    { to: "/queue/open", label: "All open", stat: "open" },
    { to: "/queue/triage", label: "Triage", stat: "triage" },
    { to: "/queue/at_risk", label: "SLA at risk", stat: "at_risk" },
    { to: "/queue/escalations", label: "Escalations", stat: "escalations" },
    { to: "/queue/all", label: "All tickets", stat: "all" },
    { to: "/inbox", label: "Inbox", stat: "inbox" },
    { to: "/insights", label: "Insights" },
    { to: "/pilot", label: "Pilot gate" },
    { to: "/export", label: "Data export" },
    { to: "/routing", label: "Routing" },
    { to: "/automations", label: "Automations" },
    { to: "/agents", label: "Team" },
  ],
};

const ROLE_LABEL: Record<Role, string> = {
  requester: "Agency",
  agent: "Ops agent",
  em: "Escalation Manager",
  lead: "Ops lead",
};

export default function Layout() {
  const { user, logout } = useAuth();
  const location = useLocation();
  const stats = useApi<Record<string, number>>("/stats", usePollMs());
  const { connected } = useLive();
  useLiveReload(stats.reload, (ev) => ev.type === "ticket" || ev.type === "inbox");
  const staff = !!user && user.role !== "requester";
  const autos = useApi<Automations>(staff ? "/automations" : null, 120_000);
  useLiveReload(autos.reload, (ev) => ev.type === "automations");
  const paused = (autos.data?.automations ?? []).filter((a) => !a.enabled);
  if (!user) return null;

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          Ops<span>Desk</span>
        </div>
        <nav>
          {NAV[user.role]
            .filter((item) => !item.onlyWhenCounted || (item.stat && stats.data?.[item.stat]) || location.pathname === item.to)
            .map((item) => (
            <NavLink key={item.to} to={item.to} className={({ isActive }) => (isActive ? "nav active" : "nav")}>
              <span>{item.label}</span>
              {item.stat && stats.data && (
                <span className={`count ${item.stat === "at_risk" && stats.data.at_risk ? "count-warn" : ""}`}>
                  {stats.data[item.stat]}
                </span>
              )}
            </NavLink>
          ))}
        </nav>
        {paused.length > 0 && (
          <NavLink to="/automations" className="paused-note" title="An ops lead paused these automations">
            <span aria-hidden>❚❚</span> Paused: {paused.map((a) => a.name).join(", ")}
          </NavLink>
        )}
        <div className={`live-status ${connected ? "on" : ""}`} title={connected ? "Changes appear as they happen" : "Reconnecting; refreshing every 15 seconds meanwhile"}>
          <span className="live-dot" aria-hidden /> {connected ? "Live" : "Reconnecting…"}
        </div>
        <div className="whoami">
          <div className="who-name">{user.name}</div>
          <div className="who-role">
            {ROLE_LABEL[user.role]}
            {user.agency_name ? ` · ${user.agency_name}` : ""}
          </div>
          <button className="btn btn-ghost btn-small" onClick={logout}>
            Sign out
          </button>
        </div>
      </aside>
      <main className="main">
        <PageErrorBoundary key={location.pathname}>
          <Outlet context={{ reloadStats: stats.reload, paused: paused.map((a) => a.key) }} />
        </PageErrorBoundary>
      </main>
    </div>
  );
}
