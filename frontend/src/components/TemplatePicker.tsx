import { useEffect, useRef, useState } from "react";
import { api } from "../api/client";
import type { FilledTemplate } from "../api/types";

/**
 * "Insert template" button for a reply box. Lists the saved replies for this ticket, with
 * the ticket's fields already filled in (suggested ones first), and hands the chosen text
 * to the box. Nothing is sent: the agent edits and sends as usual.
 */
export default function TemplatePicker({
  ticketId,
  channel,
  onInsert,
}: {
  ticketId: number;
  channel: "agency" | "supplier";
  onInsert: (text: string, missing: string[]) => void;
}) {
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<FilledTemplate[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    setItems(null);
    setError(null);
    setQ("");
    api<{ templates: FilledTemplate[] }>(`/tickets/${ticketId}/templates?channel=${channel}`)
      .then((r) => setItems(r.templates))
      .catch((e: Error) => setError(e.message));
    const away = (e: MouseEvent) => box.current && !box.current.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("mousedown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("mousedown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open, ticketId, channel]);

  const needle = q.trim().toLowerCase();
  const shown = (items ?? []).filter((t) => !needle || t.name.toLowerCase().includes(needle) || t.text.toLowerCase().includes(needle));

  return (
    <div className={`tpl${open ? " open" : ""}`} ref={box}>
      <button type="button" className="btn btn-ghost btn-small" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        Insert template
      </button>
      {open && (
        <div className="tpl-pop" role="dialog" aria-label="Reply templates">
          <input autoFocus value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search templates" aria-label="Search templates" />
          {error && <p className="small tpl-error">{error}</p>}
          {!items && !error && <p className="muted small">Loading…</p>}
          {items && shown.length === 0 && <p className="muted small">{items.length ? "No template matches." : "No templates yet. A lead can add them under Admin."}</p>}
          <ul>
            {shown.map((t) => (
              <li key={t.id}>
                <button
                  type="button"
                  onClick={() => {
                    onInsert(t.text, t.missing);
                    setOpen(false);
                  }}
                >
                  <span className="tpl-name">
                    {t.name}
                    {t.suggested && <span className="tpl-badge">Suggested</span>}
                  </span>
                  <span className="tpl-preview">{t.text.replace(/\s+/g, " ").slice(0, 110)}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

/** Fields an inserted template left as [field] that are still in the text. */
export function stillMissing(text: string, missing: string[]): string[] {
  return missing.filter((f) => text.includes(`[${f}]`));
}
