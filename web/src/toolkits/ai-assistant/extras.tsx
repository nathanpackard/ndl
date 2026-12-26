// What's beside the conversation in the panel: earlier conversations, what the assistant is told, the rules,
// helpers and skills it works from, and keeping what was learned.
import { useCallback, useEffect, useState } from "react";
import { type Action, instructions } from "./actions";
import { type assistantClient, type ConversationView, type Overview, problem, type Team } from "./client";
import type { components } from "./schema";

type Api = ReturnType<typeof assistantClient>;
type Files = components["schemas"]["GuidanceFiles"];
type File = components["schemas"]["Guidance"];
type Kind = File["kind"] & ("rules" | "agent" | "skill");
type Doc = Files["documents"][number];

const DAY = 86400;
const when = (t: number, now: number) => {
  const d = Math.floor(now / DAY) - Math.floor(t / DAY);
  return d <= 0 ? "Today" : d === 1 ? "Yesterday" : d < 7 ? "This week" : "Older";
};

/** The conversations, as one drop-down: "＋ New conversation" first, then the earlier ones grouped by when, newest first. The current one is selected. */
export function History({ past, modes, current, onOpen, onNew, onFocus }: { past: Overview["conversations"]; modes: Record<string, string>; current?: string;
                         onOpen: (id: string) => void; onNew: () => void; onFocus?: () => void }) {
  const first = Object.keys(modes)[0];
  const now = Date.now() / 1000;
  const groups = ["Today", "Yesterday", "This week", "Older"].map((g) => [g, past.filter((c) => when(c.updated ?? c.created ?? 0, now) === g)] as const);
  const clock = (t?: number | null) => (t ? new Date(t * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "");
  return (
    <select className="ai-earlier" aria-label="Conversations" title="Conversations: start a new one, or reopen an earlier one (newest first)"
      value={current && past.some((c) => c.id === current) ? current : current ? "current" : ""} onFocus={onFocus} onMouseDown={onFocus}
      onChange={(e) => (e.target.value ? onOpen(e.target.value) : onNew())}>
      <option value="">＋ New conversation</option>
      {current && !past.some((c) => c.id === current) && <option value="current">This conversation</option>}
      {groups.map(([g, list]) => list.length > 0 && (
        <optgroup key={g} label={g}>
          {list.map((c) => (
            <option key={c.id} value={c.id}>
              {clock(c.updated ?? c.created)} · {c.mode && c.mode !== first && modes[c.mode] ? `[${modes[c.mode]}] ` : ""}{(c.title || "Untitled").slice(0, 50)} ({c.turns})
            </option>
          ))}
        </optgroup>
      ))}
    </select>
  );
}

/** The settings tab "What's sent": what each message carries besides the person's words, with a switch for each and the preview. */
export function Sent({ api, looking, actions, carries, guidance, canChange, open, onChanged }: { api: Api; looking: string; actions: Action[]; carries: Record<string, boolean>;
                       guidance: boolean; canChange: boolean; open: Record<string, boolean>; onChanged: () => void }) {
  const can = instructions(actions);
  const [error, setError] = useState("");
  const flip = async (k: string, on: boolean) => {
    const { error } = await api.PUT("/api/assistant/settings", { body: { told: { [k]: on } } });
    if (error) setError(problem(error));
    else { setError(""); onChanged(); }
  };
  return (
    <div className="ai-pane" aria-label="What’s sent">
      <p className="ai-muted ai-small">
        Besides your words, each message carries these. Switch one off to send less (cheaper, more private).
        {guidance ? " The guidance files and the project’s own files can still be read." : ""}
      </p>
      {Object.entries(TOLD_PARTS).map(([k, [label, why]]) => (
        <div key={k}>
          <label className="ai-check"><input type="checkbox" checked={carries[k] ?? true} disabled={!canChange || open[k] === false} onChange={(e) => flip(k, e.target.checked)} /> {label} <span className="ai-muted ai-small">({why})</span>{open[k] === false && <span className="ai-muted ai-small"> · fixed by the app</span>}</label>
          {carries[k] && k === "context" && <pre>{looking || "Nothing right now."}</pre>}
          {carries[k] && k === "news" && <p className="ai-muted ai-small">Added when you send, if anything changed that it can’t have seen.</p>}
          {carries[k] && k === "actions" && (can ? <pre>{can}</pre> : <p className="ai-muted ai-small">This page offers none.</p>)}
        </div>
      ))}
      {error && <p className="ai-error">{error}</p>}
    </div>
  );
}

export const TOLD_PARTS: Record<string, [string, string]> = {
  context: ["What you’re looking at", "the page, selection or section you have open"],
  news: ["What changed since its last answer", "your own edits and anything else the app noticed"],
  actions: ["What it may suggest doing", "the buttons the page lets it offer"],
};

const TITLES: Record<string, string> = { rules: "Standing rules", agent: "Helpers", skill: "Skills" };
const STARTERS: Record<Kind, (name: string) => string> = {
  rules: () => "Write what it should always keep to.\n",
  agent: (name) => `---\nname: ${name}\ndescription: When to use this helper.\ntools: Read, Grep, Glob\n---\n\nHow it should do the job.\n`,
  skill: (name) => `---\nname: ${name}\ndescription: When this know-how is needed.\n---\n\nThe steps to follow.\n`,
};

/** A GitHub link to a SKILL.md as the raw file's address (the page may fetch it directly), or null. */
export function rawSkillUrl(link: string): string | null {
  let u: URL;
  try { u = new URL(link.trim()); } catch { return null; }
  if (u.protocol !== "https:") return null;
  if (u.hostname === "raw.githubusercontent.com") return u.href;
  const m = u.hostname === "github.com" ? u.pathname.match(/^\/([^/]+)\/([^/]+)\/blob\/(.+)$/) : null;
  return m ? `https://raw.githubusercontent.com/${m[1]}/${m[2]}/${m[3]}` : null;
}

/** Bring a skill in from a file on this computer or a GitHub link; what comes is put in the box to be checked before it is kept. */
function SkillSource({ onText, onError }: { onText: (text: string) => void; onError: (message: string) => void }) {
  const [link, setLink] = useState("");
  const fetchIt = async () => {
    const raw = rawSkillUrl(link);
    if (!raw) return onError("Use a link to the SKILL.md file itself on GitHub (github.com/…/blob/…/SKILL.md).");
    try {
      const r = await fetch(raw);
      if (!r.ok) throw new Error(String(r.status));
      onText(await r.text());
    } catch {
      onError("That link couldn’t be read. Open it, copy the text and paste it above.");
    }
  };
  return (
    <div className="ai-row">
      <input type="file" accept=".md,.txt" aria-label="Choose a SKILL.md file" onChange={async (e) => { const f = e.target.files?.[0]; if (f) onText(await f.text()); }} />
      <input type="url" aria-label="GitHub link" placeholder="https://github.com/…/SKILL.md" value={link} onChange={(e) => setLink(e.target.value)} style={{ flex: 1 }} />
      <button onClick={fetchIt}>Fetch</button>
    </div>
  );
}

type Piece = NonNullable<Doc["pieces"]>[number];

/** A document as rules and paragraphs changed one at a time, in plain words: the app writes the Markdown (a heading, a list or a
 *  file's header can't be broken by what is typed). Parts that must stay as they are are shown locked. */
function Pieces({ api, doc, canChange, onDoc, onClose }: { api: Api; doc: Doc; canChange: boolean; onDoc: (files: Files) => void; onClose: () => void }) {
  const pieces: Piece[] = doc.pieces ?? [];
  const [at, setAt] = useState<{ i: number; op: "change" | "add" } | null>(null);
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const send = async (body: components["schemas"]["PieceChange"]) => {
    const { data, error } = await api.PUT("/api/assistant/documents/{name}/piece", { params: { path: { name: doc.name } }, body });
    if (!data) return setError(problem(error));
    setError(""); setAt(null); onDoc(data);
  };
  const what = (p: Piece) => (p.kind === "item" ? "rule" : "paragraph");
  const editor = (i: number) => at && at.i === i && (
    <div className="ai-piece-edit">
      <textarea aria-label={at.op === "add" ? "The new one" : "Its text"} rows={3} autoFocus value={text} placeholder={at.op === "add" ? "Write it in plain words" : ""} onChange={(e) => setText(e.target.value)} />
      <div className="ai-row">
        <button className="ai-primary" onClick={() => send({ op: at.op, index: i, old: i >= 0 ? pieces[i].text : null, new: text,
          kind: !pieces.length ? "item" : undefined })}>{at.op === "add" ? "Add" : "Save"}</button>
        <button onClick={() => setAt(null)}>Cancel</button>
        <span className="ai-muted ai-small">Plain text: the app takes care of the formatting.</span>
      </div>
    </div>
  );
  return (
    <div className="ai-banner ai-pane" aria-label="Guidance">
      <div className="ai-row"><strong>{doc.label}</strong> <span className="ai-muted">{doc.file}</span><span className="ai-spacer" /><button className="ai-link" onClick={onClose}>Back</button></div>
      {!pieces.length && <p className="ai-muted">Nothing written here yet.</p>}
      {canChange && !pieces.length && <button className="ai-link" onClick={() => { setText(""); setAt({ i: -1, op: "add" }); }}>＋ Add the first one</button>}
      {editor(-1)}
      {pieces.map((p, i) => (
        <div key={i}>
          {p.kind === "heading" ? (
            <div className={`ai-piece-heading ai-h${Math.min(p.level ?? 2, 4)}`}>
              <strong>{p.text}</strong>{canChange && <button className="ai-link" onClick={() => { setText(""); setAt({ i, op: "add" }); }}>＋ Add one</button>}
            </div>
          ) : p.kind === "fixed" ? (
            <div className="ai-piece ai-piece-fixed" title="Kept exactly as it is"><span>🔒</span> <pre>{p.text}</pre></div>
          ) : (
            <div className="ai-piece">
              <div className="ai-piece-text">{p.kind === "item" ? "• " : ""}{p.text}</div>
              {canChange && (
                <span className="ai-piece-tools">
                  <button aria-label={`Change this ${what(p)}`} title={`Change this ${what(p)}`} onClick={() => { setText(p.text); setAt({ i, op: "change" }); }}>✎</button>
                  <button aria-label={`Remove this ${what(p)}`} title="Remove it" onClick={() => window.confirm(`Remove this ${what(p)}?\n\n${p.text.slice(0, 120)}`) && send({ op: "remove", index: i, old: p.text, new: "" })}>✕</button>
                  <button aria-label="Add one after it" title="Add one after it" onClick={() => { setText(""); setAt({ i, op: "add" }); }}>＋</button>
                </span>
              )}
            </div>
          )}
          {editor(i)}
        </div>
      ))}
      {error && <p className="ai-error">{error}</p>}
    </div>
  );
}

/** The files the assistant works from. `only` limits it to some kinds (the settings show the rules and documents under Guidance,
 *  the helpers and skills under their own tab); `documents={false}` leaves the app's documents out. */
export function Guidance({ api, onAsk, only, documents = true, onChanged, canChange = true }: { api: Api; onAsk: (helper: string) => void; only?: Kind[]; documents?: boolean; onChanged?: () => void; canChange?: boolean }) {
  const [files, setFiles] = useState<Files | null>(null);
  const [open, setOpen] = useState<{ kind: Kind; name: string; text: string } | null>(null);
  const [doc, setDoc] = useState<Doc | null>(null);
  const [adding, setAdding] = useState<{ kind: Kind; name: string }>({ kind: only?.[0] ?? "rules", name: "" });
  const [error, setError] = useState("");
  const [checked, setChecked] = useState<components["schemas"]["SkillChecked"] | null>(null);

  // A skill is checked before it is kept (its name, what it's for, what's wrong); writing one and pasting one are the same.
  const checkSkill = async (text: string, dry: boolean) => {
    const { data, error } = await api.POST("/api/assistant/skills/check", { body: { text, dry, overwrite: true } });
    if (!data) return setError(problem(error));
    setError("");
    setChecked(data);
    if (data.ok && !dry) { setOpen(null); setChecked(null); load(); onChanged?.(); }
  };

  const load = useCallback(async () => {
    const { data, error } = await api.GET("/api/assistant/guidance");
    if (data) setFiles(data);
    else setError(problem(error));
  }, [api]);
  useEffect(() => {
    load();
  }, [load]);

  const save = async (kind: Kind, name: string, text: string) => {
    const { data, error } = await api.PUT("/api/assistant/guidance", { body: { kind, name, text } });
    if (!data) return setError(problem(error));
    setFiles(data);
    setOpen(null);
    setError("");
    onChanged?.();
  };

  const saveDoc = async (name: string, text: string) => {
    const { data, error } = await api.PUT("/api/assistant/documents", { body: { name, text } });
    if (!data) return setError(problem(error));
    setFiles(data);
    setDoc(null);
    setError("");
  };

  if (doc?.pieces)
    return <Pieces api={api} doc={doc} canChange={canChange} onDoc={(f) => { setFiles(f); setDoc(f.documents.find((d) => d.name === doc.name) ?? null); onChanged?.(); }} onClose={() => setDoc(null)} />;
  if (doc)
    return (
      <div className="ai-banner ai-pane" aria-label="Guidance">
        <strong>{doc.label}</strong> <span className="ai-muted">{doc.file}</span>
        <textarea aria-label={`Text of ${doc.label}`} rows={14} value={doc.text} onChange={(e) => setDoc({ ...doc, text: e.target.value })} />
        <div className="ai-row">
          <button className="ai-primary" onClick={() => saveDoc(doc.name, doc.text)}>Save</button>
          <button onClick={() => setDoc(null)}>Cancel</button>
        </div>
        {error && <p className="ai-error">{error}</p>}
      </div>
    );
  if (open)
    return (
      <div className="ai-banner ai-pane" aria-label="Guidance">
        <strong>{open.name}</strong>
        <textarea aria-label={`Text of ${open.name}`} rows={10} value={open.text} onChange={(e) => { setOpen({ ...open, text: e.target.value }); setChecked(null); }} />
        {open.kind === "skill" && <SkillSource onText={(t) => { setOpen({ ...open, text: t }); setChecked(null); setError(""); }} onError={setError} />}
        {open.kind === "skill" && checked && (checked.ok ? <p className="ai-muted">{checked.name}: {checked.description} ({checked.lines} lines)</p> : <p className="ai-error">{checked.error}</p>)}
        <div className="ai-row">
          <button className="ai-primary" onClick={() => (open.kind === "skill" ? checkSkill(open.text, false) : save(open.kind, open.name, open.text))}>Save</button>
          {open.kind === "skill" && <button onClick={() => checkSkill(open.text, true)}>Check</button>}
          <button onClick={() => { setOpen(null); setChecked(null); }}>Cancel</button>
          <button className="ai-link" onClick={() => window.confirm(`Remove ${open.name}?`) && save(open.kind, open.name, "")}>Remove</button>
        </div>
        {error && <p className="ai-error">{error}</p>}
      </div>
    );
  const kinds: Kind[] = (files?.helpers ? (["rules", "agent", "skill"] as Kind[]) : (["rules"] as Kind[])).filter((k) => !only || only.includes(k));
  return (
    <div className="ai-banner ai-pane" aria-label="Guidance">
      {kinds.map((kind) => {
        const mine = files?.files.filter((f) => f.kind === kind) ?? [];
        return mine.length ? (
          <div key={kind}>
            <h4>{TITLES[kind]}</h4>
            <ul>
              {mine.map((f) => (
                <li key={f.file}>
                  <button className="ai-link" onClick={() => setOpen({ kind, name: f.name, text: f.text })}>{f.name}</button>
                  {kind === "agent" && <button onClick={() => onAsk(f.name)}>Ask</button>}
                </li>
              ))}
            </ul>
          </div>
        ) : null;
      })}
      {documents && !!files?.documents?.length && (
        <div>
          <h4>Documents</h4>
          <ul>
            {files.documents.map((d) => (
              <li key={d.name}>
                <button className="ai-link" onClick={() => setDoc(d)}>{d.label}</button>{!d.exists && <span className="ai-muted"> (not written yet)</span>}
              </li>
            ))}
          </ul>
        </div>
      )}
      <form
        className="ai-row"
        onSubmit={(e) => {
          e.preventDefault();
          const name = adding.name.trim().replace(/\s+/g, "-");
          if (!name) return;
          const there = files?.files.find((f) => f.kind === adding.kind && f.name === name);
          setOpen({ kind: adding.kind, name, text: there?.text ?? STARTERS[adding.kind](name) });
        }}
      >
        <select aria-label="Kind" value={adding.kind} onChange={(e) => setAdding({ ...adding, kind: e.target.value as Kind })}>
          {kinds.map((k) => <option key={k} value={k}>{{ rules: "A rule", agent: "A helper", skill: "A skill" }[k]}</option>)}
        </select>
        <input aria-label="Name" placeholder="Name" value={adding.name} onChange={(e) => setAdding({ ...adding, name: e.target.value })} />
        <button type="submit">Add</button>
      </form>
      {error && <p className="ai-error">{error}</p>}
    </div>
  );
}

/** The first message of a "Learn from this session" conversation: it names the one to look back over (the server reads it). */
export const learnFrom = (cid: string, title: string) => `[Learn from conversation ${cid}] What did we learn from “${title || "that conversation"}” that is worth keeping in the rules, helpers or skills?`;
export const isLearning = (turns: ConversationView["turns"]) => !!turns[0]?.text.startsWith("[Learn from conversation");

type Settings = components["schemas"]["AiSettings"];
const WHEN = { ask: "Ask", do: "Do" };
const ALONE = { do: "Do", ask: "Hold", never: "Never" };

/** ⚙ What the assistant may do on its own, which model does what, and the rest: the same in every app. */
export function AiSettings({ api, name, onSaved }: { api: Api; name: string; onSaved?: () => void }) {
  const [s, setS] = useState<Settings | null>(null);
  const [saved, setSaved] = useState("");
  useEffect(() => {
    api.GET("/api/assistant/settings").then(({ data }) => data && setS(data));
  }, [api]);
  if (!s) return <p className="ai-banner ai-muted">Loading the settings…</p>;
  const set = (patch: Partial<Settings>) => { setS({ ...s, ...patch }); setSaved(""); };
  const choose = (key: "interactive" | "unattended", k: string, label: string, options: Record<string, string>) => (
    <select aria-label={`${key === "interactive" ? "While talking" : "Working alone"}: ${label}`} value={s[key][k]}
      onChange={(e) => set({ [key]: { ...s[key], [k]: e.target.value } })}>
      {Object.entries(options).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
    </select>
  );
  const shows = (k: string) => !s.hidden?.includes(k);
  const approvals = shows("approvals");   // (an assistant that saves and offers Undo has none to decide)
  const flag = (k: "suggest_models" | "auto_continue" | "ask_first", text: string) => shows(k) && (
    <label className="ai-check"><input type="checkbox" checked={s[k]} onChange={(e) => set({ [k]: e.target.checked })} /> {text}</label>
  );
  const save = async () => {
    const { data, error } = await api.PUT("/api/assistant/settings", { body: {
      interactive: s.interactive, unattended: s.unattended, models: s.models, suggest_models: s.suggest_models,
      auto_continue: s.auto_continue, ask_first: s.ask_first, max_per_run: s.max_per_run, budget_per_task: s.budget_per_task } });
    if (data) { setS(data); setSaved("Settings saved"); onSaved?.(); } else setSaved(problem(error));
  };
  return (
    <div className="ai-banner ai-pane ai-settings" aria-label="Settings">
      {approvals && (<>
      <strong>What {name} may change</strong>
      <p className="ai-muted ai-small"><b>Ask</b>: you get an approval card. <b>Do</b>: it's applied, with Undo. <b>Hold</b>: kept for your review. <b>Never</b>: not done.</p>
      <table className="ai-may">
        <thead><tr><th scope="col">Kind of change</th><th scope="col">While we talk</th><th scope="col">On its own</th></tr></thead>
        <tbody>
          {Object.entries(s.categories).map(([k, label]) => (
            <tr key={k}>
              <th scope="row">{label}</th>
              <td>{choose("interactive", k, label, WHEN)}</td>
              <td>{choose("unattended", k, label, ALONE)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      </>)}
      {flag("ask_first", "Ask its questions up front, before starting")}
      {flag("auto_continue", "After a usage limit, wait for the reset and carry on")}
      {shows("max_per_run") && <label>Tasks per run <input type="number" min={1} max={50} value={s.max_per_run} onChange={(e) => set({ max_per_run: Number(e.target.value) })} /></label>}
      {shows("budget_per_task") && <label title="Measured in dollars at API rates. On a plan it isn't a charge: it counts against the plan's usage limits.">
        Usage cap per task (≈ $ at API rates) <input type="number" min={0.25} max={50} step={0.25} value={s.budget_per_task} onChange={(e) => set({ budget_per_task: Number(e.target.value) })} /></label>}
      {Object.keys(s.uses).length > 0 && (
        <>
          <strong>Default models</strong>
          <p className="ai-muted ai-small">Which model does each kind of work unless you pick another in a conversation. Lighter models use less of a plan; a model on this computer is free.</p>
          <div className="ai-cats">
            {Object.entries(s.uses).map(([k, label]) => (
              <label key={k} className="ai-cat">
                <span>{label}</span>
                <select aria-label={`Model for ${label}`} value={s.models[k] ?? ""} onChange={(e) => set({ models: { ...s.models, [k]: e.target.value } })}>
                  <option value="">{name}'s own choice</option>
                  {s.offered.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
                </select>
              </label>
            ))}
          </div>
        </>
      )}
      {flag("suggest_models", `${name} may suggest a different model when the work clearly calls for one (you decide, with one click)`)}

      <span className="ai-row"><button className="ai-primary" onClick={save}>Save settings</button>{saved && <span className="ai-muted">{saved}</span>}</span>
    </div>
  );
}

type Question = Extract<import("./client").AssistantEvent, { type: "question" }>;

// The assistant's questions as a card: click an option (several, then Send, where it allows more than one) or write
// your own. One question with one choice: that click is the answer. The answer goes as your next message.
export function QuestionCard({ ev, settled, onSend }: { ev: Question; settled: boolean; onSend: (text: string) => void }) {
  const qs = ev.questions;
  const [picked, setPicked] = useState<number[][]>(() => qs.map(() => []));
  const [other, setOther] = useState<string[]>(() => qs.map(() => ""));
  const [sent, setSent] = useState(false);
  const closed = settled || sent;
  const complete = qs.every((_, i) => picked[i].length > 0 || other[i].trim());
  const answer = (p = picked, o = other) => {
    const single = qs.length === 1 && !qs[0].multiSelect && p[0].length === 1 && !o[0].trim();
    setSent(true);
    onSend(single ? qs[0].options[p[0][0]].label
      : "My answers:\n" + qs.map((q, i) => `- ${q.question} ${[...p[i].map((j) => q.options[j].label), ...(o[i].trim() ? [o[i].trim()] : [])].join("; ")}`).join("\n"));
  };
  const choose = (i: number, j: number) => {
    const q = qs[i];
    const p = picked.map((x, k) => (k !== i ? x : q.multiSelect ? (x.includes(j) ? x.filter((y) => y !== j) : [...x, j]) : [j]));
    const o = q.multiSelect ? other : other.map((x, k) => (k === i ? "" : x));
    setPicked(p);
    setOther(o);
    if (qs.length === 1 && !q.multiSelect) answer(p, o);
  };
  return (
    <div className={`ai-question${closed ? " ai-answered" : ""}`}>
      {qs.map((q, i) => (
        <div key={i} className="ai-q-block">
          {q.header && <span className="ai-q-chip">{q.header}</span>}
          <div className="ai-q-ask">{q.question}</div>
          <div className="ai-choices">
            {q.options.map((o, j) => (
              <button key={j} type="button" className={picked[i].includes(j) ? "ai-chosen" : ""} disabled={closed} title={o.description}
                onClick={() => choose(i, j)}>
                <b>{o.label}</b>{o.description && <span className="ai-q-why"> {o.description}</span>}
              </button>
            ))}
          </div>
          <input className="ai-q-other" placeholder="Or your own answer…" aria-label="Your own answer" disabled={closed} value={other[i]}
            onChange={(e) => { const v = e.target.value; setOther(other.map((x, k) => (k === i ? v : x)));
              if (!q.multiSelect && v.trim()) setPicked(picked.map((x, k) => (k === i ? [] : x))); }}
            onKeyDown={(e) => { if (e.key === "Enter" && complete) { e.preventDefault(); answer(); } }} />
        </div>
      ))}
      {!closed && (qs.length > 1 || qs[0].multiSelect || other.some((x) => x.trim())) && (
        <button type="button" className="ai-send" disabled={!complete} onClick={() => answer()}>Send my answers</button>
      )}
      {closed && <span className="ai-muted">{sent ? "Sent." : "Answered."}</span>}
    </div>
  );
}


const COLUMNS = ["", "Helpers", "Skills"];
const TOOL_NAMES = ["Read", "Glob", "Grep", "Edit", "Write", "WebSearch", "WebFetch"];

/** The assistant, its helpers and their skills, in columns; a link to something that isn't there is drawn broken. */
export function TeamGraph({ team, name }: { team: Team; name: string }) {
  const rows: Record<number, number> = {};
  const at = (n: Team["nodes"][number]) => ({ x: 8 + n.layer * 130, y: 8 + (rows[n.layer] = (rows[n.layer] ?? -1) + 1) * 30 });
  const spots = new Map(team.nodes.map((n) => [n.id, at(n)]));
  const height = 16 + Math.max(...Object.values(rows), 0) * 30 + 26;
  const broken = new Set(team.nodes.filter((n) => n.kind === "missing").map((n) => n.id));
  return (
    <svg className="ai-graph" role="img" aria-label="How the helpers and skills connect" viewBox={`0 0 400 ${height}`} width="100%">
      {team.edges.map(([a, b]) => {
        const from = spots.get(a), to = spots.get(b);
        return from && to ? <line key={a + b} className={broken.has(b) ? "ai-broken" : ""} x1={from.x + 110} y1={from.y + 11} x2={to.x} y2={to.y + 11} /> : null;
      })}
      {team.nodes.map((n) => {
        const p = spots.get(n.id)!;
        return (
          <g key={n.id} className={`ai-node ai-node-${n.kind}`} transform={`translate(${p.x},${p.y})`}>
            <rect width="110" height="22" rx="4" />
            <text x="6" y="15">{n.kind === "assistant" ? name : n.name}{n.kind === "missing" ? " ✗" : ""}</text>
          </g>
        );
      })}
    </svg>
  );
}

/** A helper's description, the tools it may use and the skills it uses, from a form (never its raw file). */
function HelperForm({ api, helper, skills, connections, canConnect, onSaved, onCancel }: { api: Api; helper: Team["agents"][number]; skills: string[];
                       connections: Team["connections"]; canConnect: boolean; onSaved: (team: Team, stay?: boolean) => void; onCancel: () => void }) {
  const [called, setCalled] = useState(helper.name);
  const [description, setDescription] = useState(helper.description);
  const [every, setEvery] = useState(!helper.tools.length);
  const [tools, setTools] = useState(helper.tools.filter((t) => TOOL_NAMES.includes(t)));
  const [used, setUsed] = useState(helper.skills);
  const [error, setError] = useState("");
  const connect = async (server: string, give: boolean) => {
    const { data, error } = await api.PUT("/api/assistant/helpers/{name}/connections", { params: { path: { name: helper.name } }, body: { server, give } });
    if (data) { setError(""); onSaved(data, true); } else setError(problem(error));
  };
  const flip = (list: string[], set: (x: string[]) => void, item: string) => set(list.includes(item) ? list.filter((x) => x !== item) : [...list, item]);
  const save = async () => {
    const { data, error } = await api.PUT("/api/assistant/helpers/{name}", { params: { path: { name: helper.name } },
      body: { ...(called.trim() !== helper.name && { name: called.trim() }), description, tools: every ? null : tools, skills: used } });
    if (data) onSaved(data);
    else setError(problem(error));
  };
  return (
    <div className="ai-pane" aria-label={`Settings of ${helper.name}`}>
      <strong>{helper.name}</strong>
      <label>Name<input value={called} onChange={(e) => setCalled(e.target.value)} /></label>
      <label>What it is for<textarea rows={2} value={description} onChange={(e) => setDescription(e.target.value)} /></label>
      <fieldset>
        <legend>Tools</legend>
        <label><input type="checkbox" checked={every} onChange={(e) => setEvery(e.target.checked)} /> Every tool</label>
        {!every && TOOL_NAMES.map((t) => <label key={t}><input type="checkbox" checked={tools.includes(t)} onChange={() => flip(tools, setTools, t)} /> {t}</label>)}
      </fieldset>
      {skills.length > 0 && (
        <fieldset>
          <legend>Skills</legend>
          {skills.map((s) => <label key={s}><input type="checkbox" checked={used.includes(s)} onChange={() => flip(used, setUsed, s)} /> {s}</label>)}
        </fieldset>
      )}
      {connections.length > 0 && (
        <fieldset>
          <legend>Connections</legend>
          <p className="ai-muted ai-small">What it can reach outside the app. {canConnect ? "A change here is kept at once." : "These are fixed by the app’s creator."}</p>
          {connections.map((c) => (
            <label key={c.name} title={c.configured ? c.kind : "This isn’t set up here"}>
              <input type="checkbox" disabled={!canConnect || (!c.configured && !helper.mcp.includes(c.name))} checked={helper.mcp.includes(c.name)}
                onChange={(e) => connect(c.name, e.target.checked)} /> {c.name} <span className="ai-muted ai-small">({c.kind})</span>
            </label>
          ))}
        </fieldset>
      )}
      <div className="ai-row"><button className="ai-primary" onClick={save}>Save</button><button onClick={onCancel}>Cancel</button></div>
      {error && <p className="ai-error">{error}</p>}
    </div>
  );
}

export function TeamView({ api, team, name, onTeam, onAsk }: { api: Api; team: Team; name: string; onTeam: (team: Team) => void; onAsk: (text: string) => void }) {
  const [editing, setEditing] = useState<string | null>(null);
  const named = (id: string) => team.nodes.find((n) => n.id === id)?.name ?? name;
  const helper = team.agents.find((a) => a.name === editing);
  if (helper)
    return (
      <div className="ai-team ai-banner">
        <HelperForm api={api} helper={helper} skills={team.skills.map((s) => s.name)} connections={team.connections} canConnect={team.can_connect}
          onSaved={(t, stay) => { onTeam(t); if (!stay) setEditing(null); }} onCancel={() => setEditing(null)} />
      </div>
    );
  return (
    <div className="ai-team ai-banner">
      {team.edges.length > 0 && <TeamGraph team={team} name={name} />}
      <h4>{COLUMNS[1]}</h4>
      <ul>
        {team.agents.map((m) => (
          <li key={m.file}>
            <strong>{m.name}</strong> <span className="ai-muted">{m.description}</span>
            <div className="ai-muted ai-small">
              {m.consulted ? `Asked ${m.consulted} time${m.consulted === 1 ? "" : "s"}${m.last ? `, last ${new Date(m.last * 1000).toLocaleDateString()}` : ""}` : "Not asked yet"}
              {m.mcp.length > 0 && ` · connected to ${m.mcp.join(", ")}`}
              {!m.tools.length && " · can use every tool"}
            </div>
            <button className="ai-link" onClick={() => setEditing(m.name)}>Settings</button>
          </li>
        ))}
      </ul>
      {team.skills.length > 0 && (
        <>
          <h4>{COLUMNS[2]}</h4>
          <ul>{team.skills.map((m) => <li key={m.file}><strong>{m.name}</strong> <span className="ai-muted">{m.description}</span></li>)}</ul>
        </>
      )}
      {team.connections.length > 0 && (
        <>
          <h4>Connections</h4>
          <ul>
            {team.connections.map((c) => (
              <li key={c.name}><strong>{c.name}</strong> <span className="ai-muted">{c.kind}{c.used_by.length ? ` · used by ${c.used_by.join(", ")}` : " · no helper uses it"}</span></li>
            ))}
          </ul>
        </>
      )}
      {team.findings.length > 0 && (
        <>
          <h4>Worth a look</h4>
          <ul>
            {team.findings.map((f, i) => (
              <li key={i}>
                {named(f.subject)}: {f.message} {f.advice && <span className="ai-muted">{f.advice}</span>}{" "}
                {f.fix && <button className="ai-link" onClick={() => onAsk(f.fix)}>Ask {name} to fix this</button>}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}


/** ⚙ Everything that isn't the conversation, in one place, in tabs: the assistant itself, its helpers and skills, its guidance, what's sent. */
type Acct = components["schemas"]["Account"];

/** AI keys, plan and usage. Only Bugalug's own pages offer this: keys are never typed into an app's page. */
export function AccountPane({ api, onChanged }: { api: Api; onChanged?: () => void }) {
  const [account, setAccount] = useState<Acct | null>(null);
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [said, setSaid] = useState("");
  const [sure, setSure] = useState("");   // forgetting a key takes a second press
  useEffect(() => {
    api.GET("/api/assistant/account").then(({ data, error }) => (data ? setAccount(data) : setSaid(problem(error))));
  }, [api]);
  const change = async (action: "save" | "test" | "forget" | "set", id: string, value = "") => {
    setSaid(action === "test" || action === "save" ? "Checking…" : "");
    const { data, error } = await api.POST("/api/assistant/account", { body: { action, id, value } });
    if (!data) return setSaid(problem(error));
    setAccount(data.account);
    setSaid(data.message);
    if (data.ok && action === "save") setTyped((t) => ({ ...t, [id]: "" }));
    if (data.ok && action !== "test") onChanged?.();
  };
  if (!account) return <p className="ai-muted ai-small">{said || "Loading…"}</p>;
  return (
    <div className="ai-banner ai-pane ai-account" aria-label="AI account">
      {account.summary && <p>{account.summary}</p>}
      {(account.used_today ?? []).length > 0 && (
        <div className="ai-used" role="group" aria-label={account.used_today_heading || "Used today"}>
          <span className="ai-muted ai-small">{account.used_today_heading || "Used today"}</span>
          {(account.used_today ?? []).map((u) => <div key={u.label} className="ai-used-row"><span>{u.label}</span><span className="ai-muted">{u.text}</span></div>)}
        </div>
      )}
      {(account.meters ?? []).map((m) => (
        <label key={m.label} className="ai-meter">
          <span className="ai-row"><span>{m.label}</span><span className="ai-muted">{m.percent}% used</span></span>
          <progress max={100} value={m.percent} />
          {m.note && <span className="ai-muted ai-small">{m.note}</span>}
        </label>
      ))}
      {(account.settings ?? []).map((s) => (
        <label key={s.id} className="ai-field">
          {s.options?.length ? (
            <><span>{s.label}</span>
              <select value={s.value} onChange={(e) => change("set", s.id, e.target.value)}>
                {s.options.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select></>
          ) : (
            <span className="ai-row"><input type="checkbox" checked={s.value === "on"} onChange={(e) => change("set", s.id, e.target.checked ? "on" : "")} /> {s.label}</span>
          )}
          {s.help && <span className="ai-muted ai-small">{s.help}</span>}
        </label>
      ))}
      {(account.keys ?? []).map((k) => (
        <div key={k.id} className="ai-field">
          <span className="ai-row">
            <strong>{k.label}</strong>
            <span className="ai-muted ai-small">{k.saved ? `saved ${k.saved}` : "no key saved"}</span>
            {k.link && <a className="ai-small" href={k.link} target="_blank" rel="noopener">Get a key ↗</a>}
          </span>
          {k.hint && <span className="ai-muted ai-small">{k.hint}</span>}
          <span className="ai-row">
            <input type="password" autoComplete="new-password" aria-label={`${k.label} key`} placeholder="Paste a key"
              value={typed[k.id] ?? ""} onChange={(e) => setTyped((t) => ({ ...t, [k.id]: e.target.value }))} />
            <button type="button" disabled={!typed[k.id]?.trim() && !k.saved} onClick={() => change("test", k.id, typed[k.id]?.trim())}>Test</button>
            <button type="button" className="ai-primary" disabled={!typed[k.id]?.trim()} onClick={() => change("save", k.id, typed[k.id]?.trim())}>Save</button>
            {k.saved && <button type="button" onClick={() => { if (sure !== k.id) return setSure(k.id); setSure(""); change("forget", k.id); }}>{sure === k.id ? "Sure? Forget" : "Forget"}</button>}
          </span>
        </div>
      ))}
      {account.local && (
        <div className="ai-field" aria-label="Local models">
          <strong>Models on this computer</strong>
          <span className="ai-muted ai-small">{account.local.message}</span>
          {(account.local.models ?? []).length > 0 && <span className="ai-small">Found: {(account.local.models ?? []).join(", ")}</span>}
          {account.local.state !== "ready" && account.local.link && <a className="ai-small" href={account.local.link} target="_blank" rel="noopener">Get Ollama ↗</a>}
        </div>
      )}
      {said && <p role="status">{said}</p>}
    </div>
  );
}

/** In an app: what's connected and used, and the way to Bugalug, where it's all set up (once, for every app). Keys are
 *  never typed into an app. */
function Account({ info }: { info: Overview }) {
  const from = [...new Set((info.models ?? []).map((m) => m.sends_to || "this computer"))];
  return (
    <div className="ai-banner ai-pane" aria-label="AI account">
      <p>{from.length ? `${info.name} can use models from: ${from.join(", ")}.` : "No AI is connected yet."}</p>
      {info.allowance && <p className="ai-muted ai-small">Used {info.allowance.period}: ${info.allowance.spent.toFixed(2)} of ${info.allowance.limit.toFixed(2)} ({info.allowance.reset}).</p>}
      <p><a href={info.account_url ?? ""} target="_blank" rel="noopener">Manage in Bugalug ↗</a></p>
      <p className="ai-muted ai-small">Keys and local models are set up once, in Bugalug, for all your apps.</p>
    </div>
  );
}

/** A settings tab of the app's own, shown after the assistant's: what only this app has to set. */
export type SettingsSection = { id: string; label: string; content: React.ReactNode };

export function SettingsScreen({ api, info, looking, actions, sections = [], onClose, onChanged, onAsk }: {
  api: Api; info: Overview; looking: string; actions: Action[]; sections?: SettingsSection[]; onClose: () => void; onChanged: () => void; onAsk: (text: string) => void;
}) {
  const [tab, setTab] = useState<string>("assistant");
  const [team, setTeam] = useState<Team | null>(null);
  const name = info.name;
  const loadTeam = useCallback(async () => {
    const { data } = await api.GET("/api/assistant/team");
    if (data) setTeam(data);
  }, [api]);
  useEffect(() => {
    if (tab === "helpers" && (info.guidance || info.team)) loadTeam();
  }, [tab, info.guidance, info.team, loadTeam]);
  const can = info.can ?? { settings: true, model: true, told: true, team: true, rules: true, conversations: true };
  const own = !!info.settings && can.settings;
  const sends = (can.told || can.settings) && Object.keys(info.told ?? { context: true }).length > 0;
  const sent = <Sent api={api} looking={looking} actions={actions} carries={info.told ?? { context: true, news: true, actions: true }} guidance={!!info.guidance} canChange={!!info.settings} open={info.told_open ?? {}} onChanged={onChanged} />;
  const tabs: [string, string, boolean][] = [   // only what the creator left open to the person
    ["assistant", name, own],
    ["helpers", "Team", (!!info.guidance || !!info.team) && can.team],
    ["guidance", "Guidance", !!info.guidance && can.rules],
    ["sent", "What’s sent", sends && !own],   // (folded under the assistant's own tab when there is one: fewer tabs)
    ["account", "Account", !!(info.account_url || info.account_here)],
    ...sections.map((x): [string, string, boolean] => [`app:${x.id}`, x.label, true]),
  ];
  const shown = tabs.filter(([, , on]) => on);
  const active = shown.find(([t]) => t === tab) ? tab : shown[0]?.[0];
  return (
    <div className="ai-banner ai-pane ai-settingsscreen" aria-label="Settings">
      <div className="ai-tabs" role="tablist">
        {shown.map(([t, label]) => (
          <button key={t} role="tab" aria-selected={active === t} className="ai-tab" onClick={() => setTab(t)}>{label}</button>
        ))}
        <button className="ai-link ai-close" onClick={onClose} aria-label="Close settings" title="Back to the conversation">✕</button>
      </div>
      {active === "assistant" && (
        <>
          <AiSettings api={api} name={name} onSaved={onChanged} />
          {sends && <details className="ai-fold"><summary>What’s sent</summary>{sent}</details>}
        </>
      )}
      {active === "helpers" && (
        <>
          {team && (team.agents.length > 0 || team.skills.length > 0) ? (
            <TeamView api={api} team={team} name={name} onTeam={setTeam} onAsk={(text) => { onAsk(text); onClose(); }} />
          ) : (
            <p className="ai-muted ai-small">No helpers or skills yet. Helpers take a job off {name}; a skill is know-how a helper reads before a job. Add one below.</p>
          )}
          {info.guidance && (
            <details open={!!team && team.agents.length + team.skills.length === 0}>
              <summary>Add a helper or skill, or edit one’s instructions</summary>
              <Guidance api={api} only={["agent", "skill"]} documents={false} onChanged={loadTeam} onAsk={(helper) => { onAsk(`Ask ${helper} to `); onClose(); }} />
            </details>
          )}
        </>
      )}
      {active === "account" && (info.account_here ? <AccountPane api={api} onChanged={onChanged} /> : <Account info={info} />)}
      {sections.map((x) => active === `app:${x.id}` && <div key={x.id} className="ai-banner ai-pane">{x.content}</div>)}
      {active === "guidance" && <Guidance api={api} only={["rules"]} canChange={info.can?.rules ?? true} onAsk={() => {}} />}
      {active === "sent" && sent}
    </div>
  );
}
