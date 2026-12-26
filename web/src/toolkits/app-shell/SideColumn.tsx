// SideColumn: the left column every app and Bugalug's own pages share: a Menu tab (the places), an assistant tab (children), collapse/expand remembered under the caller's key,
// and on a phone a bottom bar that opens it as a sheet (Escape closes). The same classes and rules as sidecolumn.js, which builds it for Bugalug's plain pages.
import { type ReactNode, useEffect, useId, useState } from "react";
import { Nav, type Place } from "./Nav";
import { Tabs } from "./Tabs";
import "./tabs.css";
import "./sidecolumn.css";

export interface SideColumnProps {
  places: Place[];
  admin?: boolean;
  /** the place you are on (its href): marked aria-current */
  current?: string;
  /** where open/closed is remembered (localStorage); a different key per app */
  storageKey: string;
  label?: string;
  /** the second tab: the assistant (or any panel) */
  assistant?: { label: string; title?: string; children: ReactNode };
}

const PHONE = "(max-width: 700px)";
const store = {
  get: (k: string) => { try { return localStorage.getItem(k); } catch { return null; } },
  set: (k: string, v: string) => { try { localStorage.setItem(k, v); } catch { /* private window: just not remembered */ } },
};

function usePhone() {
  const query = () => (typeof window !== "undefined" && window.matchMedia ? window.matchMedia(PHONE) : null);
  const [phone, setPhone] = useState(() => !!query()?.matches);
  useEffect(() => {
    const m = query();
    if (!m) return;
    const on = () => setPhone(m.matches);
    m.addEventListener("change", on);
    return () => m.removeEventListener("change", on);
  }, []);
  return phone;
}

export function SideColumn({ places, admin, current, storageKey, label = "Menu", assistant }: SideColumnProps) {
  const id = useId();
  const phone = usePhone();
  const [deskOpen, setDeskOpen] = useState(() => store.get(storageKey) !== "closed");
  const [sheetOpen, setSheetOpen] = useState(false);
  const [tab, setTab] = useState<"menu" | "assistant">("menu");
  const shown = phone ? sheetOpen : deskOpen;
  const open = (on: boolean) => {
    if (phone) setSheetOpen(on);
    else { setDeskOpen(on); store.set(storageKey, on ? "open" : "closed"); }
  };
  useEffect(() => {
    if (!(phone && sheetOpen)) return;
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setSheetOpen(false); };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [phone, sheetOpen]);
  const tabs = [{ id: "menu", label, title: "The places" }, ...(assistant ? [{ id: "assistant", label: assistant.label, title: assistant.title }] : [])];
  const bar = (which: "menu" | "assistant") => () => { if (sheetOpen && tab === which) setSheetOpen(false); else { setTab(which); setSheetOpen(true); } };
  return (
    <>
      {!phone && !deskOpen && <button type="button" className="btn app-side-toggle" aria-expanded={false} aria-controls={id} onClick={() => open(true)}>{label}</button>}
      <aside id={id} className="app-side" hidden={!shown} role={phone ? "dialog" : "complementary"} aria-label={assistant ? `${label} and ${assistant.label}` : label}>
        <div className="app-side-head">
          <Tabs tabs={tabs} value={tab} onChange={(t) => setTab(t as "menu" | "assistant")} label={assistant ? `${label} and ${assistant.label}` : label} />
          <button type="button" className="btn app-side-hide" aria-label={`Hide the ${label.toLowerCase()}`} onClick={() => open(false)}>Hide</button>
        </div>
        <div className="app-side-pane" role="tabpanel" hidden={tab !== "menu"}><Nav places={places} current={current} admin={admin} /></div>
        {assistant && <div className="app-side-pane" role="tabpanel" hidden={tab !== "assistant"}>{assistant.children}</div>}
      </aside>
      {phone && (
        <div className="app-side-bar" role="toolbar" aria-label={assistant ? `${label} and ${assistant.label}` : label}>
          <button type="button" className="btn" aria-controls={id} aria-expanded={sheetOpen && tab === "menu"} onClick={bar("menu")}>{label}</button>
          {assistant && <button type="button" className="btn" aria-controls={id} aria-expanded={sheetOpen && tab === "assistant"} onClick={bar("assistant")}>{assistant.label}</button>}
        </div>
      )}
    </>
  );
}
