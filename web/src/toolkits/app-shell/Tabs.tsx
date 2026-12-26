// Tabs: the one tab look (tabs.css; Bugalug's plain pages make the same classes with tabs.js). Controlled: the page holds the selected id.
import { type KeyboardEvent, useRef } from "react";
import "./tabs.css";

export interface TabItem {
  id: string;
  label: string;
  title?: string;
  /** a count or a short status shown on the tab */
  badge?: number | string;
  /** the full words of the badge, read out by screen readers and shown on hover */
  badgeFull?: string;
  needsYou?: boolean;
  controls?: string;
}

export function Tabs({ tabs, value, onChange, label }: { tabs: TabItem[]; value: string; onChange: (id: string) => void; label?: string }) {
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});
  const keys = (e: KeyboardEvent) => {
    const at = tabs.findIndex((t) => t.id === value);
    let to = -1;
    if (e.key === "ArrowRight" || e.key === "ArrowDown") to = (at + 1) % tabs.length;
    else if (e.key === "ArrowLeft" || e.key === "ArrowUp") to = (at + tabs.length - 1) % tabs.length;
    else if (e.key === "Home") to = 0;
    else if (e.key === "End") to = tabs.length - 1;
    if (to < 0) return;
    e.preventDefault();
    onChange(tabs[to].id);
    refs.current[tabs[to].id]?.focus();
  };
  return (
    <div className="app-tabs" role="tablist" aria-label={label} onKeyDown={keys}>
      {tabs.map((t) => {
        const on = t.id === value;
        const full = t.badgeFull && String(t.badgeFull) !== String(t.badge) ? t.badgeFull : "";
        return (
          <button key={t.id} ref={(el) => { refs.current[t.id] = el; }} type="button" role="tab" className={`app-tab${on ? " on" : ""}`} aria-selected={on}
            aria-controls={t.controls} tabIndex={on ? 0 : -1} title={t.title} onClick={() => onChange(t.id)}>
            {t.label}
            {t.badge !== undefined && t.badge !== "" && t.badge !== 0 && (
              <span className={`app-tab-badge${t.needsYou ? " needs-you" : ""}`} title={full || String(t.badge)}>
                {t.badge}
                {full && <span className="app-tab-sr"> ({full})</span>}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}
