import { lazy, Suspense } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { AuthProvider, useAuth } from "./app/auth";
import { LiveProvider } from "./app/live";
import Layout from "./components/Layout";
import { Loading } from "./components/ui";
import LoginPage from "./pages/LoginPage";
import type { Role } from "./api/types";

// Pages load on demand: a sign-in or a public link downloads only what it shows.
const BriefingPage = lazy(() => import("./pages/BriefingPage"));
const FocusPage = lazy(() => import("./pages/FocusPage"));
const BoardPage = lazy(() => import("./pages/BoardPage"));
const AgentsPage = lazy(() => import("./pages/AgentsPage"));
const AccountsPage = lazy(() => import("./pages/AccountsPage"));
const ArrivalsPage = lazy(() => import("./pages/ArrivalsPage"));
const ReconfirmPage = lazy(() => import("./pages/ReconfirmPage"));
const PromisesPage = lazy(() => import("./pages/PromisesPage"));
const PlaybooksPage = lazy(() => import("./pages/PlaybooksPage"));
const HandoverPage = lazy(() => import("./pages/HandoverPage"));
const CalendarPage = lazy(() => import("./pages/CalendarPage"));
const DeveloperPage = lazy(() => import("./pages/DeveloperPage"));
const DisruptionsPage = lazy(() => import("./pages/DisruptionsPage"));
const PublicTrackPage = lazy(() => import("./pages/PublicTrackPage"));
const SupplierPortalPage = lazy(() => import("./pages/SupplierPortalPage"));
const PublicSurveyPage = lazy(() => import("./pages/PublicSurveyPage"));
const SatisfactionPage = lazy(() => import("./pages/SatisfactionPage"));
const TrackPage = lazy(() => import("./pages/TrackPage"));
const SuppliersPage = lazy(() => import("./pages/SuppliersPage"));
const BookingFeedPage = lazy(() => import("./pages/BookingFeedPage"));
const AutomationsPage = lazy(() => import("./pages/AutomationsPage"));
const InboxPage = lazy(() => import("./pages/InboxPage"));
const TemplatesPage = lazy(() => import("./pages/TemplatesPage"));
const ExportPage = lazy(() => import("./pages/ExportPage"));
const InsightsPage = lazy(() => import("./pages/InsightsPage"));
const NewTicketPage = lazy(() => import("./pages/NewTicketPage"));
const PilotPage = lazy(() => import("./pages/PilotPage"));
const QueuePage = lazy(() => import("./pages/QueuePage"));
const RoutingPage = lazy(() => import("./pages/RoutingPage"));
const TicketPage = lazy(() => import("./pages/ticket/TicketPage"));

const HOME: Record<Role, string> = {
  requester: "/queue/all",
  agent: "/queue/mine",
  em: "/queue/escalations",
  lead: "/queue/open",
};

function AppRoutes() {
  const { user, ready } = useAuth();
  const location = useLocation();
  if (["/t/", "/s/", "/r/", "/c/"].some((p) => location.pathname.startsWith(p))) {
    // Magic links: a traveller's status page, or a supplier answering TBO. No sign-in.
    return (
      <Suspense fallback={<Loading label="Loading…" />}>
        <Routes>
          <Route path="/t/:token" element={<PublicTrackPage />} />
          <Route path="/s/:token" element={<SupplierPortalPage />} />
          <Route path="/r/:token" element={<PublicSurveyPage />} />
          <Route path="/c/:token" element={<ReconfirmPage />} />
        </Routes>
      </Suspense>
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
        <Route path="/satisfaction" element={<SatisfactionPage />} />
        <Route path="/calendar" element={<CalendarPage />} />
        <Route path="/handover" element={<HandoverPage />} />
        <Route path="/playbooks" element={<PlaybooksPage />} />
        <Route path="/promises" element={<PromisesPage />} />
        <Route path="/arrivals" element={<ArrivalsPage />} />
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
