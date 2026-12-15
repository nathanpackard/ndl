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

export function History({ past, current, onOpen }: { past: Overview["conversations"]; current?: string; onOpen: (id: string) => void }) {
  if (!past.length) return <p className="ai-banner ai-muted">No earlier conversations here yet.</p>;
  return (
    <div className="ai-banner ai-pane" aria-label="Earlier conversations">
      <ul>
        {past.map((c) => (
          <li key={c.id}>
            <button className="ai-link" aria-current={c.id === current} onClick={() => onOpen(c.id)}>{c.title || "Untitled"}</button>{" "}
            <span className="ai-muted ai-small">{c.updated ? new Date(c.updated * 1000).toLocaleDateString() : ""}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

// Exactly what goes along with the next message, besides what's typed.
export function Told({ looking, actions }: { looking: string; actions: Action[] }) {
  const can = instructions(actions);
  return (
    <div className="ai-banner ai-pane" aria-label="What it’s told">
      <p className="ai-muted ai-small">Sent with your next message, along with the guidance files. It may also read this project’s files.</p>
      <h4>What you’re looking at</h4>
      <pre>{looking || "Nothing."}</pre>
      {can && (
        <>
          <h4>What it may suggest doing</h4>
          <pre>{can}</pre>
        </>
      )}
    </div>
  );
}

const TITLES: Record<string, string> = { rules: "Standing rules", agent: "Helpers", skill: "Skills" };
const STARTERS: Record<Kind, (name: string) => string> = {
  rules: () => "Write what it should always keep to.\n",
  agent: (name) => `---\nname: ${name}\ndescription: When to use this helper.\ntools: Read, Grep, Glob\n---\n\nHow it should do the job.\n`,
  skill: (name) => `---\nname: ${name}\ndescription: When this know-how is needed.\n---\n\nThe steps to follow.\n`,
};

export function Guidance({ api, onAsk }: { api: Api; onAsk: (helper: string) => void }) {
  const [files, setFiles] = useState<Files | null>(null);
  const [open, setOpen] = useState<{ kind: Kind; name: string; text: string } | null>(null);
  const [doc, setDoc] = useState<Doc | null>(null);
  const [adding, setAdding] = useState<{ kind: Kind; name: string }>({ kind: "rules", name: "" });
  const [error, setError] = useState("");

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
  };

  const saveDoc = async (name: string, text: string) => {
    const { data, error } = await api.PUT("/api/assistant/documents", { body: { name, text } });
    if (!data) return setError(problem(error));
    setFiles(data);
    setDoc(null);
    setError("");
  };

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
        <textarea aria-label={`Text of ${open.name}`} rows={10} value={open.text} onChange={(e) => setOpen({ ...open, text: e.target.value })} />
        <div className="ai-row">
          <button className="ai-primary" onClick={() => save(open.kind, open.name, open.text)}>Save</button>
          <button onClick={() => setOpen(null)}>Cancel</button>
          <button className="ai-link" onClick={() => window.confirm(`Remove ${open.name}?`) && save(open.kind, open.name, "")}>Remove</button>
        </div>
        {error && <p className="ai-error">{error}</p>}
      </div>
    );
  const kinds: Kind[] = files?.helpers ? ["rules", "agent", "skill"] : ["rules"];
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
      {!!files?.documents?.length && (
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

export const LEARN =
  "Look back over this conversation. What would be worth remembering next time: my preferences, decisions we made, " +
  "mistakes not to repeat? Put only those, as a short list, in a ```learned block. If there's nothing worth keeping, say so.";

// What the assistant offered to keep, in the turn just finished.
export function lessonIn(turn: ConversationView["turns"][number]): string {
  const said = turn.events.map((e) => (e.type === "text" ? String(e.text) : "")).join("\n");
  return /```learned\n([\s\S]*?)```/.exec(said)?.[1].trim() ?? "";
}

export function Lesson({ api, offered, onAsk }: { api: Api; offered: string; onAsk: () => void }) {
  const [text, setText] = useState(offered);
  const [state, setState] = useState("");
  useEffect(() => {
    setText(offered);
    setState("");
  }, [offered]);
  if (!offered)
    return (
      <div className="ai-row">
        <button className="ai-link ai-small" onClick={onAsk}>Learn from this conversation</button>
      </div>
    );
  if (state === "kept") return <p className="ai-muted ai-small">Kept for next time. It’s under Guidance.</p>;
  return (
    <div className="ai-card">
      <span>Keep this for next time? Change it as you like.</span>
      <textarea aria-label="What to keep" rows={4} value={text} onChange={(e) => setText(e.target.value)} />
      <div className="ai-row">
        <button
          className="ai-primary"
          onClick={async () => {
            const { data, error } = await api.POST("/api/assistant/learned", { body: { text } });
            setState(data ? "kept" : problem(error));
          }}
        >
          Keep
        </button>
        {state && <span className="ai-error">{state}</span>}
      </div>
    </div>
  );
}

type Settings = components["schemas"]["AiSettings"];
const WHEN = { ask: "ask me (approval card)", do: "apply without asking" };
const ALONE = { do: "do it, I'll review after", ask: "ask me first (hold it for review)", never: "never" };

/** ⚙ What the assistant may do on its own, which model does what, and the rest: the same in every app. */
export function AiSettings({ api, name }: { api: Api; name: string }) {
  const [s, setS] = useState<Settings | null>(null);
  const [saved, setSaved] = useState("");
  useEffect(() => {
    api.GET("/api/assistant/settings").then(({ data }) => data && setS(data));
  }, [api]);
  if (!s) return <p className="ai-banner ai-muted">Loading the settings…</p>;
  const set = (patch: Partial<Settings>) => { setS({ ...s, ...patch }); setSaved(""); };
  const group = (key: "interactive" | "unattended", options: Record<string, string>) => (
    <div className="ai-cats">
      {Object.entries(s.categories).map(([k, label]) => (
        <label key={k} className="ai-cat">
          <span>{label}</span>
          <select aria-label={`${key === "interactive" ? "While talking" : "Working alone"}: ${label}`} value={s[key][k]}
            onChange={(e) => set({ [key]: { ...s[key], [k]: e.target.value } })}>
            {Object.entries(options).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </select>
        </label>
      ))}
    </div>
  );
  const flag = (k: "suggest_models" | "auto_continue" | "ask_first", text: string) => (
    <label className="ai-check"><input type="checkbox" checked={s[k]} onChange={(e) => set({ [k]: e.target.checked })} /> {text}</label>
  );
  const save = async () => {
    const { data, error } = await api.PUT("/api/assistant/settings", { body: {
      interactive: s.interactive, unattended: s.unattended, models: s.models, suggest_models: s.suggest_models,
      auto_continue: s.auto_continue, ask_first: s.ask_first, max_per_run: s.max_per_run, budget_per_task: s.budget_per_task } });
    if (data) { setS(data); setSaved("Settings saved"); } else setSaved(problem(error));
  };
  return (
    <div className="ai-banner ai-pane ai-settings" aria-label="Settings">
      <strong>In conversations</strong>
      <p className="ai-muted ai-small">Which changes {name} may make without an approval card while you talk. They're still shown (with Undo) and logged.</p>
      {group("interactive", WHEN)}
      <strong>Working alone</strong>
      <p className="ai-muted ai-small">What {name} may do on its own. “Ask me first” holds a change for your review instead of applying it.</p>
      {group("unattended", ALONE)}
      {flag("ask_first", "Ask its questions up front, before starting")}
      {flag("auto_continue", "After a usage limit, wait for the reset and carry on")}
      <label>Tasks per run <input type="number" min={1} max={50} value={s.max_per_run} onChange={(e) => set({ max_per_run: Number(e.target.value) })} /></label>
      <label title="Measured in dollars at API rates. On a plan it isn't a charge: it counts against the plan's usage limits.">
        Usage cap per task (≈ $ at API rates) <input type="number" min={0.25} max={50} step={0.25} value={s.budget_per_task} onChange={(e) => set({ budget_per_task: Number(e.target.value) })} /></label>
      {Object.keys(s.uses).length > 0 && (
        <>
          <strong>Which model does the work</strong>
          <p className="ai-muted ai-small">Lighter models use less of a plan. A model on this computer is free.</p>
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

/** Paste a SKILL.md: it is checked first (what it is called, what's wrong), and saved only when the person says. */
function SkillPaste({ api, onSaved }: { api: Api; onSaved: () => void }) {
  const [text, setText] = useState("");
  const [seen, setSeen] = useState<components["schemas"]["SkillChecked"] | null>(null);
  const [error, setError] = useState("");
  const go = async (dry: boolean, overwrite = false) => {
    const { data, error } = await api.POST("/api/assistant/skills/check", { body: { text, dry, overwrite } });
    if (!data) return setError(problem(error));
    setError("");
    setSeen(data);
    if (data.ok && !dry) { setText(""); setSeen(null); onSaved(); }
  };
  return (
    <details>
      <summary>Add a skill</summary>
      <textarea aria-label="The skill's SKILL.md" rows={6} placeholder={"---\nname: check-terms\ndescription: What it does and when to use it\n---\nInstructions…"}
        value={text} onChange={(e) => { setText(e.target.value); setSeen(null); }} />
      <div className="ai-row">
        <button onClick={() => go(true)} disabled={!text.trim()}>Check</button>
        {seen?.ok && <button className="ai-primary" onClick={() => go(false)}>Save {seen.name}</button>}
        {seen && !seen.ok && seen.exists && <button onClick={() => go(false, true)}>Replace {seen.name}</button>}
      </div>
      {seen?.ok && <p className="ai-muted">{seen.name}: {seen.description} ({seen.lines} lines)</p>}
      {seen && !seen.ok && <p className="ai-error">{seen.error}</p>}
      {error && <p className="ai-error">{error}</p>}
    </details>
  );
}

/** A helper's description, the tools it may use and the skills it uses, from a form (never its raw file). */
function HelperForm({ api, helper, skills, onSaved, onCancel }: { api: Api; helper: Team["agents"][number]; skills: string[];
                       onSaved: (team: Team) => void; onCancel: () => void }) {
  const [description, setDescription] = useState(helper.description);
  const [every, setEvery] = useState(!helper.tools.length);
  const [tools, setTools] = useState(helper.tools.filter((t) => TOOL_NAMES.includes(t)));
  const [used, setUsed] = useState(helper.skills);
  const [error, setError] = useState("");
  const flip = (list: string[], set: (x: string[]) => void, item: string) => set(list.includes(item) ? list.filter((x) => x !== item) : [...list, item]);
  const save = async () => {
    const { data, error } = await api.PUT("/api/assistant/helpers/{name}", { params: { path: { name: helper.name } },
      body: { description, tools: every ? null : tools, skills: used } });
    if (data) onSaved(data);
    else setError(problem(error));
  };
  return (
    <div className="ai-pane" aria-label={`Settings of ${helper.name}`}>
      <strong>{helper.name}</strong>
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
      <div className="ai-row"><button className="ai-primary" onClick={save}>Save</button><button onClick={onCancel}>Cancel</button></div>
      {error && <p className="ai-error">{error}</p>}
    </div>
  );
}

export function TeamView({ api, team, name, onTeam, onAsk }: { api: Api; team: Team; name: string; onTeam: (team: Team) => void; onAsk: (text: string) => void }) {
  const [editing, setEditing] = useState<string | null>(null);
  const named = (id: string) => team.nodes.find((n) => n.id === id)?.name ?? name;
  const reload = async () => {
    const { data } = await api.GET("/api/assistant/team");
    if (data) onTeam(data);
  };
  const helper = team.agents.find((a) => a.name === editing);
  if (helper)
    return (
      <div className="ai-team ai-banner">
        <HelperForm api={api} helper={helper} skills={team.skills.map((s) => s.name)} onSaved={(t) => { onTeam(t); setEditing(null); }} onCancel={() => setEditing(null)} />
      </div>
    );
  return (
    <div className="ai-team ai-banner">
      {team.edges.length > 0 && <TeamGraph team={team} name={name} />}
      <h4>{COLUMNS[1]}</h4>
      <ul>
        {team.agents.map((m) => (
          <li key={m.file}><strong>{m.name}</strong> <span className="ai-muted">{m.description}</span> <button className="ai-link" onClick={() => setEditing(m.name)}>Settings</button></li>
        ))}
      </ul>
      {team.skills.length > 0 && (
        <>
          <h4>{COLUMNS[2]}</h4>
          <ul>{team.skills.map((m) => <li key={m.file}><strong>{m.name}</strong> <span className="ai-muted">{m.description}</span></li>)}</ul>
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
      <SkillPaste api={api} onSaved={reload} />
    </div>
  );
}
