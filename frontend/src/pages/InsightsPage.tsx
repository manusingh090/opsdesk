import { Fragment, useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api, useApi } from "../api/client";
import { formatMoney } from "../components/Money";
import { Delta, ShareBar, Sparkline, StatTile, compact, pct } from "../components/charts";
import { Empty, ErrorBox, Loading, StatusPill, fmt } from "../components/ui";
import type { InsightTheme, Insights } from "../api/types";

function periodLabels(endIso: string, days: number, n: number): string[] {
  const end = Date.parse(endIso);
  const day = 86_400_000;
  const f = (t: number) => new Date(t).toLocaleDateString(undefined, { day: "numeric", month: "short" });
  return Array.from({ length: n }, (_, i) => {
    const stop = end - (n - 1 - i) * days * day;
    return `${f(stop - days * day)} – ${f(stop)}`;
  });
}

function BacklogForm({ theme, onDone }: { theme: InsightTheme; onDone: () => void }) {
  const change = theme.change != null && theme.change > 0 ? ` (up ${Math.round(theme.change * 100)}%)` : "";
  const [title, setTitle] = useState(`Investigate ${theme.label.toLowerCase()} tickets${change}`);
  const [note, setNote] = useState(theme.phrases.length ? `Agencies mention: ${theme.phrases.join(", ")}` : "");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await api("/insights/backlog", { method: "POST", body: { theme: theme.theme, title, note } });
      onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="form backlog-form" onSubmit={submit}>
      <label>
        Backlog item title
        <input value={title} onChange={(e) => setTitle(e.target.value)} minLength={3} maxLength={200} required />
      </label>
      <label>
        Note for the product team
        <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} maxLength={2000} />
      </label>
      {error && <div className="form-error">{error}</div>}
      <div>
        <button className="btn btn-primary btn-small" disabled={busy}>
          {busy ? "Creating…" : "Create backlog item"}
        </button>
      </div>
    </form>
  );
}

function ThemeDetail({ theme, onChanged }: { theme: InsightTheme; onChanged: () => void }) {
  const [composing, setComposing] = useState(false);
  return (
    <div className="theme-detail">
      <div>
        <h4>What agencies are saying</h4>
        {theme.phrases.length ? (
          <div className="chips">
            {theme.phrases.map((p) => (
              <span key={p} className="chip">
                “{p}”
              </span>
            ))}
          </div>
        ) : (
          <p className="muted small">Not enough text yet.</p>
        )}
        <h4>Recent tickets</h4>
        <ul className="links">
          {theme.samples.map((s) => (
            <li key={s.id}>
              <Link to={`/tickets/${s.id}`}>#{s.id}</Link> {s.title}
              <div className="muted small">
                {s.agency} · {fmt(s.created_at)} · <StatusPill s={s.status} />
              </div>
            </li>
          ))}
        </ul>
      </div>
      <div>
        <h4>Product backlog</h4>
        {theme.backlog.length > 0 && (
          <ul className="links">
            {theme.backlog.map((b) => (
              <li key={b.id}>
                <span className="mono">{b.ref}</span> {b.title}
                <div className="muted small">
                  {b.created_by} · {fmt(b.created_at)}
                </div>
              </li>
            ))}
          </ul>
        )}
        {theme.backlog.length === 0 && !composing && <p className="muted small">Not linked to a backlog item yet.</p>}
        {composing ? (
          <BacklogForm
            theme={theme}
            onDone={() => {
              setComposing(false);
              onChanged();
            }}
          />
        ) : (
          <button className="btn btn-small" onClick={() => setComposing(true)}>
            Send to product backlog
          </button>
        )}
      </div>
    </div>
  );
}

export default function InsightsPage() {
  const [days, setDays] = useState(7);
  const data = useApi<Insights>(`/insights?days=${days}`);
  const [open, setOpen] = useState<string | null>(null);

  const d = data.data;
  const labels = d ? periodLabels(d.period.end, d.period.days, 8) : [];
  const totalTrend = d ? labels.map((_, i) => d.themes.reduce((s, t) => s + (t.trend[i] ?? 0), 0)) : [];
  const periodName = days === 7 ? "this week" : `last ${days} days`;
  const prevName = days === 7 ? "last week" : `previous ${days} days`;

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Insights</h1>
          <p className="muted">
            Themes from every ticket, {periodName}. Phrases are mined from the ticket text (class-based TF-IDF): no
            paid AI add-on.
          </p>
        </div>
        <div className="toggle" role="radiogroup" aria-label="Period">
          {[7, 30].map((n) => (
            <button key={n} type="button" className={days === n ? "on" : ""} onClick={() => setDays(n)}>
              {n === 7 ? "7 days" : "30 days"}
            </button>
          ))}
        </div>
      </header>

      {data.loading && !d && <Loading label="Crunching tickets…" />}
      {data.error && <ErrorBox message={data.error} onRetry={data.reload} />}
      {d && d.kpis.tickets === 0 && <Empty title="No tickets in this period" />}

      {d && d.kpis.tickets > 0 && (
        <>
          <div className="kpis">
            <StatTile
              label={`Tickets ${periodName}`}
              value={compact(d.kpis.tickets)}
              delta={<Delta change={d.kpis.change} suffix={`vs ${prevName}`} />}
              trend={<Sparkline values={totalTrend} labels={labels} width={150} />}
            />
            <StatTile label="Repeat contacts" value={pct(d.kpis.repeat_rate)} note="on a booking that already had a ticket" />
            <StatTile label="SLA missed" value={pct(d.kpis.sla_missed_rate)} note="resolved after the travel-clock deadline" />
            <StatTile
              label="Money at stake (open)"
              value={d.kpis.open_value_inr ? formatMoney(d.kpis.open_value_inr, "INR") : "—"}
              note="booking value of open tickets, in rupees"
            />
            <StatTile
              label="Median time to resolve"
              value={d.kpis.median_resolve_hours != null ? `${d.kpis.median_resolve_hours}h` : "—"}
              note="created to resolved"
            />
          </div>

          <div className="card table-card">
            <table className="queue themes">
              <thead>
                <tr>
                  <th>Theme</th>
                  <th className="num">Tickets</th>
                  <th>vs {prevName}</th>
                  <th>8-period trend</th>
                  <th className="num">Repeat</th>
                  <th className="num">SLA missed</th>
                  <th className="num">Median resolve</th>
                  <th className="num">Agencies</th>
                  <th className="num" title="Booking value of this theme's open tickets, in rupees">Open value</th>
                  <th><span className="sr-only">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {d.themes.map((t) => (
                  <Fragment key={t.theme}>
                    <tr className={open === t.theme ? "row-open" : ""}>
                      <td>
                        <div className="theme-name">
                          {t.label}
                          {t.rising && (
                            <span className="badge-rising" title={`Up ${Math.round((t.change ?? 0) * 100)}% with ${t.count} tickets`}>
                              <span aria-hidden>▲</span> Rising
                            </span>
                          )}
                        </div>
                        {t.backlog[0] && <div className="muted small mono">{t.backlog[0].ref}</div>}
                      </td>
                      <td className="num">
                        <strong>{t.count.toLocaleString()}</strong>
                        <div className="share">
                          <ShareBar value={t.share} />
                          <span className="muted small">{pct(t.share)}</span>
                        </div>
                      </td>
                      <td>
                        <Delta change={t.change} />
                        <div className="muted small">{t.prev.toLocaleString()} before</div>
                      </td>
                      <td>
                        <Sparkline values={t.trend} labels={labels} />
                      </td>
                      <td className="num">{pct(t.repeat_rate)}</td>
                      <td className="num">{pct(t.sla_missed_rate)}</td>
                      <td className="num">{t.median_resolve_hours != null ? `${t.median_resolve_hours}h` : "—"}</td>
                      <td className="num">{t.agencies}</td>
                      <td className="num">{t.open_value_inr ? formatMoney(t.open_value_inr, "INR") : "—"}</td>
                      <td>
                        <button
                          className="btn btn-small btn-ghost"
                          aria-expanded={open === t.theme}
                          onClick={() => setOpen(open === t.theme ? null : t.theme)}
                        >
                          {open === t.theme ? "Hide" : "Details"}
                        </button>
                      </td>
                    </tr>
                    {open === t.theme && (
                      <tr className="detail-row">
                        <td colSpan={10}>
                          <ThemeDetail theme={t} onChanged={data.reload} />
                        </td>
                      </tr>
                    )}
                  </Fragment>
                ))}
              </tbody>
            </table>
          </div>

          {d.emerging && d.emerging.length > 0 && (
            <div className="card emerging">
              <div className="card-head">
                <h3>Emerging themes</h3>
                <span className="muted small">recurring in tickets the classifier couldn't place, and not in the taxonomy</span>
              </div>
              <ul className="emerging-list">
                {d.emerging.map((e) => (
                  <li key={e.label}>
                    <div className="emerging-head">
                      <strong>{e.label}</strong>
                      <span className="count">{e.tickets}</span>
                      {e.rising && <span className="chip chip-flag">▲ Rising: {e.last_7} this week, {e.prev_7} the week before</span>}
                    </div>
                    <ul className="links small">
                      {e.samples.map((s) => (
                        <li key={s.id}>
                          <Link to={`/tickets/${s.id}`}>#{s.id}</Link> {s.title}
                        </li>
                      ))}
                    </ul>
                  </li>
                ))}
              </ul>
              <p className="muted small">
                Each is a phrase that keeps coming up where no theme fits. Adding one as a theme needs labelled examples
                and a retrained classifier (see the README).
              </p>
            </div>
          )}

          <div className="card">
            <h3>
              Needs a theme <span className="count">{d.needs_review.count}</span>
            </h3>
            <p className="muted small">
              Tickets the classifier wasn't sure about. Recurring ones here are candidates for a new theme; agent
              corrections feed the next model.
            </p>
            {d.needs_review.samples.length === 0 ? (
              <p className="muted small">Nothing low-confidence {periodName}.</p>
            ) : (
              <ul className="links">
                {d.needs_review.samples.map((s) => (
                  <li key={s.id}>
                    <Link to={`/tickets/${s.id}`}>#{s.id}</Link> {s.title}
                    <div className="muted small">
                      {s.agency} ·{" "}
                      {s.intent_label && s.confidence != null
                        ? `guessed ${s.intent_label} (${s.confidence.toFixed(2)})`
                        : "no guess (classification was paused)"}{" "}
                      · {fmt(s.created_at)}
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </>
      )}
    </div>
  );
}
