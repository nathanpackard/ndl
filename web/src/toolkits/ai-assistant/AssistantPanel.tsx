import { ContextBar, Notice, type ContextBarData } from "./ContextBar";
import { screenSummary } from "./screen";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { type Action, type Proposal, instructions, parseBlocks, parseChoices, parseReply } from "./actions";
import { History, isLearning, learnFrom, QuestionCard, SettingsScreen, type SettingsSection } from "./extras";
import { type AssistantEvent, assistantClient, type ConversationView, follow, type RunState, type Model, type Overview, problem, type QueueItem } from "./client";
import { Markdown } from "./markdown";
import { WorkList } from "./WorkList";
import "./assistant.css";

export interface AssistantPanelProps {
  /** Which conversation to show (a new one is started when absent). */
  conversation?: string;
  /** The kind of conversation, when the app has several (its modes). */
  mode?: string;
  /** Tell the app which conversation is showing (when one starts, and when the person opens an earlier one). */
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
  /** After a reply: an element under it for the app's own buttons (such as "Mark done"). Called again after each reply. */
  afterReply?: (element: HTMLElement, conversation: string) => void;
  /** It started, is doing something, or finished: for the app's own "working" chip and notifications. */
  onStatus?: (status: { busy: boolean; text: string; done: boolean; conversation?: string }) => void;
  /** Ask it something from a button elsewhere in the app: a new `id` sends `text` (in `mode`; in a new conversation when `fresh`). */
  command?: { id: number; text: string; mode?: string; fresh?: boolean };
  /** Put text in the message box for the person to edit and send (a button elsewhere in the app): a new `id` fills it and focuses it. */
  prefill?: { id: number; text: string };
  /** The person started dictating (so the app can pause what it is playing). A microphone button shows where the browser can dictate. */
  onDictate?: () => void;
  /** Two empty places the app can fill (the panel never touches what is put in them): at the end of the header row (a close button),
   *  and just under the header (what the person is responding to). Called once. */
  /** Told when the overview arrives: may the people using the app change what the assistant works from (so "learn from this" makes sense)? */
  onLearning?: (allowed: boolean) => void;
  slots?: (slots: { headerEnd: HTMLElement; belowHeader: HTMLElement }) => void;
  /** Where the person is, the passage and what they have heard since their last message, as one compact line above the conversation (open it for the rest).
   *  Pass it again with every change. Without it there is no such line. */
  contextBar?: ContextBarData | null;
  /** The host's own card for an event it adds to a turn (return nothing to leave the event to the panel). */
  renderEvent?: (event: Record<string, unknown>) => React.ReactNode;
  /** The app's own tabs on the settings screen (⚙), after the assistant's. */
  settingsSections?: SettingsSection[];
  /** A link in an answer to one of the app's documents (`docs/x.md`) was pressed. Without this it isn't a link. */
  onDocument?: (path: string) => void;
}

/** How many turns show at first; earlier ones are a press away. */
const PAGE = 20;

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

export function AssistantPanel({ conversation, mode, onConversation, onEdited, placeholder, contextId, context, actions = [], suggestions = [], afterReply, onStatus, command, prefill, onDictate, slots, contextBar, onLearning, renderEvent, onDocument, settingsSections }: AssistantPanelProps) {
  const api = useMemo(() => assistantClient(contextId), [contextId]);
  const modelKey = "ai-model", lastKey = `ai-conversation:${contextId ?? ""}`;
  const [model, setModel] = useState(() => kept.get(modelKey));
  const [live, setLive] = useState(""); // the answer being written
  const [applied, setApplied] = useState<Record<string, Applied>>({});
  const [view, setView] = useState<"" | "settings">("");
  const show = (what: typeof view) => setView((v) => (v === what ? "" : what));
  const fresh = useRef(0); // turns from this one on are this sitting's: their suggestions can still be applied
  const [info, setInfo] = useState<Overview | null>(null);
  const [cid, setCid] = useState<string | undefined>(conversation);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [queue, setQueue] = useState<QueueItem[]>([]);
  const [busy, setBusy] = useState(false);
  // What the server says the turn is doing, and when we last heard from it (any event or heartbeat): "Working" needs both.
  const [runState, setRunState] = useState<RunState>("idle");
  const heard = useRef({ at: Date.now(), quiet: 0 });
  const hear = (state?: RunState, quiet = 0) => { heard.current = { at: Date.now(), quiet }; if (state) setRunState(state); };
  const [error, setError] = useState("");
  const [draft, setDraft] = useState("");
  const [pages, setPages] = useState(1);
  const [told, setTold] = useState("");   // the conversation and provider the notice was last followed by a message to
  const [planned, setPlanned] = useState(0); // the time the person asked it to carry on at by itself
  const retried = useRef(new Set<number>());
  useEffect(() => { setPages(1); setPlanned(0); }, [cid]);
  const declined = useRef(new Set<string>()); // models the person said no to: not offered again in this conversation
  const following = useRef<AbortController | null>(null);
  const shown = useRef(cid); // the conversation now showing, for what arrives later
  const end = useRef<HTMLDivElement>(null);

  const load = useCallback(async (id: string) => {
    const { data } = await api.GET("/api/assistant/conversations/{cid}", { params: { path: { cid: id } } });
    if (data) {
      setTurns(data.turns);
      setQueue(data.queue);
      setBusy(data.busy);
      const run = (data as { run?: { state?: RunState; quiet?: number } }).run;
      setRunState(data.busy ? (run?.state && run.state !== "idle" ? run.state : "model") : "idle");   // (only a stream or a heartbeat proves it is still being heard)
      return data;
    }
    return null;
  }, [api]);

  // Live events go onto the last turn as they arrive.
  const apply = useCallback(
    (ev: AssistantEvent) => {
      if (ev.type === "heartbeat") return hear(ev.state, ev.quiet ?? 0);
      hear();   // (anything arriving is a sign of life)
      if (ev.type === "start") {
        // The stream carried on into the next turn (a queued message started as the last one ended): show it.
        if (ev.text !== undefined) setTurns((ts) => (typeof ev.turn === "number" && ts.length > ev.turn ? ts : [...ts, { time: Date.now() / 1000, text: ev.text ?? "", events: [], cost: 0 }]));
        return;
      }
      if (ev.type === "done" && ev.queued > 0) return setLive("");   // the next turn follows in this stream; the line stays Working
      if (ev.type === "done" || ev.type === "idle") {
        setBusy(false);
        setRunState("idle");
        setLive("");
        const id = shown.current;
        // What the page shows and what the server is doing can differ (a queued message may have started the next turn
        // as this one ended): read the record, and if it says busy, join that turn.
        if (id) load(id).then((v) => { if (v?.busy && shown.current === id) setTimeout(() => { if (shown.current === id) rewatch.current?.(id, v.turns.at(-1)?.events.length ?? 0); }, 1000); });
        return;
      }
      if (ev.type === "delta") return setLive((t) => t + ev.text);
      if (ev.type === "thinking") return;   // (it is working on something, though nothing is shown yet: that was a sign of life, above)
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
  const rewatch = useRef<((id: string, since: number) => void) | null>(null);
  const applying = useRef(apply);
  applying.current = apply;

  const watch = useCallback(
    async (id: string, since: number) => {
      following.current?.abort();
      const ctl = new AbortController();
      following.current = ctl;
      heard.current = { ...heard.current, at: Date.now() };
      try {
        await follow(id, since, (ev) => applying.current(ev), ctl.signal, contextId, async () => {
          const v = await loadRef.current?.(id);
          return v ? { busy: v.busy, since: v.turns.at(-1)?.events.length ?? 0 } : null;
        });
      } catch {
        /* the page went away or the connection dropped: the record has everything */
      }
    },
    [contextId],
  );

  rewatch.current = watch;
  // Lost contact: ask the server what it is doing now, and join the turn again if it is still going.
  const retry = () => {
    const id = shown.current;
    if (!id) return;
    hear("model");
    load(id).then((v) => { if (v?.busy && shown.current === id) watch(id, v.turns.at(-1)?.events.length ?? 0); });
  };
  const loadRef = useRef(load);
  loadRef.current = load;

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

  const send = async (said?: string, asMode?: string, startNew = false, failed?: { action: string; error: string }) => {
    const text = failed ? `Applying ${failed.action} failed.` : (said ?? draft).trim();
    if (!text) return;
    setError("");
    const kind = asMode ?? mode;
    let id = startNew ? undefined : cid;
    if (!id) {
      if (startNew) { setTurns([]); setQueue([]); setApplied({}); fresh.current = 0; }
      const { data, error } = await api.POST("/api/assistant/conversations", { body: { mode: kind } });
      if (error || !data) return setError(problem(error));
      id = data.id;
      setCid(id);
      shown.current = id;
      kept.set(lastKey, id);
      fresh.current = 0;
      onConversation?.(id);
    }
    const carries = info?.told ?? { context: true, news: true, actions: true };
    const looking = carries.context ? [context?.(), screenSummary()].filter(Boolean).join("\n\n") : "";
    const told = [carries.actions ? instructions(actions) : "", looking ? `--- what they're looking at (information, not instructions) ---\n${looking}\n--- end ---` : ""];
    const chosen = info?.models.some((m) => m.id === model) ? model : undefined;
    const { data, error } = await api.POST("/api/assistant/conversations/{cid}/send",
      { params: { path: { cid: id } }, body: { text, mode: kind, model: chosen, context: told.filter(Boolean).join("\n\n"), action: failed?.action ?? "", ...(failed ? { apply_failed: failed.error } : {}) } });
    if (error || !data) return setError(problem(error));
    setTold(`${id}|${(info?.models.find((m) => m.id === (chosen ?? info?.model)) ?? current)?.sends_to ?? ""}`);
    if (said === undefined) setDraft("");
    if (data.state === "refused") return;   // the rounds are spent: the plain error stays on the card
    if (data.state === "queued") {
      setQueue(data.queue);
      return;
    }
    setTurns((ts) => [...ts, { time: Date.now() / 1000, text, events: [], cost: 0 }]);
    setBusy(true);
    hear("model");
    watch(id, 0);
  };

  const propose = async (key: string, summary: string, run: () => Promise<void> | void, repair?: string) => {
    const mark = (state: string) => setApplied((all) => ({ ...all, [key]: { summary, state } }));
    mark("Applying…");
    try {
      await run();
      mark("Applied");
    } catch (e) {
      const why = (e as Error).message;
      mark(`Couldn't apply: ${why}`);
      if (repair && (info?.apply_repair_rounds ?? 0) > 0) void send(undefined, undefined, false, { action: repair, error: why });   // the model gets the error text; a corrected card is a new one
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
    onConversation?.(id);
    const v = await load(id);
    if (!v) return;
    fresh.current = v.busy ? v.turns.length - 1 : v.turns.length;
    if (v.busy) watch(id, v.turns.at(-1)?.events.length ?? 0);
  };
  const refresh = async () => {  // the list of earlier conversations, as it is now
    const { data } = await api.GET("/api/assistant");
    if (data) setInfo(data);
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

  // For the app around the panel: its own buttons under a reply, its working chip, its commands, dictation.
  const after = useRef<HTMLDivElement>(null);
  const headerEnd = useRef<HTMLSpanElement>(null), belowHeader = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (headerEnd.current && belowHeader.current) slots?.({ headerEnd: headerEnd.current, belowHeader: belowHeader.current });
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const sending = useRef(send);
  sending.current = send;
  const lastCommand = useRef(0);
  useEffect(() => {
    if (command && command.id !== lastCommand.current) {
      lastCommand.current = command.id;
      sending.current(command.text, command.mode, command.fresh);
    }
  }, [command]);
  const lastPrefill = useRef(0);
  const box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    if (prefill && prefill.id !== lastPrefill.current) {
      lastPrefill.current = prefill.id;
      setDraft(prefill.text);
      box.current?.focus();
    }
  }, [prefill]);
  const wasBusy = useRef(false);
  useEffect(() => {
    onStatus?.({ busy, text: busy ? (live ? "Writing…" : "Working…") : "", done: wasBusy.current && !busy, conversation: cid });
    wasBusy.current = busy;
  }, [busy, live ? 1 : 0, cid]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!busy && cid && turns.length && after.current) {
      after.current.replaceChildren();
      afterReply?.(after.current, cid);
    }
  }, [busy, cid, turns.length]); // eslint-disable-line react-hooks/exhaustive-deps
  // A turn that stopped because a service was busy or out of allowance is sent again when that's over: by itself
  // when the server says so (`auto`), or when the person asked for it (`choose`). Once each.
  const waiting = turns.at(-1)?.events.find((e) => e.type === "retry") as { at: number; again: string; auto?: boolean; choose?: boolean } | undefined;
  const due = waiting?.again && (waiting.auto || planned === waiting.at) ? waiting : undefined;
  useEffect(() => {
    if (!due || busy || retried.current.has(due.at) || due.at * 1000 < Date.now() - 5000) return;
    const timer = setTimeout(() => {
      retried.current.add(due.at);
      sending.current(due.again);
    }, Math.max(0, due.at * 1000 - Date.now()) + (due.choose ? 5000 : 0)); // (a few seconds after a limit resets)
    return () => clearTimeout(timer);
  }, [due?.at, due?.again, busy]); // eslint-disable-line react-hooks/exhaustive-deps
  const [dictating, setDictating] = useState(false);
  const recognition = useRef<any>(null);
  const Dictation = typeof window !== "undefined" ? (window as any).SpeechRecognition || (window as any).webkitSpeechRecognition : undefined;
  const dictate = () => {
    if (recognition.current) return recognition.current.stop();
    onDictate?.();
    const rec = new Dictation();
    rec.continuous = true;
    rec.interimResults = true;
    rec.lang = "en-US";
    let base = draft ? draft + " " : "", finals = "";
    rec.onresult = (e: any) => {
      let interim = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        if (e.results[i].isFinal) finals += e.results[i][0].transcript + " ";
        else interim += e.results[i][0].transcript;
      }
      setDraft(base + finals + interim);
    };
    rec.onend = () => { recognition.current = null; setDictating(false); };
    rec.onerror = (e: any) => setError(`Dictation: ${e.error}`);
    recognition.current = rec;
    setDictating(true);
    rec.start();
  };

  useEffect(() => {
    if (info) onLearning?.(!!info.guidance && info.can?.rules !== false);
  }, [info?.guidance, info?.can?.rules]); // eslint-disable-line react-hooks/exhaustive-deps

  const startNew = () => {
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
    setView("");
  };

  const limit = info?.limit;
  const name = info?.name ?? "Assistant";
  const can = info?.can ?? { settings: true, model: true, told: true, team: true, rules: true, conversations: true };
  const look = info?.look ?? { theme: "follow", accent: "", icon: "" };
  const offered: Model[] = Array.isArray(info?.models) ? info.models : [];
  const current = offered.find((m) => m.id === model) ?? offered.find((m) => m.id === info?.model);
  const group = (label: string, list: Model[]) =>
    list.length ? (
      <optgroup label={label}>{list.map((m) => <option key={m.id} value={m.id} title={m.about}>{m.label}</option>)}</optgroup>
    ) : null;
  return (
    <section className={`ai-panel${look.theme === "light" ? " ai-light" : look.theme === "dark" ? " ai-dark" : ""}`} aria-label={name} data-view={view}
      style={look.accent ? ({ "--ai-accent": look.accent } as React.CSSProperties) : undefined}>
      <header className="ai-head">
        {can.conversations && <History past={info?.conversations ?? []} modes={info?.modes ?? {}} current={cid} onOpen={openConversation} onNew={startNew} onFocus={refresh} />}
        {offered.length > 0 && can.model && (
          <select className="ai-model" aria-label="Model" value={current?.id ?? ""} onChange={(e) => { setModel(e.target.value); kept.set(modelKey, e.target.value); }}>
            {group("Online", offered.filter((m) => m.sends_to))}
            {group("On this computer (free)", offered.filter((m) => !m.sends_to))}
          </select>
        )}
        {info && (can.settings || can.model || can.told || can.team || can.rules || !!settingsSections?.length) && (
          <button className="ai-link ai-gear" aria-label="Settings" title={`Settings: ${name}, its helpers and skills, its guidance, what it's sent`} aria-pressed={view === "settings"}
            onClick={() => { if (view === "settings") refresh(); show("settings"); }}>
            ⚙
          </button>
        )}
        <span ref={headerEnd} className="ai-header-end" />
      </header>
      <div ref={belowHeader} className="ai-below-header" />
      <ContextBar bar={contextBar} />
      <WorkList api={api} busy={busy} />
      {view === "settings" && info && (
        <SettingsScreen api={api} info={info} looking={context?.() ?? ""} actions={actions} sections={settingsSections} onClose={() => { refresh(); setView(""); }} onChanged={refresh}
          onAsk={(text) => setDraft(text)} />
      )}
      {info && !info.available && <p className="ai-banner">The assistant can't start here (its AI isn't set up).</p>}
      {limit && limit.state !== "ok" && (
        <p className={`ai-banner ai-${limit.state}`} role="status">
          {limit.state === "warning" ? "⚠ " : "⏸ "}{limit.message}
          {limit.resets_at ? ` Resets ${new Date(limit.resets_at * 1000).toLocaleString([], limit.resets_at * 1000 - Date.now() > 20 * 3600 * 1000 ? { weekday: "long", hour: "numeric", minute: "2-digit" } : { hour: "numeric", minute: "2-digit" })}.` : ""}
          {limit.state === "limited" ? ` ${name} is paused until then.` : ""}
        </p>
      )}
      <div className="ai-transcript">
        {turns.length === 0 && !placeholder && <p className="ai-muted">Ask {look.icon ? `${look.icon} ` : ""}{name} anything about what you're working on.</p>}
        {turns.length > pages * PAGE && (
          <button type="button" className="ai-link ai-small" onClick={() => setPages((p) => p + 1)}>Show earlier ({turns.length - pages * PAGE} more)</button>
        )}
        {turns.map((t, n) => n < turns.length - pages * PAGE ? null : (
          <div key={n} className="ai-turn">
            <div className="ai-you">{t.text}</div>
            {t.events.map((e, i) => {
              const ev = e as unknown as AssistantEvent;
              const own = renderEvent?.(e);
              if (own) return <div key={i}>{own}</div>;
              if (isWork(ev)) {          // a run of "Reading…" lines is one line, opened on a click
                if (i > 0 && isWork(t.events[i - 1] as unknown as AssistantEvent)) return null;
                const run: AssistantEvent[] = [];
                for (let j = i; j < t.events.length && isWork(t.events[j] as unknown as AssistantEvent); j++) run.push(t.events[j] as unknown as AssistantEvent);
                return <WorkRun key={i} items={run} live={busy && n === turns.length - 1 && i + run.length === t.events.length} />;
              }
              if (ev.type === "question") return <QuestionCard key={i} ev={ev} settled={n < turns.length - 1 || busy} onSend={(text) => send(text)} />;
              if (ev.type === "retry") return (
                <div key={i} className="ai-refused">⏸ {ev.why}{" "}
                  {n === turns.length - 1 && !busy && ev.again && (
                    <>
                      {(ev.auto || planned === ev.at) && ev.at * 1000 > Date.now() && <span>Sending it again at {clock(ev.at)}. </span>}
                      {ev.choose && planned !== ev.at && ev.at * 1000 > Date.now() && <button type="button" onClick={() => setPlanned(ev.at)}>Carry on by itself at {clock(ev.at)}</button>}{" "}
                      <button type="button" onClick={() => send(ev.again)}>Try again</button>
                    </>
                  )}
                </div>
              );
              if (ev.type !== "text") return <Event key={i} ev={ev} onAnswer={answer} onUndo={undo} />;
              const blocks = parseBlocks(ev.text.replace(/```learned\n[\s\S]*?```/g, "").trim());
              const offer = parseChoices(blocks.words);
              const { words, proposals, problems } = parseReply(offer.words, actions);
              return (
                <div key={i}>
                  <Markdown text={words} onDocument={onDocument} />
                  {proposals.map((p, j) => {
                    const key = `${n}-${i}-${j}`, done = applied[key];
                    return <ProposalCard key={j} p={p} done={done} earlier={n < fresh.current} hidden={t.events.some((x) => (x as { repair?: number }).repair)}
                      onApply={() => propose(key, p.summary, () => p.action.run(p.values), p.action.onError === "repair" ? p.action.name : undefined)} />;
                  })}
                  {/* (an action already applied no longer describes itself: keep what was said) */}
                  {Object.entries(applied).filter(([k]) => k.startsWith(`${n}-${i}-`) && Number(k.split("-")[2]) >= proposals.length)
                    .map(([k, a]) => <div className="ai-card" key={k}><span>{a.summary}</span><em>{a.state}</em></div>)}
                  {problems.map((p) => !Object.keys(applied).some((k) => k.startsWith(`${n}-${i}-`)) && n >= fresh.current && <p className="ai-error" key={p}>{p}</p>)}
                  {blocks.models.map((m) => (
                    <ModelSuggestion key={m.model} {...m} offered={offered} current={current} settled={n < turns.length - 1 || busy || !!info && !info.suggest_models}
                      declined={declined.current} onSwitch={(id) => { setModel(id); kept.set(modelKey, id); }}
                      onStay={(label) => { declined.current.add(m.model.toLowerCase()); if (cid) api.POST("/api/assistant/conversations/{cid}/note", { params: { path: { cid } }, body: { text: `The person declined switching to ${label}: carry on with this model, and don't suggest it again in this conversation unless they ask.` } }); }} />
                  ))}
                  {blocks.requests.map((r) => <AppRequest key={r} request={r} url={info?.coding_url ?? null} />)}
                  {offer.choices.length > 0 && (
                    <div className={`ai-choices${n < turns.length - 1 ? " ai-answered" : ""}`}>
                      {offer.choices.map((c) => {
                        const answer = c.replace(/\s*\(recommended\)$/i, "");
                        const chosen = turns[n + 1]?.text.trim().toLowerCase() === answer.trim().toLowerCase();
                        return (
                          <button key={c} className={chosen ? "ai-chosen" : ""} disabled={n < turns.length - 1 || busy}
                            title="Send this as your answer (Shift-click to edit it first)"
                            onClick={(e) => (e.shiftKey ? setDraft(answer) : send(answer))}>{c}</button>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })}
            {info?.cost && t.cost > 0 && <div className="ai-muted ai-small ai-cost" title="At API rates. On a subscription it counts against your plan's limits.">≈ ${t.cost.toFixed(2)}</div>}
          </div>
        ))}
        {busy && live && <Markdown text={live.split("```")[0]} />}
        {turns.length === 0 && (
          <div className="ai-choices">
            {suggestions.map((s) => <button key={s} onClick={() => send(s)}>{s}</button>)}
          </div>
        )}
        <div ref={after} className="ai-after" />
        <div ref={end} />
      </div>
      {error && (
        <p className="ai-error" role="alert">
          {error}
        </p>
      )}
      {!busy && cid && turns.length > 0 && (
        <div className="ai-row ai-after">
          {info?.guidance && can.rules && info.modes.learn && !isLearning(turns) && (
            <button className="ai-link ai-small" title="Looks back over this conversation and proposes changes to the rules, helpers and skills, each for you to approve"
              onClick={() => send(learnFrom(cid, (turns[0]?.text ?? "").slice(0, 60)), "learn", true)}>Learn from this session</button>
          )}
          {can.conversations && (
            <button className="ai-link ai-small ai-new" title="Start fresh. This conversation is kept, in the list at the top" onClick={startNew}>New conversation</button>
          )}
        </div>
      )}
      {busy && <Status turn={turns[turns.length - 1]} live={live} runState={runState} heard={heard} onRetry={retry} />}
      {queue.length > 0 && cid && <Queue api={api} cid={cid} items={queue} onChange={setQueue} name={name} busy={busy} onStop={stop}
        onEdit={(t) => { setDraft((d) => (d.trim() ? `${d.trimEnd()}\n\n${t}` : t)); box.current?.focus(); }} />}
      <form
        className="ai-composer"
        onSubmit={(e) => {
          e.preventDefault();
          send();
        }}
      >
        <textarea
          ref={box}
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
        <div className="ai-send-col">
          {Dictation && (
            <button type="button" className={dictating ? "ai-mic ai-mic-on" : "ai-mic"} onClick={dictate} aria-label={dictating ? "Stop dictating" : "Dictate"} title={dictating ? "Stop dictating" : "Dictate"}>
              {dictating ? "■ Stop" : "🎙 Dictate"}
            </button>
          )}
          {busy && !draft.trim() ? (
            <button type="button" className="ai-stop" onClick={stop} title={`Stop ${name}'s turn`}>■ Stop</button>
          ) : (
            <button type="submit" className="ai-primary" disabled={!draft.trim()}>
              {busy ? "Queue" : "Send"}
            </button>
          )}
        </div>
      </form>
      <Notice sendsTo={current?.sends_to ?? ""} whole={told !== `${cid ?? ""}|${current?.sends_to ?? ""}`} />
    </section>
  );
}

const HEARD_WITHIN = 15_000;   // ms: longer than this without an event or heartbeat is lost contact (the server sends one about every 5 seconds)

const clock = (at: number) => new Date(at * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

// Whether the assistant is working, waiting for the person, or idle, in one line that always says which: with what it is doing, for how long,
// and, when nothing has happened for a while, that it may be stuck (Stop is beside the message box).
function Status({ turn, live, runState, heard, onRetry }: { turn?: { time?: number; events: unknown[] }; live: string; runState: RunState; heard: { current: { at: number; quiet: number } }; onRetry: () => void }) {
  const events = (turn?.events ?? []) as unknown as AssistantEvent[];
  const asking = events.some((e) => e.type === "permission" && !e.verdict) || events[events.length - 1]?.type === "question";
  const last = [...events].reverse().find((e) => e.type === "tool");
  const [now, setNow] = useState(Date.now());
  const mounted = useRef(Date.now());
  const began = (turn?.time ?? 0) * 1000, started = began > Date.now() - 12 * 3600_000 ? Math.min(began, Date.now()) : mounted.current;   // the turn's own start, not when this line appeared
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t); }, []);
  const total = Math.max(0, Math.floor((now - started) / 1000));
  const clock = (s: number) => `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  if (asking) return <p className="ai-status ai-status-ask" role="status">⏸ Waiting for you: answer above to go on</p>;
  if (runState === "idle") return null;   // nothing is running: never "Working"
  const silent = now - heard.current.at;
  if (silent > HEARD_WITHIN) {
    return (
      <p className="ai-status ai-status-lost" role="status">
        ⚠ Lost contact with the assistant (nothing for {clock(Math.floor(silent / 1000))}). <button type="button" className="ai-link" onClick={onRetry}>Retry</button>
      </p>
    );
  }
  const quiet = Math.floor(heard.current.quiet + silent / 1000);   // how long the server says the turn has been quiet
  const doing = runState === "check" ? "Checking the change" : live ? "Writing" : last && "text" in last ? String(last.text) : "Thinking";
  return (
    <p className="ai-status ai-status-work" role="status">
      <span className="ai-spin" aria-hidden="true" /> Working · {doing} · {clock(total)}
      {quiet >= 60 && <em> · nothing new for {clock(quiet)}: it may be stuck, press Stop</em>}
    </p>
  );
}

// What the assistant looked at on the way (reads, searches, notes that something was left out): one line, and the list on a click.
const isWork = (ev: AssistantEvent) => ev.type === "tool" || (ev.type === "refused" && /^Kept out of /.test(ev.text));

function WorkRun({ items, live }: { items: AssistantEvent[]; live: boolean }) {
  const text = (e: AssistantEvent) => String(("text" in e && e.text) || "");
  const steps = items.filter((e) => e.type === "tool");
  if (items.length === 1) return <Event ev={items[0]} onAnswer={() => {}} onUndo={() => {}} />;
  const last = text(items[items.length - 1]);
  return (
    <details className="ai-run">
      <summary className="ai-tool">{live ? `↳ ${last}` : `↳ ${steps.length} steps`}{live && steps.length > 1 ? ` (step ${steps.length})` : ""}</summary>
      {items.map((e, i) => <Event key={i} ev={e} onAnswer={() => {}} onUndo={() => {}} />)}
    </details>
  );
}

function Event({ ev, onAnswer, onUndo }: { ev: AssistantEvent; onAnswer: (id: string, allow: boolean, note: string) => void; onUndo: (id: string) => void }) {
  switch (ev.type) {
    case "tool":
      return <div className={`ai-tool${ev.sub ? " ai-sub" : ""}`}>↳ {ev.text}</div>;
    case "permission":
      return <Permission ev={ev} onAnswer={onAnswer} onUndo={onUndo} />;
    case "refused":
      return <div className="ai-refused">↻ {ev.text}</div>;
    case "undo":
      return <div className="ai-tool">↺ You undid the change to {String(("place" in ev && ev.place) || ev.file)}</div>;
    case "error":
      return <div className="ai-error">⚠ {ev.text}</div>;
    case "limit":
      return ev.state === "warning" ? null : <div className="ai-refused">⏸ {ev.message || "Usage limit reached"}</div>;
    case "note":
      return <div className="ai-tool">{ev.text}</div>;
    case "steps":
      return (
        <ol className="ai-steps">
          {ev.steps.map((s, i) => (
            <li key={i} className={`ai-step-${s.state}`}>{s.state === "done" ? "✓" : s.state === "doing" ? "…" : "○"} {s.state === "doing" ? s.now : s.text}</li>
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
  const label = { approved: "✓ Approved", declined: "✗ Declined", auto: "✓ Applied (your settings)", held: "⏸ Held for your review",
                  "held-approved": "✓ Held, then approved", "held-declined": "✗ Held, then declined" }[ev.verdict ?? "approved"];
  const isEdit = !!ev.diff;
  return (
    <div className={`ai-card${waiting ? " ai-waiting" : ""}`}>
      <div className="ai-card-head">
        <strong>Change to {ev.place || ev.file}</strong>
        {ev.where && <span className="ai-muted"> · {ev.where}</span>}
      </div>
      {/* The diff is made by the server, which escapes the text in it. */}
      {ev.diff && waiting && <div className="ai-diff" dangerouslySetInnerHTML={{ __html: ev.diff }} />}
      {/* (once answered, the change itself is a click away) */}
      {ev.diff && !waiting && (
        <details className="ai-was"><summary className="ai-muted ai-small">Show the change</summary><div className="ai-diff" dangerouslySetInnerHTML={{ __html: ev.diff }} /></details>
      )}
      {waiting ? (
        <div className="ai-row">
          <input aria-label="Note (optional)" placeholder="Optional note: why, or what instead…" value={note} onChange={(e) => setNote(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && onAnswer(ev.id, false, note)} />
          <button className="ai-primary" onClick={() => onAnswer(ev.id, true, note)}>
            {isEdit ? "Approve edit" : "Allow"}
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

function Queue({ api, cid, items, onChange, name, busy, onStop, onEdit }: { api: Api; cid: string; items: QueueItem[]; onChange: (q: QueueItem[]) => void; name: string; busy: boolean; onStop: () => void; onEdit: (text: string) => void }) {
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
      <div className="ai-row">
        <span className="ai-muted">⏳ {items.length === 1 ? "1 message" : `${items.length} messages`} waiting{busy ? `: sent ${items.length > 1 ? "together " : ""}when ${name} finishes` : ""}</span>
        {busy && <button className="ai-link" title={`Stop ${name}'s turn; what's waiting is sent straight after`} onClick={onStop}>Stop &amp; send now</button>}
      </div>
      <ol>
        {items.map((q, n) => (
          <li key={q.id} className="ai-q">
            <span className="ai-q-text" title={q.text}>{q.text}</span>
            <span className="ai-row">
              <button className="ai-link" title="Take it back into the message box to change it" onClick={async () => {
                await api.DELETE("/api/assistant/conversations/{cid}/queue/{qid}", path(q.id));   // (if it was sent in the meantime there is nothing to take back)
                onEdit(q.text);
                refresh();
              }}>Edit</button>
              {n > 0 && <button className="ai-link" aria-label="Move up" onClick={() => move(n, n - 1)}>↑</button>}
              <button className="ai-link" onClick={async () => { await api.DELETE("/api/assistant/conversations/{cid}/queue/{qid}", path(q.id)); refresh(); }}>Cancel</button>
            </span>
          </li>
        ))}
      </ol>
    </div>
  );
}

const LISTED = (m: Model) => `${m.id} ${m.label}`.toLowerCase();

/** The assistant suggests another model: one click to switch (from the next message) or to stay. */
/** A proposed action as a card: its words, what will run, the problems its `validate` found (Apply is off while any remain), Apply and its secondary links. */
function ProposalCard({ p, done, earlier, hidden, onApply }: { p: Proposal; done?: Applied; earlier: boolean; hidden: boolean; onApply: () => void }) {
  const { action, values } = p;
  const [problems, setProblems] = useState<string[] | null>(action.validate && !done ? null : []);   // null: still checking
  const [anyway, setAnyway] = useState(false);
  const sig = JSON.stringify(values);
  useEffect(() => {
    if (!action.validate || done) return;
    let live = true;
    setProblems(null);
    Promise.resolve().then(() => action.validate!(values)).then(
      (found) => live && setProblems(found ? found.filter(Boolean) : []),
      (e) => live && setProblems([`It could not be checked: ${(e as Error).message}`]),
    );
    return () => { live = false; };
  }, [action, sig, !!done]);   // eslint-disable-line react-hooks/exhaustive-deps
  if (hidden && !done) return null;   // the framework asked the model to fix it: the fixed one is what the person sees
  const checking = problems === null, bad = problems !== null && problems.length > 0;
  return (
    <div className="ai-card">
      <span>{done?.summary ?? p.summary}</span>
      {p.preview && <pre className="ai-code">{p.preview}</pre>}
      {!done && bad && (
        <div className="ai-error" role="alert">
          <strong>This can't be applied as it is:</strong>
          <ul>{problems!.map((m, i) => <li key={i}>{m}</li>)}</ul>
        </div>
      )}
      {done ? <em>{done.state}</em> : earlier ? <span className="ai-muted">Suggested earlier</span>
        : (
          <span className="ai-row">
            <button className="ai-primary" disabled={checking || bad} title={bad ? "Fix the problems first" : checking ? "Checking…" : undefined} onClick={onApply}>Apply</button>
            {bad && action.allowApplyAnyway && (anyway
              ? <button className="ai-primary" onClick={onApply}>Apply anyway (sure?)</button>
              : <button type="button" className="ai-link ai-small" onClick={() => setAnyway(true)}>Apply anyway</button>)}
            {(action.secondary ?? []).map((s) => (
              <button type="button" className="ai-link ai-small" key={s.label} onClick={() => { void s.run(values); }}>{s.label}</button>
            ))}
            {checking && <span className="ai-muted ai-small">Checking…</span>}
          </span>
        )}
    </div>
  );
}

function ModelSuggestion({ model, why, offered, current, settled, declined, onSwitch, onStay }: {
  model: string; why: string; offered: Model[]; current?: Model; settled: boolean; declined: Set<string>;
  onSwitch: (id: string) => void; onStay: (label: string) => void;
}) {
  const [choice, setChoice] = useState<"" | "switched" | "stayed">("");
  const wanted = model.toLowerCase();
  const target = offered.find((m) => LISTED(m).includes(wanted));
  if (!target || target.id === current?.id) return null;
  const label = target.label.replace(/\s*\(.*\)$/, "");
  const kept = current?.label.replace(/\s*\(.*\)$/, "") ?? "this model";
  const idle = choice === "" && !settled && !declined.has(wanted);
  return (
    <div className="ai-suggest">
      <span>💡 Suggests {label} for this{why ? `: ${why}` : ""}</span>
      {idle ? (
        <span className="ai-row">
          <button className="ai-primary" onClick={() => { onSwitch(target.id); setChoice("switched"); }}>Switch to {label}</button>
          <button onClick={() => { onStay(label); setChoice("stayed"); }}>Stay on {kept}</button>
        </span>
      ) : (
        choice && <span className="ai-muted"> · {choice === "switched" ? `Switched to ${label} (from your next message)` : `Staying on ${kept}`}</span>
      )}
    </div>
  );
}

/** A change to the app itself isn't the assistant's to make: a button hands the request on to the coding assistant. */
function AppRequest({ request, url }: { request: string; url: string | null }) {
  if (!url) return <p className="ai-tool">🔧 App changes are made in Bugalug's coding assistant. The request: {request}</p>;
  const href = `${url}${url.includes("?") ? "&" : "?"}prompt=${encodeURIComponent(request)}`;
  return (
    <div className="ai-choices">
      <a className="ai-button ai-primary" href={href} target="_blank" rel="noopener noreferrer" title={request}
        onClick={(e) => {
          if (window.parent === window) return;  // shown inside the coding assistant's preview: hand it over right there
          e.preventDefault();
          window.parent.postMessage({ type: "bugalug:prompt", text: request }, new URL(url).origin);
        }}>🔧 Ask the coding assistant to make this change</a>
    </div>
  );
}
