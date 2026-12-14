import { useState } from "react";
import { api, useApi } from "../api/client";
import { AgencyHealthCard } from "../components/AgencyHealth";
import { useAuth } from "../app/auth";
import { useLiveReload } from "../app/live";
import { formatMoney } from "../components/Money";
import { TierBadge, TIER_LABEL, hours } from "../components/Tier";
import { ErrorBox, Loading } from "../components/ui";

interface TierRow {
  key: string;
  label: string;
  factor: number;
  promise: string;
  targets: Record<string, number>;
  agencies: number;
  sla_met_rate: number | null;
}

interface Account {
  id: number;
  name: string;
  city: string;
  region: string;
  tier: string;
  tier_label: string;
  targets: Record<string, number>;
  tickets: number;
  sla_met_rate: number | null;
  open: number;
  at_risk: number;
  breached: number;
  open_value_inr: number;
}

interface Overview {
  days: number;
  tiers: TierRow[];
  accounts: Account[];
}

const pct = (r: number | null) => (r == null ? "—" : `${Math.round(r * 100)}%`);
const PRIORITIES = ["P1", "P2", "P3", "P4"];

export default function AccountsPage() {
  const { user } = useAuth();
  const canEdit = user?.role === "lead";
  const [days, setDays] = useState(30);
  const data = useApi<Overview>(`/accounts?days=${days}`, 60_000);
  useLiveReload(data.reload, (ev) => ev.type === "ticket");
  const [note, setNote] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const move = async (a: Account, tier: string) => {
    if (tier === a.tier) return;
    if (!window.confirm(`Move ${a.name} from ${a.tier_label} to ${TIER_LABEL[tier]}? Its open tickets get the new SLA now.`)) return;
    setError(null);
    try {
      const r = await api<{ tickets_updated: number }>(`/accounts/${a.id}`, { method: "PATCH", body: { tier } });
      setNote(`${a.name} is now ${TIER_LABEL[tier]}. ${r.tickets_updated} open ticket(s) got a new deadline.`);
      data.reload();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Accounts</h1>
          <p className="muted">
            Each agency's tier sets the SLA it is promised: the priority targets are scaled by tier, and the travel clock
            (check-in and last cancellation date) still caps every deadline. Queues sort by the SLA, so bigger accounts
            surface sooner.
          </p>
        </div>
        <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
          {[30, 90].map((d) => (
            <option key={d} value={d}>
              Last {d} days
            </option>
          ))}
        </select>
      </header>
      {error && <ErrorBox message={error} />}
      {note && <div className="state">{note}</div>}
      {data.loading && !data.data && <Loading />}
      {data.error && <ErrorBox message={data.error} onRetry={data.reload} />}
      {(user?.role === "lead" || user?.role === "em") && <AgencyHealthCard />}
      {data.data && (
        <>
          <div className="tier-cards">
            {data.data.tiers.map((t) => (
              <div key={t.key} className={`card tier-card tier-card-${t.key}`}>
                <div className="tier-card-head">
                  <TierBadge tier={t.key} />
                  <span className="muted small">
                    {t.agencies} {t.agencies === 1 ? "agency" : "agencies"}
                  </span>
                </div>
                <div className="small">{t.promise}</div>
                <div className="tier-targets">
                  {PRIORITIES.map((p) => (
                    <span key={p}>
                      <strong>{p}</strong> {hours(t.targets[p])}
                    </span>
                  ))}
                </div>
                <div className="small">
                  SLA met, last {data.data!.days} days: <strong>{pct(t.sla_met_rate)}</strong>
                </div>
              </div>
            ))}
          </div>

          <div className="card table-card">
            <table className="queue">
              <thead>
                <tr>
                  <th>Agency</th>
                  <th>Tier</th>
                  <th>Targets (P1 / P2 / P3 / P4)</th>
                  <th className="num">Tickets</th>
                  <th className="num">SLA met</th>
                  <th className="num">Open</th>
                  <th className="num">At risk / breached</th>
                  <th className="num">Open booking value</th>
                </tr>
              </thead>
              <tbody>
                {data.data.accounts.map((a) => (
                  <tr key={a.id}>
                    <td>
                      <strong>{a.name}</strong>
                      <div className="muted small">
                        {a.city} · {a.region}
                      </div>
                    </td>
                    <td>
                      {canEdit ? (
                        <select value={a.tier} onChange={(e) => move(a, e.target.value)} aria-label={`Tier for ${a.name}`}>
                          {Object.entries(TIER_LABEL).map(([k, v]) => (
                            <option key={k} value={k}>
                              {v}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <TierBadge tier={a.tier} />
                      )}
                    </td>
                    <td className="small mono">{PRIORITIES.map((p) => hours(a.targets[p])).join(" / ")}</td>
                    <td className="num">{a.tickets}</td>
                    <td className="num">{pct(a.sla_met_rate)}</td>
                    <td className="num">{a.open}</td>
                    <td className="num">
                      <span className={a.at_risk ? "warn-text" : ""}>{a.at_risk}</span> /{" "}
                      <span className={a.breached ? "bad-text" : ""}>{a.breached}</span>
                    </td>
                    <td className="num">{a.open_value_inr ? formatMoney(a.open_value_inr, "INR") : "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </div>
  );
}
