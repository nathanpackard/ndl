// The frame of an app: a top bar (the app's name, or the way back and what's open), the page, and side panels.
import type { ReactNode } from "react";
import type { Pane } from "./Dock";
import { Docked } from "./Docked";
import "./theme.css";

export interface ShellProps {
  brand: ReactNode;
  /** inside something (a project, a document): the way back, and its name in place of the brand */
  back?: { href: string; label: string };
  title?: ReactNode;
  /** buttons at the right of the top bar */
  actions?: ReactNode;
  error?: string;
  onDismiss?: () => void;
  /** panels at the side (the assistant, jobs, comments); leave out for none */
  panes?: Pane[];
  dockKey?: string;
  dockInitial?: string;
  wide?: boolean;
  children: ReactNode;
}

export function AppShell({ brand, back, title, actions, error, onDismiss, panes, dockKey, dockInitial, wide, children }: ShellProps) {
  return (
    <>
      <header className="shell-bar">
        {back ? (
          <>
            <a className="shell-back" href={back.href}>
              ‹ {back.label}
            </a>
            <h1 className="shell-title">{title}</h1>
          </>
        ) : (
          <div className="shell-brand">{brand}</div>
        )}
        {actions && <div className="shell-actions">{actions}</div>}
      </header>
      {error && (
        <p className="shell-error" role="alert">
          {error}{" "}
          {onDismiss && (
            <button className="link" onClick={onDismiss}>
              Dismiss
            </button>
          )}
        </p>
      )}
      {panes?.length ? (
        <main className={`shell-main has-dock${wide ? " wide" : ""}`}>
          <Docked panes={panes} storageKey={dockKey} initial={dockInitial}>
            {children}
          </Docked>
        </main>
      ) : (
        <main className={`shell-main${wide ? " wide" : ""}`}>{children}</main>
      )}
    </>
  );
}
