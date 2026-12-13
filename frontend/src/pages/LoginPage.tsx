import { useState, type FormEvent } from "react";
import { useApi } from "../api/client";
import { useAuth } from "../app/auth";
import { ErrorBox, Loading } from "../components/ui";
import { BrandMark } from "../components/icons";
import type { Meta } from "../api/types";

interface DemoAccount {
  email: string;
  name: string;
  role: string;
  agency_name: string | null;
}

const ROLE_LABEL: Record<string, string> = {
  requester: "Agency",
  agent: "Ops agent",
  em: "Escalation Manager",
  lead: "Ops lead",
};

export default function LoginPage() {
  const { login } = useAuth();
  // The demo-account list exists only in demo mode; outside it the page is a plain sign-in.
  const meta = useApi<Meta>("/meta");
  const demo = !!meta.data?.demo_mode;
  const accounts = useApi<DemoAccount[]>(demo ? "/auth/demo-accounts" : null);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email, password);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="login">
      <div className="login-card">
        <div className="login-brand">
          <BrandMark />
          OpsDesk
        </div>
        <p className="muted">Context-first operations for TBO's B2B travel desk.</p>
        <form onSubmit={submit} className="form">
          <label>
            Email
            <input value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" required />
          </label>
          <label>
            Password
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              required
            />
          </label>
          {error && <div className="form-error">{error}</div>}
          <button className="btn btn-primary" disabled={busy}>
            {busy ? "Signing in…" : "Sign in"}
          </button>
        </form>
      </div>

      {demo && (
        <div className="login-accounts">
          <h3>Demo accounts</h3>
          <p className="muted small">Click to fill the email. The password is in the README.</p>
          {accounts.loading && <Loading />}
          {accounts.error && <ErrorBox message={accounts.error} onRetry={accounts.reload} />}
          <ul>
            {accounts.data?.map((a) => (
              <li key={a.email}>
                <button className={`account ${email === a.email ? "selected" : ""}`} onClick={() => setEmail(a.email)}>
                  <span className="account-role">{ROLE_LABEL[a.role]}</span>
                  <span className="account-name">{a.name}</span>
                  <span className="account-email">{a.email}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
