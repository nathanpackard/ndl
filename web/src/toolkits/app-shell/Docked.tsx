// A page with side panels beside it: for a page that owns what its panels show (AppShell's `panes` uses this too).
import type { ReactNode } from "react";
import { Dock, type Pane } from "./Dock";
import "./theme.css";

export function Docked({ panes, storageKey, initial, children }: { panes: Pane[]; storageKey?: string; initial?: string; children: ReactNode }) {
  return (
    <div className="shell-docked">
      <div className="shell-page">{children}</div>
      <aside className="shell-side">
        <Dock panes={panes} storageKey={storageKey} initial={initial} />
      </aside>
    </div>
  );
}
