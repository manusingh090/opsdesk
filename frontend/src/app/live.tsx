import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { tokenStore } from "../api/client";
import { useAuth } from "./auth";

export type PresenceBox = "agency" | "internal" | "supplier";
export interface Present {
  user_id: number;
  name: string;
  typing: PresenceBox | null;
}

export interface LiveEvent {
  type: "ticket" | "agents" | "inbox" | "automations" | "resync" | "hello" | "presence" | "alerts" | "reminders";
  ticket_id?: number | null;
  agency_id?: number | null;
  user_id?: number; // alerts and reminders events; the server sends them to that user alone
  people?: Present[]; // presence events only (staff)
}

type Listener = (ev: LiveEvent) => void;

interface LiveState {
  connected: boolean;
  subscribe: (fn: Listener) => () => void;
  /** Send a small JSON message up the socket (presence); dropped while disconnected. */
  send: (msg: object) => void;
}

const LiveContext = createContext<LiveState>({ connected: false, subscribe: () => () => {}, send: () => {} });

/** One WebSocket per signed-in tab. Events carry ids only; pages refetch over REST. */
export function LiveProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const [connected, setConnected] = useState(false);
  const listeners = useRef(new Set<Listener>());
  const socket = useRef<WebSocket | null>(null);

  useEffect(() => {
    if (!user) return;
    let ws: WebSocket | null = null;
    let closed = false;
    let retry = 0;
    let ping: number | undefined;
    let timer: number | undefined;

    const connect = () => {
      const proto = window.location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(`${proto}://${window.location.host}/api/ws`);
      socket.current = ws;
      ws.onopen = () => ws?.send(JSON.stringify({ token: tokenStore.get() })); // token never goes in the URL
      ws.onmessage = (e) => {
        let ev: LiveEvent;
        try {
          ev = JSON.parse(e.data);
        } catch {
          return;
        }
        if (ev.type === "hello") {
          setConnected(true);
          retry = 0;
          return;
        }
        listeners.current.forEach((fn) => fn(ev));
      };
      ws.onclose = (e) => {
        setConnected(false);
        window.clearInterval(ping);
        if (closed || e.code === 4401) return; // signed out or session expired
        timer = window.setTimeout(connect, Math.min(30_000, 1000 * 2 ** retry++));
      };
      ping = window.setInterval(() => ws?.readyState === WebSocket.OPEN && ws.send("ping"), 25_000);
    };
    connect();
    return () => {
      closed = true;
      window.clearTimeout(timer);
      window.clearInterval(ping);
      ws?.close();
      setConnected(false);
    };
    // Reconnect only when a different person signs in, not on every refresh of the user object.
    // oxlint-disable-next-line react-hooks/exhaustive-deps
  }, [user?.id]);

  const send = useCallback((msg: object) => {
    const ws = socket.current;
    if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify(msg));
  }, []);

  const subscribe = useCallback((fn: Listener) => {
    listeners.current.add(fn);
    return () => {
      listeners.current.delete(fn);
    };
  }, []);

  return <LiveContext.Provider value={{ connected, subscribe, send }}>{children}</LiveContext.Provider>;
}

export function useLive(): LiveState {
  return useContext(LiveContext);
}

/** Polling interval: slow when live updates are flowing, faster as a fallback. */
export function usePollMs(): number {
  return useLive().connected ? 60_000 : 15_000;
}

/** Call `reload` (debounced) whenever a matching live event arrives. */
export function useLiveReload(reload: () => void, match: (ev: LiveEvent) => boolean = () => true) {
  const { subscribe } = useLive();
  const latest = useRef({ reload, match });
  latest.current = { reload, match };
  useEffect(() => {
    let timer: number | undefined;
    const off = subscribe((ev) => {
      if (ev.type !== "resync" && !latest.current.match(ev)) return;
      window.clearTimeout(timer);
      timer = window.setTimeout(() => latest.current.reload(), 300);
    });
    return () => {
      window.clearTimeout(timer);
      off();
    };
  }, [subscribe]);
}
