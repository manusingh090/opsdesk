import { useState } from "react";
import { tokenStore, useApi } from "../api/client";
import { ErrorBox, fmt } from "./ui";

interface ArchivedMonth {
  agency_id: number;
  agency: string | null;
  month: string;
  tickets: number;
  archived_at: string;
}

/** Export page: closed cases moved out of the live tables after the retention period, by agency and month. */
export default function ArchiveCard() {
  const data = useApi<{ after_days: number; months: ArchivedMonth[] }>("/exports/archive");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  if (!data.data) return data.error ? <ErrorBox message={data.error} onRetry={data.reload} /> : null;

  const download = async (m: ArchivedMonth) => {
    const key = `${m.agency_id}-${m.month}`;
    setBusy(key);
    setError(null);
    try {
      const res = await fetch(`/api/exports/archive/${m.agency_id}/${m.month}`, {
        headers: { Authorization: `Bearer ${tokenStore.get() ?? ""}` },
      });
      if (!res.ok) throw new Error((await res.json().catch(() => null))?.detail ?? `Download failed (${res.status})`);
      const url = URL.createObjectURL(await res.blob());
      const a = document.createElement("a");
      a.href = url;
      a.download = `opsdesk-archive-agency-${m.agency_id}-${m.month}.ndjson.gz`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const months = data.data.months;
  return (
    <div className="card">
      <div className="card-head">
        <h3>Archive</h3>
        <span className="muted small">closed cases older than {Math.round(data.data.after_days / 30)} months, one file per agency and month</span>
      </div>
      {error && <ErrorBox message={error} />}
      {months.length === 0 ? (
        <p className="muted small">
          Nothing archived yet: no closed case is older than {data.data.after_days} days. The archiving job checks every 6 hours.
        </p>
      ) : (
        <table className="queue">
          <thead>
            <tr>
              <th>Month</th>
              <th>Agency</th>
              <th className="num">Cases</th>
              <th>Archived</th>
              <th><span className="sr-only">Download</span></th>
            </tr>
          </thead>
          <tbody>
            {months.map((m) => (
              <tr key={`${m.agency_id}-${m.month}`}>
                <td>{m.month}</td>
                <td>{m.agency ?? `Agency ${m.agency_id}`}</td>
                <td className="num">{m.tickets.toLocaleString("en-IN")}</td>
                <td className="small muted">{fmt(m.archived_at)}</td>
                <td className="num">
                  <button className="btn btn-small" disabled={busy !== null} onClick={() => download(m)}>
                    {busy === `${m.agency_id}-${m.month}` ? "Preparing…" : "Download"}
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
