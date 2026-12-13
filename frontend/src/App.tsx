import BriefingPage from "./pages/BriefingPage";
import FocusPage from "./pages/FocusPage";
import BoardPage from "./pages/BoardPage";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { AuthProvider, useAuth } from "./app/auth";
import { LiveProvider } from "./app/live";
import Layout from "./components/Layout";
import { Loading } from "./components/ui";
import AgentsPage from "./pages/AgentsPage";
import AccountsPage from "./pages/AccountsPage";
import DeveloperPage from "./pages/DeveloperPage";
import DisruptionsPage from "./pages/DisruptionsPage";
import PublicTrackPage from "./pages/PublicTrackPage";
import SupplierPortalPage from "./pages/SupplierPortalPage";
import TrackPage from "./pages/TrackPage";
import SuppliersPage from "./pages/SuppliersPage";
import BookingFeedPage from "./pages/BookingFeedPage";
import AutomationsPage from "./pages/AutomationsPage";
import InboxPage from "./pages/InboxPage";
import TemplatesPage from "./pages/TemplatesPage";
import ExportPage from "./pages/ExportPage";
import InsightsPage from "./pages/InsightsPage";
import LoginPage from "./pages/LoginPage";
import NewTicketPage from "./pages/NewTicketPage";
import PilotPage from "./pages/PilotPage";
import QueuePage from "./pages/QueuePage";
import RoutingPage from "./pages/RoutingPage";
import TicketPage from "./pages/ticket/TicketPage";
import type { Role } from "./api/types";

const HOME: Record<Role, string> = {
  requester: "/queue/all",
  agent: "/queue/mine",
  em: "/queue/escalations",
  lead: "/queue/open",
};

function AppRoutes() {
  const { user, ready } = useAuth();
  const location = useLocation();
  if (location.pathname.startsWith("/t/") || location.pathname.startsWith("/s/")) {
    // Magic links: a traveller's status page, or a supplier answering TBO. No sign-in.
    return (
      <Routes>
        <Route path="/t/:token" element={<PublicTrackPage />} />
        <Route path="/s/:token" element={<SupplierPortalPage />} />
      </Routes>
    );
  }
  if (!ready) return <Loading label="Starting OpsDesk…" />;
  if (!user) {
    return (
      <Routes>
        <Route path="*" element={<LoginPage />} />
      </Routes>
    );
  }
  return (
    <Routes>
      <Route element={<Layout home={HOME[user.role]} />}>
        <Route path="/" element={<Navigate to={HOME[user.role]} replace />} />
        <Route path="/queue/:view" element={<QueuePage />} />
        <Route path="/board" element={<BoardPage />} />
        <Route path="/focus" element={<FocusPage />} />
        <Route path="/briefing" element={<BriefingPage />} />
        <Route path="/tickets/:id" element={<TicketPage />} />
        <Route path="/new" element={<NewTicketPage />} />
        <Route path="/agents" element={<AgentsPage />} />
        <Route path="/insights" element={<InsightsPage />} />
        <Route path="/export" element={<ExportPage />} />
        <Route path="/routing" element={<RoutingPage />} />
        <Route path="/pilot" element={<PilotPage />} />
        <Route path="/automations" element={<AutomationsPage />} />
        <Route path="/booking-feed" element={<BookingFeedPage />} />
        <Route path="/suppliers" element={<SuppliersPage />} />
        <Route path="/disruptions" element={<DisruptionsPage />} />
        <Route path="/track" element={<TrackPage />} />
        <Route path="/accounts" element={<AccountsPage />} />
        <Route path="/developers" element={<DeveloperPage />} />
        <Route path="/inbox" element={<InboxPage />} />
        <Route path="/templates" element={<TemplatesPage />} />
        <Route path="*" element={<Navigate to={HOME[user.role]} replace />} />
      </Route>
    </Routes>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <LiveProvider>
        <BrowserRouter>
          <AppRoutes />
        </BrowserRouter>
      </LiveProvider>
    </AuthProvider>
  );
}
