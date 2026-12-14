// What's beside the conversation in the panel: earlier conversations, what the assistant is told, the rules,
// helpers and skills it works from, and keeping what was learned.
import { useCallback, useEffect, useState } from "react";
import { type Action, instructions } from "./actions";
import { type assistantClient, type ConversationView, type Overview, problem } from "./client";
import type { components } from "./schema";

type Api = ReturnType<typeof assistantClient>;
type Files = components["schemas"]["GuidanceFiles"];
type File = components["schemas"]["Guidance"];
type Kind = File["kind"] & ("rules" | "agent" | "skill");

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
