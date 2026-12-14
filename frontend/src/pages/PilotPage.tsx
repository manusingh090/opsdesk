import { useEffect, useState, type FormEvent } from "react";
import { api, useApi } from "../api/client";
import { useAuth } from "../app/auth";
import { Sparkline, pct } from "../components/charts";
import BreachCostCard from "../components/BreachCostCard";
import CostMeterCard from "../components/CostMeterCard";
import { ErrorBox, Loading, fmt } from "../components/ui";
import { useLiveReload } from "../app/live";
import type { Pilot, PilotGate } from "../api/types";

const METHOD: Record<PilotGate["key"], string> = {
  auto_link:
    "A repeat contact is a ticket on a booking (agency + TBOH) that already had a ticket. It counts as linked if an automatic or agent-confirmed link joins it to the earlier one. Exact TBOH matches link automatically by design; tickets with no TBOH can only be suggested, so they're shown separately.",
  time_to_owner:
    "From ticket creation to the first time anyone owns it, whether by auto-routing, manual pickup or escalation. Tickets still waiting in triage are counted separately.",
  sla_breach:
    "Share of tickets resolved after their travel-clock deadline, or still open past it. Compare against the breach rate measured on the current Zendesk desk in pilot week 1.",
};

function periodLabels(endIso: string, days: number, n: number): string[] {
  const end = Date.parse(endIso);
  const day = 86_400_000;
  const f = (t: number) => new Date(t).toLocaleDateString(undefined, { day: "numeric", month: "short" });
  return Array.from({ length: n }, (_, i) => {
    const stop = end - (n - 1 - i) * days * day;
    return `${f(stop - days * day)} – ${f(stop)}`;
  });
}

function show(g: PilotGate, v: number | null): string {
  if (v == null) return "—";
  return g.unit === "ratio" ? pct(v, v < 0.1 ? 1 : 0) : v < 1 ? `${Math.round(v * 60)}s` : `${v.toFixed(1)} min`;
}

function Status({ status }: { status: PilotGate["status"] }) {
  if (status === "pass")
    return (
      <span className="gate-status gate-pass">
        <span aria-hidden>✓</span> Passing
      </span>
    );
  if (status === "fail")
    return (
      <span className="gate-status gate-fail">
        <span aria-hidden>✕</span> Not yet
      </span>
    );
  return <span className="gate-status">No data</span>;
}

function GateCard({ g, labels }: { g: PilotGate; labels: string[] }) {
  const d = g.detail;
  return (
    <div className="card gate">
      <div className="gate-head">
        <span className="stat-label">{g.label}</span>
        <Status status={g.status} />
      </div>
      <div className="stat-value">{show(g, g.value)}</div>
      <div className="muted small">Target {g.target_label}</div>
      <div className="gate-trend">
        <Sparkline
          values={g.trend.map((v) => v ?? 0)}
          labels={labels}
          width={220}
          height={36}
          unit=""
          format={(v) => show(g, v)}
        />
      </div>
      <ul className="gate-detail small">
        {g.key === "auto_link" && (
          <>
            <li>
              {d.linked?.toLocaleString()} of {d.repeat_contacts?.toLocaleString()} repeat contacts on a known booking
              landed in one case
            </li>
            <li>
              {d.without_tboh?.toLocaleString()} tickets ({pct(d.without_tboh_share ?? null)}) arrived without a TBOH;
              agents confirmed {d.suggestions_confirmed} suggested links
            </li>
          </>
        )}
        {g.key === "time_to_owner" && (
          <>
            <li>90th percentile: {d.p90_minutes != null ? `${d.p90_minutes} min` : "—"}</li>
            <li>{pct(d.owned_within_target ?? null)} owned within the target</li>
            <li>{d.waiting_unowned} still waiting in triage</li>
          </>
        )}
        {g.key === "sla_breach" && (
          <li>
            {d.breached?.toLocaleString()} of {d.measured?.toLocaleString()} tickets breached; breaches auto-escalate
          </li>
        )}
      </ul>
      <details>
        <summary className="small">How it's measured</summary>
        <p className="small muted">{METHOD[g.key]}</p>
      </details>
    </div>
  );
}

function Settings({ data, onSaved }: { data: Pilot; onSaved: () => void }) {
  const s = data.settings;
  const [link, setLink] = useState(Math.round(s.link_target * 100));
  const [owner, setOwner] = useState(s.owner_minutes_target);
  const [baseline, setBaseline] = useState(Math.round(s.breach_baseline * 1000) / 10);
  const [note, setNote] = useState(s.baseline_note);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setLink(Math.round(s.link_target * 100));
    setOwner(s.owner_minutes_target);
    setBaseline(Math.round(s.breach_baseline * 1000) / 10);
    setNote(s.baseline_note);
  }, [s.link_target, s.owner_minutes_target, s.breach_baseline, s.baseline_note]);

  const save = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setMsg(null);
    try {
      await api<Pilot>("/pilot/settings", {
        method: "PUT",
        body: { link_target: link / 100, owner_minutes_target: owner, breach_baseline: baseline / 100, baseline_note: note },
      });
      onSaved();
      setMsg("Saved.");
    } catch (err) {
      setMsg(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="card form" onSubmit={save}>
      <h3>Targets and baseline</h3>
      <div className="row wrap">
        <label className="grow">
          Repeat contacts linked (≥ %)
          <input type="number" min={0} max={100} value={link} onChange={(e) => setLink(Number(e.target.value))} required />
        </label>
        <label className="grow">
          Median time to owner (&lt; minutes)
          <input type="number" min={0.1} max={1440} step={0.1} value={owner} onChange={(e) => setOwner(Number(e.target.value))} required />
        </label>
        <label className="grow">
          Zendesk breach-rate baseline (%)
          <input type="number" min={0} max={100} step={0.1} value={baseline} onChange={(e) => setBaseline(Number(e.target.value))} required />
        </label>
      </div>
      <label>
        Where the baseline comes from
        <input value={note} onChange={(e) => setNote(e.target.value)} maxLength={300} />
      </label>
      <div className="row">
        <button className="btn btn-primary" disabled={busy}>
          {busy ? "Saving…" : "Save"}
        </button>
        <span className="muted small">
          Last changed by {s.updated_by}
          {s.updated_at ? ` · ${fmt(s.updated_at)}` : ""}
        </span>
      </div>
      {msg && <p className="small">{msg}</p>}
    </form>
  );
}

export default function PilotPage() {
  const { user } = useAuth();
  const [days, setDays] = useState(7);
  const data = useApi<Pilot>(`/pilot?days=${days}`);
  useLiveReload(data.reload, (ev) => ev.type === "ticket");

  const d = data.data;
  const labels = d ? periodLabels(d.period.end, d.period.days, 8) : [];

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Pilot gate</h1>
          <p className="muted">
            One desk, measured live against the go/no-go gate: move to the next phase only when every gate passes.
          </p>
        </div>
        <div className="toggle" role="radiogroup" aria-label="Period">
          {[7, 30].map((n) => (
            <button key={n} type="button" className={days === n ? "on" : ""} onClick={() => setDays(n)}>
              {n} days
            </button>
          ))}
        </div>
      </header>

      {data.loading && !d && <Loading label="Measuring the gate…" />}
      {data.error && <ErrorBox message={data.error} onRetry={data.reload} />}
      {d && (
        <>
          <div className={`verdict verdict-${d.verdict}`}>
            <span className="verdict-icon" aria-hidden>
              {d.verdict === "go" ? "✓" : "!"}
            </span>
            <div>
              <strong>
                {d.verdict === "go" ? "Go" : "Hold"}: {d.passing} of {d.gates.length} gates passing
              </strong>
              <div className="small">
                {d.verdict === "go"
                  ? "Ready to take the next step in the rollout."
                  : "Stay at the current phase until every gate passes."}
              </div>
            </div>
          </div>

          <div className="gates">
            {d.gates.map((g) => (
              <GateCard key={g.key} g={g} labels={labels} />
            ))}
          </div>

          <CostMeterCard />
          <BreachCostCard />

          <div className="card">
            <h3>Rollout</h3>
            <ol className="rollout">
              <li>
                <strong>Weeks 1–4 · Shadow</strong>
                <span className="muted small">Replay routing on a read-only Zendesk feed; measure the baseline.</span>
              </li>
              <li>
                <strong>Weeks 5–8 · Live on one desk</strong>
                <span className="muted small">Agents work in OpsDesk; this gate is measured weekly.</span>
              </li>
              <li>
                <strong>Month 6 · Retire decision</strong>
                <span className="muted small">Decide on Zendesk only if the gate has held.</span>
              </li>
            </ol>
            <p className="muted small">Baseline: {d.settings.baseline_note}</p>
          </div>

          {user?.role === "lead" && <Settings data={d} onSaved={() => data.reload()} />}
        </>
      )}
    </div>
  );
}
