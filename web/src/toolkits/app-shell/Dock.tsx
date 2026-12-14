// A rail of icons at the window's right edge, one panel open at a time beside it; the open panel's icon closes it.
import { type ReactNode, useState } from "react";
import "./theme.css";

export interface Pane {
  id: string;
  label: string;
  icon: string;
  badge?: number | string;
  content: ReactNode;
}

const stored = (key: string) => {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
};

export function Dock({ panes, initial = "", storageKey = "dock" }: { panes: Pane[]; initial?: string; storageKey?: string }) {
  const [open, setOpen] = useState(() => stored(storageKey) ?? initial);
  // a panel is made when first opened, and then kept (a conversation goes on while another panel shows)
  const [made, setMade] = useState(() => new Set([open]));
  const show = (id: string) => {
    const next = id === open ? "" : id;
    setOpen(next);
    setMade((m) => new Set(m).add(next));
    try {
      localStorage.setItem(storageKey, next);
    } catch {
      /* not remembered */
    }
  };
  return (
    <div className="shell-dock">
      {panes.map((p) =>
        made.has(p.id) ? (
          <section key={p.id} className="shell-panel" aria-label={`${p.label} panel`} hidden={p.id !== open}>
            {p.content}
          </section>
        ) : null,
      )}
      <nav className="shell-rail" aria-label="Panels">
        {panes.map((p) => (
          <button key={p.id} type="button" title={p.label} aria-label={p.label} aria-pressed={p.id === open} onClick={() => show(p.id)}>
            <span aria-hidden="true">{p.icon}</span>
            {p.badge ? <span className="shell-badge">{p.badge}</span> : null}
          </button>
        ))}
      </nav>
    </div>
  );
}
