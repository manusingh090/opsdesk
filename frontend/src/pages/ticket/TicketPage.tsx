import { useContext, useState } from "react";
import CaseHistoryCard from "./CaseHistoryCard";
import GroupCard from "./GroupCard";
import PlanBCard from "./PlanBCard";
import PromisesCard from "./PromisesCard";
import PlaybookCard from "./PlaybookCard";
import { SurveyForm, SurveyResult } from "../../components/Survey";
import { Translated, isForeign, languageName } from "../../components/Language";
import { Link, useOutletContext, useParams } from "react-router-dom";
import { api, useApi } from "../../api/client";
import type { TicketDetail } from "../../api/types";
import { isStaff, useAuth } from "../../app/auth";
import { useLiveReload, usePollMs } from "../../app/live";
import { TicketPresence } from "../../app/presence";
import RoutingBreakdown from "../../components/RoutingBreakdown";
import { ErrorBox, Loading, fmt, useNow } from "../../components/ui";
import CaseHeader from "./CaseHeader";
import LinkedCase from "./LinkedCase";
import Ownership from "./Ownership";
import { PresenceLine } from "./Presence";
import ReadingCard from "./ReadingCard";
import SimilarTickets from "./SimilarTickets";
import { CaseHref, type Act } from "./shared";
import Threads from "./Threads";
import Timeline from "./Timeline";
import TravelClock from "./TravelClock";
import SupplierCard from "./SupplierCard";
import { MoneyCard } from "../../components/Money";
import { EtaCard } from "../../components/Eta";

export default function TicketPage() {
  const { id } = useParams();
  return <TicketView id={Number(id)} />;
}

/** The ticket, as a full page or inside the queue's right-hand pane (``hrefFor`` keeps links in the pane). */
export function TicketView({ id, hrefFor }: { id: number; hrefFor?: (id: number) => string }) {
  const view = <TicketBody id={id} />;
  return hrefFor ? <CaseHref.Provider value={hrefFor}>{view}</CaseHref.Provider> : view;
}

function TicketBody({ id }: { id: number }) {
  const { user } = useAuth();
  const staff = isStaff(user);
  const { reloadStats, paused = [] } = useOutletContext<{ reloadStats: () => void; paused?: string[] }>();
  const ticket = useApi<TicketDetail>(`/tickets/${id}`, usePollMs());
  useLiveReload(ticket.reload, (ev) => ev.type === "ticket" && ev.ticket_id === id);
  const now = useNow(10000);
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [showRouting, setShowRouting] = useState(false);

  const caseHref = useContext(CaseHref);
  const act: Act = async (path, body, method = "POST", idempotencyKey) => {
    setBusy(true);
    setActionError(null);
    try {
      const updated = await api<TicketDetail>(`/tickets/${id}${path}`, { method, body, idempotencyKey });
      ticket.setData(updated);
      reloadStats();
      return true;
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
      return false;
    } finally {
      setBusy(false);
    }
  };

  if (ticket.loading && !ticket.data) return <Loading />;
  if (ticket.error && !ticket.data) return <ErrorBox message={ticket.error} onRetry={ticket.reload} />;
  const t = ticket.data;
  if (!t) return null;

  return (
    <TicketPresence ticketId={id} enabled={staff}>
      <div className="page ticket">
        {t.merged_into && (
          <div className="state merged-banner" role="status">
            <span>
              This ticket was merged into <Link to={caseHref(t.merged_into)}>#{t.merged_into}</Link>. Replies continue there.
            </span>
          </div>
        )}
        <CaseHeader t={t} staff={staff} busy={busy} act={act} now={now} />
        <PresenceLine />
        {actionError && <ErrorBox message={actionError} />}

        <div className="ticket-grid">
          <section className="col-main">
            {t.survey?.state === "due" && !staff && (
              <div className="card survey-card">
                <div className="card-head">
                  <h3>This ticket is resolved. How did we do?</h3>
                </div>
                <SurveyForm
                  onSubmit={async (a) => {
                    try {
                      await api(`/tickets/${t.id}/survey`, { method: "POST", body: a });
                      ticket.reload();
                      return null;
                    } catch (e) {
                      return e instanceof Error ? e.message : String(e);
                    }
                  }}
                />
              </div>
            )}
            {t.survey?.state === "answered" && (
              <div className="card">
                <SurveyResult s={t.survey} who={staff ? "Agency's rating:" : "Your rating:"} />
              </div>
            )}
            <div className="card">
              <div className="card-head">
                <h3>Request</h3>
                <span className="muted small">
                  {t.requester_name ?? "Raised by ops"} · {fmt(t.created_at)}
                </span>
              </div>
              <p className="pre">{t.description}</p>
              {staff && isForeign(t.language) && t.translation?.status === "done" && t.translation.description && (
                <Translated text={`${t.translation.title}\n\n${t.translation.description}`} from={t.language} />
              )}
              {staff && isForeign(t.language) && !t.translation && (
                <p className="muted small">
                  Written in {languageName(t.language)}. No English translation yet: machine translation needs an AI provider
                  and the Machine translation switch on.
                </p>
              )}
            </div>

            {staff && <CaseHistoryCard t={t} />}
            {staff && <GroupCard t={t} onChanged={ticket.reload} />}
            {staff && <PromisesCard t={t} onChanged={ticket.reload} now={now} />}
            {staff && <PlaybookCard t={t} onChanged={ticket.reload} now={now} />}
            {staff && <PlanBCard t={t} onChanged={ticket.reload} now={now} />}

            {staff && showRouting && (
              <div className="card">
                <div className="card-head">
                  <h3>Who should own this, and why</h3>
                  <button className="btn btn-small btn-ghost" onClick={() => setShowRouting(false)}>
                    Close
                  </button>
                </div>
                <RoutingBreakdown ticketId={t.id} version={`${t.updated_at}-${t.assignee_id}`} />
              </div>
            )}

            <Threads t={t} staff={staff} busy={busy} act={act} now={now} />

            <Timeline t={t} staff={staff} />
          </section>

          <aside className="col-side">
            {staff && <ReadingCard t={t} />}
            {!staff && <EtaCard eta={t.eta} />}
            <MoneyCard m={t.money} now={now} />
            {staff && <SupplierCard t={t} />}
            <TravelClock t={t} now={now} />
            {staff && (
              <Ownership
                t={t}
                busy={busy}
                userId={user!.id}
                act={act}
                onExplain={() => setShowRouting(true)}
                routingPaused={paused.includes("auto_route")}
              />
            )}
            <LinkedCase t={t} staff={staff} busy={busy} act={act} />
            {staff && <SimilarTickets ticketId={t.id} />}
          </aside>
        </div>
      </div>
    </TicketPresence>
  );
}
