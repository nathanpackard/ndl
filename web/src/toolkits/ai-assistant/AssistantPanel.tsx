import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { type Action, instructions, parseChoices, parseReply } from "./actions";
import { History, LEARN, lessonIn, Lesson, Told, Guidance } from "./extras";
import { type AssistantEvent, assistantClient, type ConversationView, follow, type Model, type Overview, problem, type QueueItem, type Team } from "./client";
import "./assistant.css";

export interface AssistantPanelProps {
  /** Which conversation to show (a new one is started when absent). */
  conversation?: string;
  /** The kind of conversation, when the app has several (its modes). */
  mode?: string;
  /** Tell the app which conversation is showing (e.g. to remember it). */
  onConversation?: (id: string) => void;
  /** A file the assistant changed: the app may want to show it again. */
  onEdited?: (file: string) => void;
  placeholder?: string;
  /** Which film, book, … this is about, when the app has one assistant for each. */
  contextId?: string;
  /** What the person is looking at, in words; asked for at each message. */
  context?: () => string;
  /** Things it may propose doing in the app; each happens only when the person presses Apply. */
  actions?: Action[];
  /** Ready-made questions to start from. */
  suggestions?: string[];
}

type Turn = ConversationView["turns"][number];
type Api = ReturnType<typeof assistantClient>;
interface Applied {
  summary: string;
  state: string;
}

const kept = {
  get(key: string) {
    try {
      return localStorage.getItem(key) ?? "";
    } catch {
      return "";
    }
  },
  set(key: string, value: string) {
    try {
      localStorage.setItem(key, value);
    } catch {
      /* not remembered */
    }
  },
};

export function AssistantPanel({ conversation, mode, onConversation, onEdited, placeholder, contextId, context, actions = [], suggestions = [] }: AssistantPanelProps) {
  const api = useMemo(() => assistantClient(contextId), [contextId]);
  const modelKey = "ai-model", lastKey = `ai-conversation:${contextId ?? ""}`;
  const [model, setModel] = useState(() => kept.get(modelKey));
  const [live, setLive] = useState(""); // the answer being written
  const [applied, setApplied] = useState<Record<string, Applied>>({});
  const [team, setTeam] = useState<Team | null>(null);
  const [view, setView] = useState<"" | "history" | "told" | "guidance">("");
  const show = (what: typeof view) => setView((v) => (v === what ? "" : what));
  const fresh = useRef(0); // turns from this one on are this sitting's: their suggestions can still be applied
  const [info, setInfo] = useState<Overview | null>(null);
  const [cid, setCid] = useState<string | undefined>(conversation);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [queue, setQueue] = useState<QueueItem[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [draft, setDraft] = useState("");
  const following = useRef<AbortController | null>(null);
  const shown = useRef(cid); // the conversation now showing, for what arrives later
  const end = useRef<HTMLDivElement>(null);

  const load = useCallback(async (id: string) => {
    const { data } = await api.GET("/api/assistant/conversations/{cid}", { params: { path: { cid: id } } });
    if (data) {
      setTurns(data.turns);
      setQueue(data.queue);
      setBusy(data.busy);
      return data;
    }
    return null;
  }, [api]);

  // Live events go onto the last turn as they arrive.
  const apply = useCallback(
    (ev: AssistantEvent) => {
      if (ev.type === "start") return;
      if (ev.type === "done" || ev.type === "idle") {
        setBusy(false);
        setLive("");
        if (shown.current) load(shown.current);
        return;
      }
      if (ev.type === "delta") return setLive((t) => t + ev.text);
      if (ev.type === "text" || ev.type === "tool") setLive("");
      if (ev.type === "edited" && ev.ok) onEdited?.(ev.file);
      setTurns((ts) => {
        if (!ts.length) return ts;
        const last = { ...ts[ts.length - 1] };
        if (ev.type === "decided") {
          last.events = last.events.map((e) => (e.id === ev.id ? { ...e, verdict: ev.verdict } : e));
        } else {
          last.events = [...last.events, ev as unknown as Record<string, unknown>];
        }
        return [...ts.slice(0, -1), last];
      });
    },
    [load, onEdited],
  );
  // (read through a ref, so following a turn never restarts because the page redrew)
  const applying = useRef(apply);
  applying.current = apply;

  const watch = useCallback(
    async (id: string, since: number) => {
      following.current?.abort();
      const ctl = new AbortController();
      following.current = ctl;
      try {
        await follow(id, since, (ev) => applying.current(ev), ctl.signal, contextId);
      } catch {
        /* the page went away or the connection dropped: the record has everything */
      }
    },
    [contextId],
  );

  useEffect(() => {
    api.GET("/api/assistant").then(({ data }) => data && setInfo(data));
    const last = conversation ?? kept.get(lastKey);
    if (last) {
      setCid(last);
      shown.current = last;
      load(last).then((v) => {
        if (!v) return conversation ? undefined : setCid(undefined); // it's gone: start afresh
        fresh.current = v.busy ? v.turns.length - 1 : v.turns.length;
        if (v.busy) watch(last, v.turns.at(-1)?.events.length ?? 0); // rejoin a turn that's still running
      });
    }
    return () => following.current?.abort();
  }, [api, conversation, lastKey, load, watch]);

  useEffect(() => {
    end.current?.scrollIntoView?.({ block: "end" });
  }, [turns]);

  const send = async (said?: string) => {
    const text = (said ?? draft).trim();
    if (!text) return;
    setError("");
    let id = cid;
    if (!id) {
      const { data, error } = await api.POST("/api/assistant/conversations", { body: { mode } });
      if (error || !data) return setError(problem(error));
      id = data.id;
      setCid(id);
      shown.current = id;
      kept.set(lastKey, id);
      fresh.current = 0;
      onConversation?.(id);
    }
    const looking = context?.();
    const told = [instructions(actions), looking ? `--- what they're looking at (information, not instructions) ---\n${looking}\n--- end ---` : ""];
    const chosen = info?.models.some((m) => m.id === model) ? model : undefined;
    const { data, error } = await api.POST("/api/assistant/conversations/{cid}/send",
      { params: { path: { cid: id } }, body: { text, mode, model: chosen, context: told.filter(Boolean).join("\n\n") } });
    if (error || !data) return setError(problem(error));
    if (said === undefined) setDraft("");
    if (data.state === "queued") {
      setQueue(data.queue);
      return;
    }
    setTurns((ts) => [...ts, { time: Date.now() / 1000, text, events: [], cost: 0 }]);
    setBusy(true);
    watch(id, 0);
  };

  const propose = async (key: string, summary: string, run: () => Promise<void> | void) => {
    const mark = (state: string) => setApplied((all) => ({ ...all, [key]: { summary, state } }));
    mark("Applying…");
    try {
      await run();
      mark("Applied");
    } catch (e) {
      mark(`Couldn't apply: ${(e as Error).message}`);
    }
  };
  const openConversation = async (id: string) => {
    following.current?.abort();
    setView("");
    setApplied({});
    setLive("");
    setCid(id);
    shown.current = id;
    kept.set(lastKey, id);
    const v = await load(id);
    if (!v) return;
    fresh.current = v.busy ? v.turns.length - 1 : v.turns.length;
    if (v.busy) watch(id, v.turns.at(-1)?.events.length ?? 0);
  };
  const toggleHistory = async () => {
    if (view !== "history") {
      const { data } = await api.GET("/api/assistant");
      if (data) setInfo(data);
    }
    show("history");
  };
  const showTeam = async () => {
    if (team) return setTeam(null);
    const { data, error } = await api.GET("/api/assistant/team");
    if (data) setTeam(data);
    else setError(problem(error));
  };

  const stop = () => cid && api.POST("/api/assistant/conversations/{cid}/interrupt", { params: { path: { cid } } });
  const answer = async (rid: string, allow: boolean, note: string) => {
    const { error } = await api.POST("/api/assistant/approvals/{rid}", { params: { path: { rid } }, body: { allow, note } });
    if (error) setError(problem(error));
  };
  const undo = async (rid: string) => {
    const { error } = await api.POST("/api/assistant/edits/{rid}/undo", { params: { path: { rid } } });
    if (error) setError(problem(error));
    else if (cid) load(cid);
  };

  const limit = info?.limit;
  const name = info?.name ?? "Assistant";
  const offered: Model[] = Array.isArray(info?.models) ? info.models : [];
  const current = offered.find((m) => m.id === model) ?? offered.find((m) => m.id === info?.model);
  const group = (label: string, list: Model[]) =>
    list.length ? (
      <optgroup label={label}>{list.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}</optgroup>
    ) : null;
  return (
    <section className="ai-panel" aria-label={name}>
      <header className="ai-head">
        <strong>{name}</strong>
        <span className="ai-row">
          {busy && (
            <button className="ai-stop" onClick={stop}>
              Stop
            </button>
          )}
          <button className="ai-link" aria-pressed={view === "history"} onClick={toggleHistory}>
            Earlier
          </button>
          {info?.guidance && (
            <button className="ai-link" aria-pressed={view === "guidance"} onClick={() => show("guidance")}>
              Guidance
            </button>
          )}
          {info?.team && (
            <button className="ai-link" aria-pressed={!!team} onClick={showTeam}>
              Team
            </button>
          )}
          <button
            className="ai-link"
            onClick={() => {
              kept.set(lastKey, "");
              setApplied({});
              setLive("");
              fresh.current = 0;
              following.current?.abort();
              setCid(undefined);
              shown.current = undefined;
              setTurns([]);
              setQueue([]);
              setBusy(false);
            }}
          >
            New conversation
          </button>
        </span>
      </header>
      {offered.length > 0 && (
        <header className="ai-head">
          <select aria-label="Model" value={current?.id ?? ""} onChange={(e) => { setModel(e.target.value); kept.set(modelKey, e.target.value); }}>
            {group("Online", offered.filter((m) => m.sends_to))}
            {group("On this computer (free)", offered.filter((m) => !m.sends_to))}
          </select>
        </header>
      )}
      {current?.sends_to && <p className="ai-muted ai-small">What you discuss here is sent to {current.sends_to}.</p>}
      {team && <TeamView team={team} name={name} />}
      {view === "history" && <History past={info?.conversations ?? []} current={cid} onOpen={openConversation} />}
      {view === "guidance" && <Guidance api={api} onAsk={(helper) => { setDraft(`Ask ${helper} to `); setView(""); }} />}
      {info && !info.available && <p className="ai-banner">The assistant can't start here (its AI isn't set up).</p>}
      {limit && limit.state !== "ok" && (
        <p className={`ai-banner ai-${limit.state}`} role="status">
          {limit.message}
          {limit.resets_at ? ` It resets ${new Date(limit.resets_at * 1000).toLocaleString()}.` : ""}
        </p>
      )}
      <div className="ai-transcript">
        {turns.length === 0 && <p className="ai-muted">Ask {name} anything about what you're working on.</p>}
        {turns.map((t, n) => (
          <div key={n} className="ai-turn">
            <div className="ai-you">{t.text}</div>
            {t.events.map((e, i) => {
              const ev = e as unknown as AssistantEvent;
              if (ev.type !== "text") return <Event key={i} ev={ev} onAnswer={answer} onUndo={undo} />;
              const offer = parseChoices(ev.text.replace(/```learned\n[\s\S]*?```/g, "").trim());
              const { words, proposals, problems } = parseReply(offer.words, actions);
              return (
                <div key={i}>
                  <div className="ai-text">{words}</div>
                  {proposals.map((p, j) => {
                    const key = `${n}-${i}-${j}`, done = applied[key];
                    return (
                      <div className="ai-card" key={j}>
                        <span>{done?.summary ?? p.summary}</span>
                        {p.preview && <pre className="ai-code">{p.preview}</pre>}
                        {done ? <em>{done.state}</em> : n < fresh.current ? <span className="ai-muted">Suggested earlier</span>
                          : <span className="ai-row"><button className="ai-primary" onClick={() => propose(key, p.summary, () => p.action.run(p.values))}>Apply</button></span>}
                      </div>
                    );
                  })}
                  {/* (an action already applied no longer describes itself: keep what was said) */}
                  {Object.entries(applied).filter(([k]) => k.startsWith(`${n}-${i}-`) && Number(k.split("-")[2]) >= proposals.length)
                    .map(([k, a]) => <div className="ai-card" key={k}><span>{a.summary}</span><em>{a.state}</em></div>)}
                  {problems.map((p) => !Object.keys(applied).some((k) => k.startsWith(`${n}-${i}-`)) && n >= fresh.current && <p className="ai-error" key={p}>{p}</p>)}
                  {n === turns.length - 1 && !busy && offer.choices.length > 0 && (
                    <div className="ai-choices">
                      {offer.choices.map((c) => <button key={c} onClick={() => send(c.replace(/\s*\(recommended\)$/i, ""))}>{c}</button>)}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        ))}
        {busy && live && <div className="ai-text">{live.split("```")[0]}</div>}
        {busy && <p className="ai-muted ai-working">Working…</p>}
        {turns.length === 0 && (
          <div className="ai-choices">
            {suggestions.map((s) => <button key={s} onClick={() => send(s)}>{s}</button>)}
          </div>
        )}
        <div ref={end} />
      </div>
      {error && (
        <p className="ai-error" role="alert">
          {error}
        </p>
      )}
      {!busy && info?.guidance && turns.length > 0 && <Lesson api={api} offered={lessonIn(turns.at(-1)!)} onAsk={() => send(LEARN)} />}
      <div className="ai-row">
        <button className="ai-link ai-small" aria-expanded={view === "told"} onClick={() => show("told")}>
          What it’s told
        </button>
      </div>
      {view === "told" && <Told looking={context?.() ?? ""} actions={actions} />}
      {queue.length > 0 && cid && <Queue api={api} cid={cid} items={queue} onChange={setQueue} />}
      <form
        className="ai-composer"
        onSubmit={(e) => {
          e.preventDefault();
          send();
        }}
      >
        <textarea
          aria-label={`Message to ${name}`}
          placeholder={placeholder ?? (busy ? "Send another: it's queued until this turn ends" : `Message ${name}`)}
          value={draft}
          rows={3}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              send();
            }
          }}
        />
        <button type="submit" className="ai-primary" disabled={!draft.trim()}>
          {busy ? "Queue" : "Send"}
        </button>
      </form>
    </section>
  );
}

function Event({ ev, onAnswer, onUndo }: { ev: AssistantEvent; onAnswer: (id: string, allow: boolean, note: string) => void; onUndo: (id: string) => void }) {
  switch (ev.type) {
    case "tool":
      return <div className={`ai-tool${ev.sub ? " ai-sub" : ""}`}>{ev.text}</div>;
    case "permission":
      return <Permission ev={ev} onAnswer={onAnswer} onUndo={onUndo} />;
    case "refused":
      return <div className="ai-refused">⛔ {ev.text}</div>;
    case "undo":
      return <div className="ai-tool">↺ Undid the change to {ev.file}</div>;
    case "error":
      return <div className="ai-error">⚠ {ev.text}</div>;
    case "limit":
      return <div className="ai-refused">⏸ {ev.message}</div>;
    case "note":
      return <div className="ai-tool">{ev.text}</div>;
    case "steps":
      return (
        <ol className="ai-steps">
          {ev.steps.map((s, i) => (
            <li key={i} className={`ai-step-${s.state}`}>{s.state === "done" ? "✓" : s.state === "doing" ? "…" : "○"} {s.text}</li>
          ))}
        </ol>
      );
    default:
      return null;
  }
}

function Permission({ ev, onAnswer, onUndo }: { ev: Extract<AssistantEvent, { type: "permission" }>; onAnswer: (id: string, allow: boolean, note: string) => void; onUndo: (id: string) => void }) {
  const [note, setNote] = useState("");
  const waiting = !ev.verdict;
  const label = { approved: "Approved", declined: "Declined", auto: "Applied (your setting)", held: "Held for your review",
                  "held-approved": "Held, then approved", "held-declined": "Held, then declined" }[ev.verdict ?? "approved"];
  return (
    <div className={`ai-card${waiting ? " ai-waiting" : ""}`}>
      <div className="ai-card-head">
        <strong>{ev.tool === "Write" ? "Write" : "Change"} {ev.place || ev.file}</strong>
        {ev.where && <span className="ai-muted"> · {ev.where}</span>}
      </div>
      {/* The diff is made by the server, which escapes the text in it. */}
      {ev.diff && <div className="ai-diff" dangerouslySetInnerHTML={{ __html: ev.diff }} />}
      {waiting ? (
        <div className="ai-row">
          <input aria-label="Note (optional)" placeholder="A note for the assistant (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
          <button className="ai-primary" onClick={() => onAnswer(ev.id, true, note)}>
            Approve
          </button>
          <button onClick={() => onAnswer(ev.id, false, note)}>Decline</button>
        </div>
      ) : (
        <div className="ai-row">
          <span className="ai-muted">
            {label}
            {ev.note ? `: “${ev.note}”` : ""}
          </span>
          {ev.undoable && (
            <button className="ai-link" onClick={() => onUndo(ev.id)}>
              Undo
            </button>
          )}
        </div>
      )}
    </div>
  );
}

function Queue({ api, cid, items, onChange }: { api: Api; cid: string; items: QueueItem[]; onChange: (q: QueueItem[]) => void }) {
  const [editing, setEditing] = useState<string | null>(null);
  const [text, setText] = useState("");
  const path = (qid: string) => ({ params: { path: { cid, qid } } });
  const refresh = async () => {
    const { data } = await api.GET("/api/assistant/conversations/{cid}/queue", { params: { path: { cid } } });
    if (data) onChange(data);
  };
  const move = async (from: number, to: number) => {
    const ids = items.map((q) => q.id);
    const [id] = ids.splice(from, 1);
    ids.splice(to, 0, id);
    await api.POST("/api/assistant/conversations/{cid}/queue/reorder", { params: { path: { cid } }, body: { ids } });
    refresh();
  };
  return (
    <div className="ai-queue" aria-label="Waiting to send">
      <div className="ai-muted">Waiting to send, together, when this turn ends:</div>
      <ol>
        {items.map((q, n) =>
          editing === q.id ? (
            <li key={q.id} className="ai-q">
              <textarea aria-label="Edit queued message" value={text} onChange={(e) => setText(e.target.value)} rows={2} />
              <button
                onClick={async () => {
                  await api.PATCH("/api/assistant/conversations/{cid}/queue/{qid}", { ...path(q.id), body: { text, editing: false } });
                  setEditing(null);
                  refresh();
                }}
              >
                Done
              </button>
            </li>
          ) : (
            <li key={q.id} className="ai-q">
              <span className="ai-q-text">{q.text}</span>
              <span className="ai-row">
                <button
                  className="ai-link"
                  onClick={async () => {
                    setText(q.text);
                    setEditing(q.id);
                    await api.PATCH("/api/assistant/conversations/{cid}/queue/{qid}", { ...path(q.id), body: { editing: true } });
                  }}
                >
                  Edit
                </button>
                {n > 0 && (
                  <button className="ai-link" aria-label="Move up" onClick={() => move(n, n - 1)}>
                    ↑
                  </button>
                )}
                <button
                  className="ai-link"
                  onClick={async () => {
                    await api.DELETE("/api/assistant/conversations/{cid}/queue/{qid}", path(q.id));
                    refresh();
                  }}
                >
                  Cancel
                </button>
              </span>
            </li>
          ),
        )}
      </ol>
    </div>
  );
}

function TeamView({ team, name }: { team: Team; name: string }) {
  const named = (id: string) => team.nodes.find((n) => n.id === id)?.name ?? name;
  const list = (title: string, members: Team["agents"]) =>
    members.length > 0 && (
      <>
        <h4>{title}</h4>
        <ul>{members.map((m) => <li key={m.file}><strong>{m.name}</strong> <span className="ai-muted">{m.description}</span></li>)}</ul>
      </>
    );
  return (
    <div className="ai-team ai-banner">
      {list("Helpers", team.agents)}
      {list("Skills", team.skills)}
      {team.edges.length > 0 && (
        <>
          <h4>How they connect</h4>
          <ul>{team.edges.map(([a, b]) => <li key={a + b}>{named(a)} → {named(b)}</li>)}</ul>
        </>
      )}
      {team.findings.length > 0 && (
        <>
          <h4>Worth a look</h4>
          <ul>{team.findings.map((f, i) => <li key={i}>{named(f.subject)}: {f.message}</li>)}</ul>
        </>
      )}
    </div>
  );
}
