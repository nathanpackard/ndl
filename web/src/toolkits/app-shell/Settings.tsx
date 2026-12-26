// Settings pieces: the few things every app's Settings, Account and Sharing screens re-build. Presentation only: each takes
// what to show as props (the app fetches it from its own typed API) and never decides who may do what. The host and the app's
// server enforce that; a control left out or disabled here is a courtesy, never the rule (docs/shared-settings-design.md).
import { type ReactNode, useId } from "react";
import "./settings.css";

/** Who may change a thing. "owner" owns the data it is about; "creator" made the app; "member" is anyone signed in. */
export type Who = "owner" | "creator" | "admin" | "member";

const WHO_WORDS: Record<Who, string> = {
  owner: "Only you",
  creator: "Only the app's creator",
  admin: "Only this computer's admin",
  member: "Anyone signed in",
};

/** A small badge saying who may change what is next to it. `you` says whether the person looking is one of them (shown as "you can"). */
export function WhoBadge({ who, you }: { who: Who; you?: boolean }) {
  const words = WHO_WORDS[who];
  return (
    <span className={`set-who${you === false ? " set-who-not" : ""}`} title={you === undefined ? words : you ? `${words}: that is you` : `${words}: that is not you`}>
      {words}
      {you === false && <span className="set-sr"> (not you)</span>}
    </span>
  );
}

export interface SettingsSectionProps {
  title: string;
  /** one plain sentence under the title */
  intro?: string;
  who?: Who;
  /** whether the person looking may change it; false leaves the controls shown but off, with `why` (the server refuses it either way) */
  canChange?: boolean;
  /** why it is off, in words */
  why?: string;
  /** a status line (aria-live), e.g. "Saved." */
  status?: string;
  children?: ReactNode;
}

/** One titled card in a Settings page. */
export function SettingsSection({ title, intro, who, canChange = true, why, status, children }: SettingsSectionProps) {
  const id = useId();
  return (
    <section className="set-section card" aria-labelledby={id}>
      <header className="set-head">
        <h2 id={id}>{title}</h2>
        {who && <WhoBadge who={who} you={canChange} />}
      </header>
      {intro && <p className="muted">{intro}</p>}
      {!canChange && why && <p className="muted" role="note">{why}</p>}
      <fieldset className="set-body" disabled={!canChange}>{children}</fieldset>
      <p className="set-status" role="status">{status ?? ""}</p>
    </section>
  );
}

/** The page around the sections. A div, not <main>: the app shell already supplies the one main landmark. */
export function SettingsPage({ title = "Settings", children }: { title?: string; children?: ReactNode }) {
  return (
    <div className="set-page">
      <h1>{title}</h1>
      {children}
    </div>
  );
}

export interface MeterProps {
  label: string;
  used: number;
  /** null: no limit set */
  limit: number | null;
  /** how a number is shown ("3 MB", "120 credits"); default the plain number */
  format?: (n: number) => string;
  /** e.g. "this month" */
  per?: string;
}

/** What is used and what is left of an allowance. Never alarming colour alone: the words say it. */
export function Meter({ label, used, limit, format = String, per }: MeterProps) {
  const has = limit !== null && limit > 0;
  const share = has ? Math.min(1, used / (limit as number)) : 0;
  const left = has ? Math.max(0, (limit as number) - used) : null;
  const words = limit === null ? `${format(used)} used, no limit set` : `${format(left as number)} left of ${format(limit)}${per ? ` ${per}` : ""}`;
  return (
    <div className="set-meter">
      <span>{label}</span>
      <progress max={1} value={has ? share : 0} aria-label={label} aria-valuetext={words} hidden={!has} className={share >= 1 ? "full" : share >= 0.9 ? "near" : ""} />
      <span className="muted">{words}</span>
    </div>
  );
}

export interface KeepsRow {
  /** what it is, in the person's words */
  label: string;
  /** bytes, or null when not known (shown as "unknown", never guessed) */
  bytes: number | null;
  /** a measure cut short is "at least" */
  complete?: boolean;
  note?: string;
}

export function sizeWords(bytes: number | null, complete = true): string {
  if (bytes === null) return "unknown";
  const units = ["bytes", "KB", "MB", "GB", "TB"];
  let n = bytes, i = 0;
  while (n >= 1024 && i < units.length - 1) { n /= 1024; i++; }
  const text = i === 0 ? `${n} bytes` : `${n >= 10 ? Math.round(n) : Math.round(n * 10) / 10} ${units[i]}`;
  return complete ? text : `at least ${text}`;
}

/** "What this app keeps": each thing and how much room it takes. */
export function KeepsCard({ rows, title = "What this app keeps", room }: { rows: KeepsRow[]; title?: string; room?: string }) {
  return (
    <SettingsSection title={title} intro={room}>
      <ul className="set-keeps">
        {rows.map((r) => (
          <li key={r.label}>
            <span>{r.label}{r.note && <small className="muted"> {r.note}</small>}</span>
            <span className="muted">{sizeWords(r.bytes, r.complete !== false)}</span>
          </li>
        ))}
        {!rows.length && <li className="muted">Nothing yet.</li>}
      </ul>
    </SettingsSection>
  );
}
