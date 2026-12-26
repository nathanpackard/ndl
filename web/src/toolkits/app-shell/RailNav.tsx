// RailNav: the icon rail (rail.css; Bugalug's plain pages make the same markup with rail.js). One list of items, each a place (a link, aria-current) or a panel (a button, aria-expanded and
// aria-controls). Labels show for the first visits (remembered), on hover and focus, and always in the phone bottom bar. One tab stop, arrow keys move; counts are in the accessible name.
import { type ReactNode, useEffect, useRef, useState } from "react";
import "./rail.css";

export interface RailItem {
  id: string;
  label: string;
  title?: string;
  /** svg path data, one string per path */
  icon: string[];
  /** a place: a link */
  href?: string;
  /** a panel: a button that opens something beside the page */
  panel?: boolean;
  controls?: string;
  /** shown to this role only (the admin sees all); the server decides what a person may open, hiding is a courtesy */
  needs?: "creator" | "admin";
  hidden?: boolean;
  current?: boolean;
  count?: number;
  word?: string;
  note?: string;
}

export interface RailNavProps {
  items: RailItem[];
  role?: "member" | "creator" | "admin";
  label?: string;
  /** the open panel's id (controlled) */
  openId?: string | null;
  onToggle?: (id: string, open: boolean) => void;
  /** where first-visit labels are remembered (localStorage) */
  storageKey?: string;
  /** a panel the rail opens, rendered by the caller with className "app-rail-panel" */
  children?: ReactNode;
}

const VISITS = 3;
const store = {
  get: (k: string) => { try { return localStorage.getItem(k); } catch { return null; } },
  set: (k: string, v: string) => { try { localStorage.setItem(k, v); } catch { /* private window: just not remembered */ } },
};
const sees = (i: RailItem, role: string) => !i.hidden && (!i.needs || role === "admin" || (i.needs === "creator" && role === "creator"));
const nameOf = (i: RailItem) => (i.count ? `${i.label}, ${i.count} ${i.word ?? "waiting"}` : i.note ? `${i.label}, ${i.note}` : i.label);

export function RailNav({ items, role = "member", label = "Main", openId = null, onToggle, storageKey = "app.rail", children }: RailNavProps) {
  const shown = items.filter((i) => sees(i, role));
  const [labelled] = useState(() => {
    const n = parseInt(store.get(`${storageKey}.visits`) ?? "0", 10) || 0;
    store.set(`${storageKey}.visits`, String(n + 1));
    return n < VISITS;
  });
  const [stop, setStop] = useState<string | null>(null);
  const refs = useRef<Record<string, HTMLElement | null>>({});
  const active = shown.find((i) => i.id === stop) ?? shown.find((i) => i.current) ?? shown[0];
  useEffect(() => {
    if (!openId) return;
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") { onToggle?.(openId, false); refs.current[openId]?.focus(); } };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [openId, onToggle]);
  const move = (e: React.KeyboardEvent) => {
    const at = Math.max(0, shown.findIndex((i) => i.id === active?.id));
    let to: number | null = null;
    if (e.key === "ArrowDown" || e.key === "ArrowRight") to = (at + 1) % shown.length;
    else if (e.key === "ArrowUp" || e.key === "ArrowLeft") to = (at - 1 + shown.length) % shown.length;
    else if (e.key === "Home") to = 0;
    else if (e.key === "End") to = shown.length - 1;
    if (to === null || !shown.length) return;
    e.preventDefault();
    setStop(shown[to].id);
    refs.current[shown[to].id]?.focus();
  };
  return (
    <>
      <nav className={`app-rail${labelled ? " app-rail-labelled" : ""}`} aria-label={label} onKeyDown={move}>
        {shown.map((i) => {
          const common = {
            className: "app-rail-item", "aria-label": nameOf(i), title: i.title ?? i.label, tabIndex: i.id === active?.id ? 0 : -1,
            onFocus: () => setStop(i.id), "data-id": i.id,
          };
          const inner = (
            <>
              <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
                {i.icon.map((d) => <path key={d} d={d} />)}
              </svg>
              <span className="app-rail-label" aria-hidden="true">{i.label}</span>
              <span className="app-rail-badge" aria-hidden="true">{i.count ? String(i.count) : ""}</span>
            </>
          );
          return i.href ? (
            <a key={i.id} ref={(e) => { refs.current[i.id] = e; }} href={i.href} aria-current={i.current ? "page" : undefined} {...common}>{inner}</a>
          ) : (
            <button key={i.id} ref={(e) => { refs.current[i.id] = e; }} type="button" aria-expanded={openId === i.id} aria-controls={i.controls} onClick={() => onToggle?.(i.id, openId !== i.id)} {...common}>{inner}</button>
          );
        })}
      </nav>
      {children}
    </>
  );
}
