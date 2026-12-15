import { createContext, useCallback, useContext, useEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type ReactNode } from "react";

/**
 * Keyboard shortcuts. Pages register their keys with a label; one window listener runs them,
 * and the "?" dialog lists whatever is registered right now, so the list can't drift.
 *
 * Plain keys never fire while you type in a field, while Cmd, Ctrl or Alt is held, or while a
 * dialog is open. "mod+k" means Cmd+K on a Mac and Ctrl+K elsewhere, and works from anywhere.
 */

export type ShortcutGroup = "Anywhere" | "Queue" | "Ticket";
const GROUPS: ShortcutGroup[] = ["Anywhere", "Queue", "Ticket"];

export interface Shortcut {
  keys: string[]; // e.g. ["j"], ["o", "Enter"], ["mod+k"]
  label: string;
  run: () => void;
}

interface Registered extends Shortcut {
  group: ShortcutGroup;
}

interface ShortcutState {
  register: (id: symbol, list: Registered[]) => void;
  unregister: (id: symbol) => void;
  openHelp: () => void;
}

const ShortcutContext = createContext<ShortcutState>({ register: () => {}, unregister: () => {}, openHelp: () => {} });

const IS_MAC = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);

export function keyLabel(key: string): string {
  if (key === "mod+k") return IS_MAC ? "⌘K" : "Ctrl+K";
  if (key === "mod+Enter") return IS_MAC ? "⌘Enter" : "Ctrl+Enter";
  return key;
}

function isTyping(target: EventTarget | null): boolean {
  return target instanceof Element && !!target.closest("input, textarea, select, [contenteditable]:not([contenteditable='false'])");
}

/** Enter on a link, button or tab already does something; leave it alone. */
function isControl(target: EventTarget | null): boolean {
  return target instanceof Element && !!target.closest("a, button, summary, [role='tab'], [role='radio']");
}

function matches(key: string, e: KeyboardEvent): boolean {
  if (key.startsWith("mod+")) {
    const want = key.slice(4);
    return (e.metaKey || e.ctrlKey) && !e.altKey && e.key.toLowerCase() === want.toLowerCase();
  }
  if (e.metaKey || e.ctrlKey || e.altKey) return false;
  if (isTyping(e.target)) return false;
  if (key === "Enter" && isControl(e.target)) return false;
  return e.key === key;
}

export function ShortcutProvider({ children }: { children: ReactNode }) {
  const registry = useRef(new Map<symbol, Registered[]>());
  const [help, setHelp] = useState(false);

  const register = useCallback((id: symbol, list: Registered[]) => {
    registry.current.set(id, list); // an update keeps its place, so the first page to register stays first
  }, []);
  const unregister = useCallback((id: symbol) => {
    registry.current.delete(id);
  }, []);
  const openHelp = useCallback(() => setHelp(true), []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.isComposing) return;
      if (document.querySelector("[role='dialog'][aria-modal='true']")) return; // the dialog handles its own keys
      if (e.key === "?" && !e.metaKey && !e.ctrlKey && !e.altKey && !isTyping(e.target)) {
        e.preventDefault();
        setHelp(true);
        return;
      }
      // The most recently registered handler wins when two pages claim the same key.
      const all = [...registry.current.values()].flat().reverse();
      const hit = all.find((s) => s.keys.some((k) => matches(k, e)));
      if (!hit) return;
      e.preventDefault(); // so the key isn't also typed into a box the shortcut just focused
      hit.run();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <ShortcutContext.Provider value={{ register, unregister, openHelp }}>
      {children}
      {help && <ShortcutHelp list={[...registry.current.values()].flat()} onClose={() => setHelp(false)} />}
    </ShortcutContext.Provider>
  );
}

/** Register keys for as long as the calling component is on screen (and `enabled`). */
export function useShortcuts(group: ShortcutGroup, list: Shortcut[], enabled = true) {
  const { register, unregister } = useContext(ShortcutContext);
  const id = useRef(Symbol(group));
  const latest = useRef(list);
  latest.current = list;
  const signature = list.map((s) => `${s.keys.join(",")}:${s.label}`).join("|");
  useEffect(() => {
    if (!enabled) return;
    const key = id.current;
    // Run through `latest` so handlers always see the current render's state.
    register(
      key,
      latest.current.map((s, i) => ({ ...s, group, run: () => latest.current[i]?.run() })),
    );
    return () => unregister(key);
  }, [enabled, group, signature, register, unregister]);
}

export function useOpenShortcutHelp(): () => void {
  return useContext(ShortcutContext).openHelp;
}

/** Cmd+Enter (Ctrl+Enter) sends the form a reply box sits in; Esc leaves the box. */
export function composerKeys(e: ReactKeyboardEvent<HTMLTextAreaElement>) {
  if ((e.metaKey || e.ctrlKey) && e.key === "Enter") {
    e.preventDefault();
    e.currentTarget.form?.requestSubmit();
  } else if (e.key === "Escape") {
    e.currentTarget.blur();
  }
}

function ShortcutHelp({ list, onClose }: { list: Registered[]; onClose: () => void }) {
  const closeRef = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const before = document.activeElement as HTMLElement | null;
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" || e.key === "?") {
        e.preventDefault();
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      before?.focus?.();
    };
  }, [onClose]);

  const groups = GROUPS.map((g) => ({
    group: g,
    rows: [
      ...(g === "Anywhere" ? [{ keys: ["?"], label: "Show this list" }] : []),
      ...list.filter((s) => s.group === g),
      ...(g === "Ticket" && list.some((s) => s.group === "Ticket")
        ? [
            { keys: ["mod+Enter"], label: "Send from a reply or note box" },
            { keys: ["Esc"], label: "Leave the box, so letter keys work again" },
          ]
        : []),
    ],
  })).filter((g) => g.rows.length > 0);

  return (
    <div className="modal-backdrop" role="presentation" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="modal shortcut-help" role="dialog" aria-modal="true" aria-labelledby="shortcut-help-title">
        <div className="modal-head">
          <h2 id="shortcut-help-title">Keyboard shortcuts</h2>
          <button ref={closeRef} type="button" className="btn btn-small btn-ghost" onClick={onClose}>
            Close
          </button>
        </div>
        <p className="muted small">Letter keys work when the cursor is not in a text box.</p>
        {groups.map(({ group, rows }) => (
          <section key={group}>
            <h3>{group === "Ticket" ? "On a ticket" : group === "Queue" ? "In a queue" : "Anywhere"}</h3>
            <dl>
              {rows.map((r) => (
                <div key={r.keys.join() + r.label} className="shortcut-row">
                  <dt>
                    {r.keys.map((k, i) => (
                      <span key={k}>
                        {i > 0 && <span className="muted"> or </span>}
                        <kbd>{keyLabel(k)}</kbd>
                      </span>
                    ))}
                  </dt>
                  <dd>{r.label}</dd>
                </div>
              ))}
            </dl>
          </section>
        ))}
      </div>
    </div>
  );
}
