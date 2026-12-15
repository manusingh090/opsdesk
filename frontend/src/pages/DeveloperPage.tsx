import { useState, type FormEvent } from "react";
import { api, useApi } from "../api/client";
import { ErrorBox, Loading, ago, useNow } from "../components/ui";

interface Key {
  id: number;
  name: string;
  prefix: string;
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
  key?: string;
}

interface Delivery {
  id: number;
  event: string;
  status: "queued" | "sent" | "failed";
  attempts: number;
  code: number | null;
  error: string | null;
  at: string;
  summary: string | null;
}

interface Hook {
  id: number;
  url: string;
  test_receiver: boolean;
  events: string[];
  deliveries: Delivery[];
  secret?: string;
}

interface Hooks {
  events: string[];
  test_receiver: boolean;
  webhooks: Hook[];
}

interface Receipt {
  id: number;
  event: string;
  signature_ok: boolean;
  received_at: string;
  body: Record<string, unknown>;
}

const EVENT_HELP: Record<string, string> = {
  "ticket.created": "a ticket is raised (portal, email, API, or opened by TBO)",
  "ticket.status_changed": "the status moves, e.g. to pending or resolved",
  "ticket.replied": "a new reply on the conversation",
  "ticket.updated": "anything else you can see: deadline, refund, disruption…",
};

function Secret({ label, value, note }: { label: string; value: string; note: string }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="secret">
      <div className="small">
        <strong>{label}</strong> {note}
      </div>
      <div className="row" style={{ marginTop: 4 }}>
        <code className="grow mono">{value}</code>
        <button
          type="button"
          className="btn btn-small"
          onClick={() => navigator.clipboard?.writeText(value).then(() => setCopied(true), () => setCopied(false))}
        >
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
    </div>
  );
}

function Keys() {
  const keys = useApi<Key[]>("/partner/keys");
  const [name, setName] = useState("");
  const [fresh, setFresh] = useState<Key | null>(null);
  const [error, setError] = useState<string | null>(null);
  const now = useNow();
  const create = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      setFresh(await api<Key>("/partner/keys", { method: "POST", body: { name } }));
      setName("");
      keys.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };
  const revoke = async (k: Key) => {
    if (!window.confirm(`Revoke "${k.name}"? Anything using it stops working at once.`)) return;
    await api(`/partner/keys/${k.id}`, { method: "DELETE" }).catch((err) => setError(String(err)));
    if (fresh?.id === k.id) setFresh(null);
    keys.reload();
  };
  return (
    <div className="card">
      <div className="card-head">
        <h3>API keys</h3>
        <span className="muted small">A key acts as your agency: it sees and does only what your portal can.</span>
      </div>
      {fresh?.key && <Secret label="New key:" value={fresh.key} note="copy it now. It is shown only once; we keep only a hash." />}
      {error && <ErrorBox message={error} />}
      {keys.loading && !keys.data && <Loading />}
      {keys.data && keys.data.length > 0 && (
        <table className="queue">
          <thead>
            <tr>
              <th>Name</th>
              <th>Key</th>
              <th>Created</th>
              <th>Last used</th>
              <th><span className="sr-only">Actions</span></th>
            </tr>
          </thead>
          <tbody>
            {keys.data.map((k) => (
              <tr key={k.id} className={k.revoked_at ? "muted" : ""}>
                <td>{k.name}</td>
                <td className="mono small">{k.prefix}_…</td>
                <td className="small">{ago(k.created_at, now)}</td>
                <td className="small">{k.last_used_at ? ago(k.last_used_at, now) : "never"}</td>
                <td>
                  {k.revoked_at ? (
                    <span className="small">Revoked</span>
                  ) : (
                    <button className="btn btn-ghost btn-small" onClick={() => revoke(k)}>
                      Revoke
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      <form className="row" onSubmit={create}>
        <input className="grow" value={name} onChange={(e) => setName(e.target.value)} placeholder="What will use it? e.g. Booking engine" maxLength={100} required />
        <button className="btn btn-primary">Create key</button>
      </form>
    </div>
  );
}

function Webhooks() {
  const hooks = useApi<Hooks>("/partner/webhooks", 5000);
  const receipts = useApi<Receipt[]>(hooks.data?.test_receiver ? "/partner/receipts" : null, 5000);
  const [url, setUrl] = useState("");
  const [events, setEvents] = useState<string[]>(["*"]);
  const [fresh, setFresh] = useState<Hook | null>(null);
  const [error, setError] = useState<string | null>(null);
  const now = useNow(5000);

  const add = async (target: string) => {
    setError(null);
    try {
      setFresh(await api<Hook>("/partner/webhooks", { method: "POST", body: { url: target, events } }));
      setUrl("");
      hooks.reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    }
  };
  const remove = async (h: Hook) => {
    if (!window.confirm("Stop sending events to this URL?")) return;
    await api(`/partner/webhooks/${h.id}`, { method: "DELETE" }).catch((err) => setError(String(err)));
    hooks.reload();
  };
  const test = async (h: Hook) => {
    await api(`/partner/webhooks/${h.id}/test`, { method: "POST" }).catch((err) => setError(String(err)));
    hooks.reload();
  };
  const toggle = (ev: string, on: boolean) =>
    setEvents((cur) => {
      const specific = cur.filter((x) => x !== "*");
      const next = on ? [...specific, ev] : specific.filter((x) => x !== ev);
      return next.length ? next : ["*"];
    });

  return (
    <div className="card">
      <div className="card-head">
        <h3>Webhooks</h3>
        <span className="muted small">We POST a signed JSON event when your tickets change. Failed deliveries are retried 5 times.</span>
      </div>
      {fresh?.secret && (
        <Secret label="Signing secret:" value={fresh.secret} note="use it to check the X-OpsDesk-Signature header. Shown only once." />
      )}
      {error && <ErrorBox message={error} />}
      {hooks.data?.webhooks.map((h) => (
        <div key={h.id} className="hook">
          <div className="hook-head">
            <span className="mono small">{h.test_receiver ? "Test receiver (built in)" : h.url}</span>
            <span className="muted small">{h.events.includes("*") ? "all events" : h.events.join(", ")}</span>
            <span className="push-right row flush">
              <button className="btn btn-small" onClick={() => test(h)}>
                Send test
              </button>
              <button className="btn btn-ghost btn-small" onClick={() => remove(h)}>
                Remove
              </button>
            </span>
          </div>
          {h.deliveries.length === 0 ? (
            <p className="muted small">No deliveries yet.</p>
          ) : (
            <ul className="deliveries">
              {h.deliveries.map((d) => (
                <li key={d.id}>
                  <span className={`dot-status dot-${d.status}`} />
                  <span className="mono small">{d.event}</span>
                  <span className="small grow">{d.summary}</span>
                  <span className="muted small">
                    {d.status === "sent" ? `200 · ${ago(d.at, now)}` : d.status === "queued" ? (d.attempts ? `retrying (${d.error ?? "error"})` : "sending…") : `failed: ${d.error ?? d.code}`}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      ))}
      <div className="hook-new">
        <div className="small">Send these events:</div>
        <div className="lang-chips">
          {hooks.data?.events.map((ev) => (
            <label key={ev} className="small check-inline" title={EVENT_HELP[ev]}>
              <input type="checkbox" checked={events.includes("*") || events.includes(ev)} onChange={(e) => toggle(ev, e.target.checked)} /> {ev}
            </label>
          ))}
        </div>
        <form
          className="row"
          onSubmit={(e) => {
            e.preventDefault();
            add(url.trim());
          }}
        >
          <input className="grow" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="https://your-system.example/opsdesk-webhook" required />
          <button className="btn btn-primary">Add webhook</button>
          {hooks.data?.test_receiver && (
            <button type="button" className="btn" onClick={() => add("test-receiver")}>
              Use the test receiver
            </button>
          )}
        </form>
      </div>
      {receipts.data && receipts.data.length > 0 && (
        <div className="receipts">
          <h4>What the test receiver got</h4>
          <ul className="deliveries">
            {receipts.data.slice(0, 8).map((r) => (
              <li key={r.id}>
                <span className={`dot-status ${r.signature_ok ? "dot-sent" : "dot-failed"}`} />
                <span className="mono small">{r.event}</span>
                <span className="small grow">{String(r.body.summary ?? "")}</span>
                <span className="muted small">
                  {r.signature_ok ? "signature valid" : "BAD signature"} · {ago(r.received_at, now)}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

export default function DeveloperPage() {
  const base = `${window.location.origin}/api`;
  return (
    <div className="page narrow">
      <header className="page-head">
        <div>
          <h1>Developers</h1>
          <p className="muted">
            Connect your booking engine or CRM to TBO's ops desk: raise and follow tickets through the API, and hear about
            changes by webhook instead of checking the portal.
          </p>
        </div>
      </header>
      <Keys />
      <Webhooks />
      <div className="card">
        <div className="card-head">
          <h3>Quick start</h3>
          <span className="muted small">The same API the portal uses; 120 requests a minute per key.</span>
        </div>
        <pre className="code">{`# Raise a ticket
curl -X POST ${base}/tickets \\
  -H "Authorization: Bearer $OPSDESK_KEY" -H "Content-Type: application/json" \\
  -H "Idempotency-Key: $(uuidgen)" \\
  -d '{"title":"Guest refused at check-in","description":"...","tboh":"4471950","priority":"P2"}'

# Your open tickets, and one ticket with its conversation
curl ${base}/tickets -H "Authorization: Bearer $OPSDESK_KEY"
curl ${base}/tickets/1001 -H "Authorization: Bearer $OPSDESK_KEY"

# Reply, and check a refund
curl -X POST ${base}/tickets/1001/comments -H "Authorization: Bearer $OPSDESK_KEY" \\
  -H "Content-Type: application/json" -d '{"body":"Any update?"}'
curl ${base}/track/4471777 -H "Authorization: Bearer $OPSDESK_KEY"

# Check a webhook (Python)
# expected = hmac.new(secret, f"{t}.".encode() + body, sha256).hexdigest()
# header X-OpsDesk-Signature: t=<unix seconds>,v1=<expected>`}</pre>
      </div>
    </div>
  );
}
