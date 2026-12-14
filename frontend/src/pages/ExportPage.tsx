import ArchiveCard from "../components/ArchiveCard";
import { useEffect, useState, type FormEvent } from "react";
import { api, useApi } from "../api/client";
import { isStaff, useAuth } from "../app/auth";
import { ErrorBox } from "../components/ui";
import type { ExportLink, Meta } from "../api/types";

export default function ExportPage() {
  const { user } = useAuth();
  const staff = isStaff(user);
  const meta = useApi<Meta>("/meta");
  const [format, setFormat] = useState<"csv" | "ndjson">("csv");
  const [createdFrom, setCreatedFrom] = useState("");
  const [createdTo, setCreatedTo] = useState("");
  const [updatedSince, setUpdatedSince] = useState("");
  const [status, setStatus] = useState("");
  const [priority, setPriority] = useState("");
  const [region, setRegion] = useState("");
  const [intent, setIntent] = useState("");
  const [link, setLink] = useState<ExportLink | null>(null);
  const [expiresAt, setExpiresAt] = useState(0);
  const [now, setNow] = useState(Date.now());
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!link) return;
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [link]);

  // Any filter change invalidates a prepared link.
  useEffect(() => setLink(null), [format, createdFrom, createdTo, updatedSince, status, priority, region, intent]);

  const prepare = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await api<ExportLink>("/exports", {
        method: "POST",
        body: {
          format,
          created_from: createdFrom || null,
          created_to: createdTo || null,
          updated_since: updatedSince ? new Date(updatedSince).toISOString() : null,
          status: status || null,
          priority: priority || null,
          region: region || null,
          intent: intent || null,
        },
      });
      setLink(res);
      setExpiresAt(Date.now() + res.expires_in * 1000);
      setNow(Date.now());
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  const secondsLeft = Math.max(0, Math.round((expiresAt - now) / 1000));

  return (
    <div className="page narrow">
      <header className="page-head">
        <div>
          <h1>{staff ? "Data export" : "Export our tickets"}</h1>
          <p className="muted">
            Every matching row, streamed straight from the database. No ~3K-row cap and no 10-minute wait between
            exports.
            {!staff && " You get your agency's tickets only."}
          </p>
        </div>
      </header>

      <form className="card form" onSubmit={prepare}>
        <div className="row wrap">
          <label className="grow">
            Created from
            <input type="date" value={createdFrom} onChange={(e) => setCreatedFrom(e.target.value)} />
          </label>
          <label className="grow">
            Created to
            <input type="date" value={createdTo} onChange={(e) => setCreatedTo(e.target.value)} />
          </label>
          <label className="grow">
            Updated since (incremental sync)
            <input type="datetime-local" value={updatedSince} onChange={(e) => setUpdatedSince(e.target.value)} />
          </label>
        </div>
        <div className="row wrap">
          <label className="grow">
            Status
            <select value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">Any</option>
              {meta.data?.statuses.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </label>
          <label className="grow">
            Priority
            <select value={priority} onChange={(e) => setPriority(e.target.value)}>
              <option value="">Any</option>
              {meta.data?.priorities.map((p) => (
                <option key={p}>{p}</option>
              ))}
            </select>
          </label>
          {staff && (
            <label className="grow">
              Region
              <select value={region} onChange={(e) => setRegion(e.target.value)}>
                <option value="">Any</option>
                {meta.data?.regions.map((r) => (
                  <option key={r.code} value={r.code}>
                    {r.label}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label className="grow">
            Intent
            <select value={intent} onChange={(e) => setIntent(e.target.value)}>
              <option value="">Any</option>
              {meta.data?.intents.map((i) => (
                <option key={i.key} value={i.key}>
                  {i.label}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="toggle" role="radiogroup" aria-label="Format">
          <button type="button" className={format === "csv" ? "on" : ""} onClick={() => setFormat("csv")}>
            CSV (spreadsheets)
          </button>
          <button type="button" className={format === "ndjson" ? "on" : ""} onClick={() => setFormat("ndjson")}>
            NDJSON (pipelines)
          </button>
        </div>
        {error && <ErrorBox message={error} />}
        <div>
          <button className="btn btn-primary" disabled={busy}>
            {busy ? "Counting rows…" : "Prepare export"}
          </button>
        </div>
      </form>

      {link && (
        <div className="card export-ready">
          <div className="export-count">
            <strong>{link.rows.toLocaleString()}</strong> rows ready
          </div>
          {link.rows === 0 ? (
            <p className="muted">No tickets match these filters.</p>
          ) : secondsLeft > 0 ? (
            <>
              <a className="btn btn-primary" href={link.url} download={link.filename}>
                Download {link.filename}
              </a>
              <p className="muted small">
                Signed link, valid for {secondsLeft}s. It streams the file; nothing is held in memory or capped.
              </p>
              <details>
                <summary className="small">Use from a script</summary>
                <pre className="code">curl -o {link.filename} "{window.location.origin + link.url}"</pre>
              </details>
            </>
          ) : (
            <p className="muted">The link expired. Prepare the export again.</p>
          )}
        </div>
      )}

      <div className="card">
        <h3>Data stance</h3>
        <ul className="stance">
          <li>
            <strong>System of record:</strong> PostgreSQL holds every ticket, link, comment and side conversation.
            Refreshing never loses the queue.
          </li>
          <li>
            <strong>Exports:</strong> server-side cursor, 2,000 rows per chunk, so memory stays flat at any size.
            Row-level security applies, so an agency only ever gets its own rows.
          </li>
          <li>
            <strong>Near-realtime sync:</strong> ask for rows with <em>updated since</em> your last cursor (the max{" "}
            <code>updated_at</code> you've seen). At scale, the same changes go out as events (outbox → Kafka) to a
            ClickHouse warehouse for live dashboards.
          </li>
          <li>
            <strong>Retention:</strong> closed cases stay hot for 12 months, then the archiving job moves them to object
            storage (a gzipped file per agency and month), still downloadable below. No archive fee.
          </li>
        </ul>
      </div>
      <ArchiveCard />
    </div>
  );
}
