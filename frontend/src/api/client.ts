import { useCallback, useEffect, useRef, useState } from "react";

const TOKEN_KEY = "opsdesk.token";

/**
 * The session token lives in sessionStorage, so each tab has its own sign-in.
 * With localStorage every tab shared one token: signing in as someone else in one tab
 * made the others act as that person while still showing the old name.
 */
export const tokenStore = {
  get: () => sessionStorage.getItem(TOKEN_KEY),
  set: (t: string) => sessionStorage.setItem(TOKEN_KEY, t),
  clear: () => sessionStorage.removeItem(TOKEN_KEY),
};

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

function errorMessage(body: unknown, fallback: string): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((d: { loc?: unknown[]; msg?: string }) => {
        const field = d.loc?.slice(1).join(".");
        return field ? `${field}: ${d.msg}` : d.msg;
      })
      .join("; ");
  }
  return fallback;
}

/** A fresh Idempotency-Key. Keep one per draft and reuse it for retries of that draft. */
export function newKey(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) return crypto.randomUUID();
  return `k-${Date.now().toString(36)}-${Math.random().toString(36).slice(2)}-${Math.random().toString(36).slice(2)}`;
}

export async function api<T>(
  path: string,
  init: { method?: string; body?: unknown; idempotencyKey?: string } = {},
): Promise<T> {
  const token = tokenStore.get();
  const res = await fetch(`/api${path}`, {
    method: init.method ?? "GET",
    headers: {
      ...(init.body !== undefined ? { "Content-Type": "application/json" } : {}),
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(init.idempotencyKey ? { "Idempotency-Key": init.idempotencyKey } : {}),
    },
    body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
  });
  if (res.status === 401 && path !== "/auth/login") {
    // Expired, revoked or missing token: show the sign-in page instead of an error.
    tokenStore.clear();
    window.dispatchEvent(new Event("opsdesk:signed-out"));
  }
  if (!res.ok) {
    const body = await res.json().catch(() => null);
    throw new ApiError(res.status, errorMessage(body, `${res.status} ${res.statusText}`));
  }
  if (res.status === 204) return undefined as T; // no body (e.g. "mark as read")
  return (await res.json()) as T;
}

/** Fetch `path` (null = skip), optionally re-polling every `pollMs`. */
export function useApi<T>(path: string | null, pollMs?: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(path !== null);
  const latest = useRef(path);
  latest.current = path;

  const load = useCallback(
    async (quiet = false) => {
      if (path === null) return;
      if (!quiet) setLoading(true);
      try {
        const result = await api<T>(path);
        if (latest.current === path) {
          setData(result);
          setError(null);
        }
      } catch (e) {
        if (latest.current === path) setError(e instanceof Error ? e.message : String(e));
      } finally {
        if (latest.current === path) setLoading(false);
      }
    },
    [path],
  );

  useEffect(() => {
    setData(null);
    void load();
    if (!pollMs) return;
    const id = window.setInterval(() => void load(true), pollMs);
    return () => window.clearInterval(id);
  }, [load, pollMs]);

  return { data, setData, error, loading, reload: () => load(true) };
}
