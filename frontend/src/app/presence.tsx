import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import { useAuth } from "./auth";
import { useLive, type Present, type PresenceBox } from "./live";

const HEARTBEAT_MS = 20_000; // the server forgets a viewer after 45s without one
const TYPING_EVERY_MS = 3_000; // the server forgets typing after 6s

interface PresenceState {
  /** Other staff on this ticket (never yourself). */
  others: Present[];
  /** Call on every keystroke in a reply box; sends at most once every 3s per box. */
  typing: (box: PresenceBox) => void;
}

const PresenceContext = createContext<PresenceState>({ others: [], typing: () => {} });

/** Tells the server this ticket is open here, and shares who else has it open. Staff only. */
export function TicketPresence({ ticketId, enabled, children }: { ticketId: number; enabled: boolean; children: ReactNode }) {
  const { connected, send, subscribe } = useLive();
  const { user } = useAuth();
  const [people, setPeople] = useState<Present[]>([]);
  const lastTyping = useRef<Partial<Record<PresenceBox, number>>>({});

  useEffect(() => {
    if (!enabled || !connected) return;
    const off = subscribe((ev) => {
      if (ev.type === "presence" && ev.ticket_id === ticketId) setPeople(ev.people ?? []);
    });
    const viewing = () => send({ type: "presence", state: "viewing", ticket_id: ticketId });
    viewing(); // a fresh socket after a reconnect is a new viewer to the server
    const beat = window.setInterval(viewing, HEARTBEAT_MS);
    return () => {
      off();
      window.clearInterval(beat);
      send({ type: "presence", state: "left", ticket_id: ticketId });
      setPeople([]);
      lastTyping.current = {};
    };
  }, [enabled, connected, ticketId, send, subscribe]);

  const typing = useCallback(
    (box: PresenceBox) => {
      if (!enabled) return;
      const now = Date.now();
      if (now - (lastTyping.current[box] ?? 0) < TYPING_EVERY_MS) return;
      lastTyping.current[box] = now;
      send({ type: "presence", state: "typing", ticket_id: ticketId, box });
    },
    [enabled, send, ticketId],
  );

  const others = people.filter((p) => p.user_id !== user?.id);
  return <PresenceContext.Provider value={{ others, typing }}>{children}</PresenceContext.Provider>;
}

export function usePresence(): PresenceState {
  return useContext(PresenceContext);
}
