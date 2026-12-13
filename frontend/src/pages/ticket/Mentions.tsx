import { useRef, useState, type KeyboardEvent, type ReactNode, type RefObject } from "react";
import { useApi } from "../../api/client";
import type { StaffMember } from "../../api/types";

const MAX_SHOWN = 6;

interface Query {
  start: number; // index of the "@"
  text: string; // what was typed after it
}

/** "@ai" right before the cursor, at the start or after a space. */
export function mentionQuery(value: string, caret: number): Query | null {
  const m = value.slice(0, caret).match(/(?:^|\s)@([^\s@]{0,30})$/);
  return m ? { start: caret - m[1].length - 1, text: m[1] } : null;
}

/** Staff whose name, or any word of it, starts with what was typed. */
export function matchStaff(staff: StaffMember[], typed: string): StaffMember[] {
  const q = typed.toLowerCase();
  return staff
    .filter((s) => {
      const name = s.name.toLowerCase();
      return name.startsWith(q) || name.split(/[\s()]+/).some((w) => w.startsWith(q));
    })
    .slice(0, MAX_SHOWN);
}

/**
 * Structured @mentions for the internal note box. Picking someone writes "@<name> " into the text
 * and remembers their id; on send, only people still named in the text are mentioned.
 */
export function useMentions(enabled: boolean, body: string, setBody: (b: string) => void, area: RefObject<HTMLTextAreaElement | null>) {
  const staff = useApi<StaffMember[]>(enabled ? "/staff" : null);
  const [query, setQuery] = useState<Query | null>(null);
  const [active, setActive] = useState(0);
  const [picked, setPicked] = useState<StaffMember[]>([]);
  const listId = useRef(`mentions-${Math.random().toString(36).slice(2)}`).current;
  const matches = enabled && query && staff.data ? matchStaff(staff.data, query.text) : [];

  const track = (value: string, caret: number) => {
    if (!enabled) return;
    setQuery(mentionQuery(value, caret));
    setActive(0);
  };

  const pick = (s: StaffMember) => {
    const el = area.current;
    if (!query || !el) return;
    const caret = el.selectionStart;
    const insert = `@${s.name} `;
    setBody(body.slice(0, query.start) + insert + body.slice(caret));
    setPicked((p) => (p.some((x) => x.id === s.id) ? p : [...p, s]));
    setQuery(null);
    const pos = query.start + insert.length;
    window.requestAnimationFrame(() => {
      el.focus();
      el.setSelectionRange(pos, pos);
    });
  };

  /** Handles the picker's keys; returns true when it used the key. */
  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>): boolean => {
    if (!matches.length) return false;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      setActive((i) => (i + (e.key === "ArrowDown" ? 1 : matches.length - 1)) % matches.length);
      return true;
    }
    if ((e.key === "Enter" && !e.metaKey && !e.ctrlKey) || e.key === "Tab") {
      e.preventDefault();
      pick(matches[Math.min(active, matches.length - 1)]);
      return true;
    }
    if (e.key === "Escape") {
      e.preventDefault();
      setQuery(null);
      return true;
    }
    return false;
  };

  const ids = () => picked.filter((s) => body.includes(`@${s.name}`)).map((s) => s.id);
  const reset = () => {
    setPicked([]);
    setQuery(null);
  };

  const textareaProps = matches.length
    ? {
        "aria-expanded": true,
        "aria-controls": listId,
        "aria-activedescendant": `${listId}-${matches[Math.min(active, matches.length - 1)].id}`,
        "aria-autocomplete": "list" as const,
      }
    : {};

  const list = matches.length ? (
    <ul className="mention-list" role="listbox" id={listId} aria-label="Mention someone">
      {matches.map((s, i) => (
        <li
          key={s.id}
          id={`${listId}-${s.id}`}
          role="option"
          aria-selected={i === active}
          className={i === active ? "on" : ""}
          onMouseDown={(e) => {
            e.preventDefault(); // keep focus in the textarea
            pick(s);
          }}
        >
          {s.name} <span className="muted small">{s.role === "em" ? "Escalation Manager" : s.role === "lead" ? "Ops lead" : "Agent"}</span>
        </li>
      ))}
    </ul>
  ) : null;

  return { staff: staff.data ?? [], track, onKeyDown, ids, reset, list, textareaProps };
}

/** A note's text with its @mentions highlighted. */
export function withMentions(body: string, mentioned: number[], staff: StaffMember[]): ReactNode {
  const names = staff.filter((s) => mentioned.includes(s.id)).map((s) => `@${s.name}`);
  if (!names.length) return body;
  const escaped = names.sort((a, b) => b.length - a.length).map((n) => n.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const parts = body.split(new RegExp(`(${escaped.join("|")})`, "g"));
  return parts.map((part, i) => (names.includes(part) ? <mark key={i} className="mention">{part}</mark> : part));
}
