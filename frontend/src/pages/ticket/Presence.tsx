import { usePresence } from "../../app/presence";
import type { PresenceBox } from "../../app/live";
import { initials } from "../../components/ui";

const WRITING: Record<PresenceBox, string> = {
  agency: "a reply to the agency",
  internal: "an internal note",
  supplier: "a supplier message",
};

/** Other staff with this ticket open, and what they are typing. Nothing when you are alone. */
export function PresenceLine() {
  const { others } = usePresence();
  if (others.length === 0) return null;
  return (
    <div className="presence" aria-live="polite">
      <span className="presence-label">Also here</span>
      {others.map((p) => (
        <span key={p.user_id} className={`presence-chip${p.typing ? " typing" : ""}`}>
          <span className="avatar avatar-sm" aria-hidden>
            {initials(p.name)}
          </span>
          <span>
            {p.name}
            {p.typing ? <span className="muted"> is typing {WRITING[p.typing]}</span> : <span className="muted"> is viewing</span>}
          </span>
        </span>
      ))}
    </div>
  );
}

/** Shown above a send button when someone else is typing in the same kind of box. */
export function TypingWarning({ box }: { box: PresenceBox }) {
  const { others } = usePresence();
  const names = others.filter((p) => p.typing === box).map((p) => p.name);
  if (names.length === 0) return null;
  const who = names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
  return (
    <p className="small typing-warning">
      {who} {names.length === 1 ? "is" : "are"} also typing {WRITING[box]} on this ticket.
    </p>
  );
}
