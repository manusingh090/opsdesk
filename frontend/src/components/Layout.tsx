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
  admin?: boolean; // setup and reporting pages, folded under "Admin"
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
    { to: "/insights", label: "Insights", admin: true },
    { to: "/pilot", label: "Pilot gate", admin: true },
    { to: "/export", label: "Data export", admin: true },
    { to: "/routing", label: "Routing", admin: true },
    { to: "/automations", label: "Automations", admin: true },
    { to: "/agents", label: "Team", admin: true },
  ],
  lead: [
    { to: "/queue/open", label: "All open", stat: "open" },
    { to: "/queue/triage", label: "Triage", stat: "triage" },
    { to: "/queue/at_risk", label: "SLA at risk", stat: "at_risk" },
    { to: "/queue/escalations", label: "Escalations", stat: "escalations" },
    { to: "/inbox", label: "Inbox", stat: "inbox" },
    { to: "/insights", label: "Insights", admin: true },
    { to: "/pilot", label: "Pilot gate", admin: true },
    { to: "/export", label: "Data export", admin: true },
    { to: "/routing", label: "Routing", admin: true },
    { to: "/automations", label: "Automations", admin: true },
    { to: "/agents", label: "Team", admin: true },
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

  const visible = NAV[user.role].filter(
    (item) => !item.onlyWhenCounted || (item.stat && stats.data?.[item.stat]) || location.pathname === item.to,
  );
  const main = visible.filter((item) => !item.admin);
  const admin = visible.filter((item) => item.admin);
  const adminActive = admin.some((item) => location.pathname.startsWith(item.to));
  const link = (item: NavItem) => (
    <NavLink key={item.to} to={item.to} className={({ isActive }) => (isActive ? "nav active" : "nav")}>
      <span>{item.label}</span>
      {item.stat && stats.data && (
        <span className={`count ${item.stat === "at_risk" && stats.data.at_risk ? "count-warn" : ""}`}>
          {stats.data[item.stat]}
        </span>
      )}
    </NavLink>
  );

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          Ops<span>Desk</span>
        </div>
        <nav>
          {main.map(link)}
          {admin.length > 0 && (
            <details className="nav-group" open={adminActive}>
              <summary className="nav">Admin</summary>
              {admin.map(link)}
            </details>
          )}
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
