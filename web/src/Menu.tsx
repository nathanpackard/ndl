// The menu bar, and the dialogs boxes open in.
import { useEffect, useRef, useState, type ReactNode } from "react";

export interface Item {
  label?: string;
  run?: () => void;
  items?: Item[];
  checked?: boolean;
  disabled?: boolean;
  hint?: string; // why it is off, shown on hover
  shortcut?: string;
  rule?: boolean;
}

export interface MenuSpec {
  title: string;
  items: Item[];
}

function Entries({ items, close }: { items: Item[]; close: () => void }) {
  return (
    <ul className="menu-list" role="menu">
      {items.map((item, i) =>
        item.rule ? (
          <hr key={i} />
        ) : (
          <li key={i} className={item.items ? "has-sub" : ""} role="none">
            <button
              role="menuitem"
              title={item.disabled ? item.hint : undefined}
              disabled={item.disabled || (!item.run && !item.items)}
              onClick={() => {
                if (item.items) return;
                close();
                item.run?.();
              }}
            >
              <span className="tick">{item.checked ? "✓" : ""}</span>
              <span className="label">{item.label}</span>
              <span className="short">{item.items ? "▸" : item.shortcut}</span>
            </button>
            {item.items && <Entries items={item.items} close={close} />}
          </li>
        ),
      )}
    </ul>
  );
}

export function MenuBar({ menus }: { menus: MenuSpec[] }) {
  const [open, setOpen] = useState<number | null>(null);
  const bar = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (open === null) return;
    const away = (e: MouseEvent) => !bar.current?.contains(e.target as Node) && setOpen(null);
    const key = (e: KeyboardEvent) => e.key === "Escape" && setOpen(null);
    window.addEventListener("mousedown", away);
    window.addEventListener("keydown", key);
    return () => {
      window.removeEventListener("mousedown", away);
      window.removeEventListener("keydown", key);
    };
  }, [open]);
  return (
    <nav className="menubar" ref={bar} role="menubar">
      {menus.map((m, i) => (
        <div key={m.title} className={`menu${open === i ? " open" : ""}`}>
          <button role="menuitem" aria-haspopup="menu" aria-expanded={open === i} onClick={() => setOpen(open === i ? null : i)} onMouseEnter={() => open !== null && setOpen(i)}>
            {m.title}
          </button>
          {open === i && <Entries items={m.items} close={() => setOpen(null)} />}
        </div>
      ))}
    </nav>
  );
}

/** A box over the editor. A modal one dims what's behind; a floating one leaves it usable. */
export function Dialog({ title, onClose, children, floating, wide }: { title: string; onClose: () => void; children: ReactNode; floating?: boolean; wide?: boolean }) {
  useEffect(() => {
    const key = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [onClose]);
  return (
    <div className={floating ? "dialog-float" : "dialog-back"} onMouseDown={(e) => !floating && e.target === e.currentTarget && onClose()}>
      <div className={`dialog${wide ? " wide" : ""}`} role="dialog" aria-label={title}>
        <header>
          <strong>{title}</strong>
          <button className="x" aria-label="Close" onClick={onClose}>×</button>
        </header>
        <div className="dialog-body">{children}</div>
      </div>
    </div>
  );
}
