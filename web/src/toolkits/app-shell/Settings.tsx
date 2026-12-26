// Settings pieces: the few things every app's Settings, Account and Sharing screens re-build. Presentation only: each takes
// what to show as props (the app fetches it from its own typed API) and never decides who may do what. The host and the app's
// server enforce that; a control left out or disabled here is a courtesy, never the rule (docs/shared-settings-design.md).
import { type ReactNode, useId } from "react";
import { amount, leftWords, NO_RESET_LINE, type Unit } from "./units";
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

/** Every meter says what period it counts over and when it resets (the host's words: `period`, `resets_at`, `reset`, `no_reset` of `/api/me/usage`),
 *  or says outright that it never resets (a level, like what you keep). A meter without one or the other does not compile. */
export type MeterWindow =
  | { period: string; resetsAt: number | null; reset?: string; noReset?: false }
  | { period: string; resetsAt?: null; reset?: string; noReset: true };

export interface MeterBase {
  label: string;
  used: number;
  /** null: no limit set */
  limit: number | null;
  /** what the numbers count: shown in a person's own units ("1.2 GB", "27 min", "$24.00", "186"); the host's `unit` of `/api/me/usage` */
  unit?: Unit;
}
export type MeterProps = MeterBase & MeterWindow;

export const NO_RESET = "no reset: it is how much you keep";

/** The reset in words: the host's own (`reset`), else the moment it resets, else that it never does. */
export function resetWords({ resetsAt, reset, noReset }: { resetsAt?: number | null; reset?: string; noReset?: boolean }): string {
  if (reset) return reset;
  if (noReset) return NO_RESET;
  return resetsAt ? `resets ${new Date(resetsAt * 1000).toLocaleString([], { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" })}` : "resets with your next use";
}

/** What is used and what is left of an allowance, with its period and reset: "186 of 200 left this month, resets 1 January." Never alarming colour alone: the words say it. */
export function Meter({ label, used, limit, unit = "count", period, resetsAt, reset, noReset }: MeterProps) {
  const has = limit !== null && limit > 0;
  const share = has ? Math.min(1, used / (limit as number)) : 0;
  const left = limit !== null ? Math.max(0, limit - used) : null;
  const window = noReset ? { noReset: true as const, reset: resetWords({ reset, noReset }) } : { noReset: false as const, words: `${period}, ${resetWords({ resetsAt, reset })}` };
  const words = leftWords(left, limit, window, unit, used);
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
  const text = amount(bytes, "bytes");
  return complete ? text : `at least ${text}`;
}

/** "What this app keeps": each thing and how much room it takes. */
export function KeepsCard({ rows, title = "What this app keeps", room }: { rows: KeepsRow[]; title?: string; room?: string }) {
  return (
    <SettingsSection title={title} intro={`${room ? `${room} ` : ""}${NO_RESET_LINE}`}>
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
