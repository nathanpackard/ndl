// The panel's "ask" mode: one question, one answer, nothing kept. A small piece of plain DOM (no React, no models, no queue, no stream, no stored
// conversation) for a place that only answers questions and points to where things are (Bugalug's Guide). The server answers
// `POST <base>/ask` with { text, links: [{ label, href }] }; nothing is stored anywhere, so a reload starts clean. Everything is shown as text,
// never as HTML, and a link is followed only when it is a path on this site ("/…", never "//…").
export interface AskLink { label: string; href: string }
export interface AskWalk { doc: string; step: number; of?: number }
export interface AskAnswer { text?: string; error?: string; links?: AskLink[]; suggestions?: string[]; walk?: AskWalk }
export interface AskButton { label: string; primary?: boolean; onClick: () => void }
export interface AskOptions {
  transport: "ask";
  /** The question is posted to `${base}/ask`. */
  base: string;
  /** What else to send with the question (the page the person is on, say): called for each one. */
  extra?: () => Record<string, unknown>;
  placeholder?: string;
  /** A line above the conversation. */
  note?: string;
  /** The first thing the assistant says. */
  greeting?: string;
  /** How many of the last turns go with each question (default 6): the thread is kept in memory for this open page only. */
  turns?: number;
  /** The question button's words (default "Ask"). */
  button?: string;
  label?: string;
  fetcher?: typeof fetch;
}
export interface AskHandle {
  /** Ask a question as the person would. */
  ask(question: string): Promise<void>;
  /** Say something as the assistant, with links and buttons; returns a way to take it away again. */
  post(text: string, more?: { links?: AskLink[]; buttons?: AskButton[] }): { remove(): void };
  /** Forget the conversation and the walk, and start again from the greeting. */
  startOver(): void;
  focus(): void;
}

const el = <K extends keyof HTMLElementTagNameMap>(tag: K, cls = "", text = ""): HTMLElementTagNameMap[K] => {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text) e.textContent = text;
  return e;
};
export const safeLink = (href: unknown): href is string => typeof href === "string" && href.startsWith("/") && !href.startsWith("//");

export function mountAsk(host: HTMLElement, o: AskOptions): AskHandle {
  const fetcher = o.fetcher ?? ((...a: Parameters<typeof fetch>) => fetch(...a));
  host.classList.add("ai-ask");
  const log = el("div", "ai-ask-log");
  log.setAttribute("aria-live", "polite");
  log.setAttribute("role", "log");
  const form = el("form", "ai-ask-form");
  const input = el("textarea");
  input.rows = 2;
  input.maxLength = 1000;
  input.placeholder = o.placeholder ?? "Ask a question";
  input.setAttribute("aria-label", o.label ?? "Ask a question");
  const send = el("button", "ai-ask-btn ai-ask-primary", o.button ?? "Ask");
  send.type = "submit";
  const over = el("button", "ai-ask-btn ai-ask-over", "Start over");
  over.type = "button";
  const row = el("div", "ai-ask-row ai-ask-actions");
  row.append(over, send);
  form.append(input, row);
  host.append(...(o.note ? [el("p", "ai-ask-note", o.note)] : []), log, form);

  // The thread lives in this variable and nowhere else: not storage, not the server. A reload or "Start over" empties it.
  let thread: { role: "me" | "guide"; text: string }[] = [];
  let walk: AskWalk | undefined;
  let tray: HTMLElement | undefined;
  const dropTray = () => { tray?.remove(); tray = undefined; };

  const post: AskHandle["post"] = (text, more = {}) => {
    const turn = el("div", "ai-ask-turn");
    turn.append(el("p", "ai-ask-say", text));
    for (const l of more.links ?? []) {
      if (!safeLink(l.href)) continue;
      const a = el("a", "ai-ask-link", "Take me there: " + l.label);
      a.href = l.href;
      turn.append(a);
    }
    if (more.buttons?.length) {
      const row = el("div", "ai-ask-row");
      for (const b of more.buttons) {
        const x = el("button", "ai-ask-btn" + (b.primary ? " ai-ask-primary" : ""), b.label);
        x.type = "button";
        x.addEventListener("click", b.onClick);
        row.append(x);
      }
      turn.append(row);
    }
    log.append(turn);
    log.scrollTop = log.scrollHeight;
    return { remove: () => turn.remove() };
  };
  const you = (text: string) => {
    log.append(el("div", "ai-ask-you", text));
    log.scrollTop = log.scrollHeight;
  };
  const suggest = (picks: string[]) => {
    dropTray();
    const shown = picks.filter((p) => typeof p === "string" && p.trim()).slice(0, 3);
    if (!shown.length) return;
    tray = el("div", "ai-ask-row ai-ask-suggest");
    for (const p of shown) {
      const b = el("button", "ai-ask-btn", p);
      b.type = "button";
      b.addEventListener("click", () => { void ask(p); });
      tray.append(b);
    }
    log.append(tray);
    log.scrollTop = log.scrollHeight;
  };
  const keep = (role: "me" | "guide", text: string) => { thread = [...thread, { role, text }].slice(-(o.turns ?? 6)); };
  async function ask(question: string): Promise<void> {
    dropTray();
    you(question);
    send.disabled = true;
    const history = thread;   // (what was said before this question)
    try {
      const r = await fetcher(`${o.base}/ask`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, history, ...(walk ? { walk: { doc: walk.doc, step: walk.step } } : {}), ...o.extra?.() }) });
      const j = (await r.json()) as AskAnswer;
      const said = j.text || j.error || "No answer.";
      keep("me", question);
      keep("guide", said);
      walk = j.walk;
      post(said, { links: j.links });
      suggest(j.suggestions ?? []);
    } catch {
      post("I couldn’t reach the server. Try again.");
    }
    send.disabled = false;
  }
  const startOver = () => {
    thread = [];
    walk = undefined;
    tray = undefined;
    log.textContent = "";
    if (o.greeting) post(o.greeting);
  };
  over.addEventListener("click", startOver);
  input.addEventListener("keydown", (ev) => {
    if (ev.key === "Enter" && !ev.shiftKey) { ev.preventDefault(); form.requestSubmit(); }
  });
  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const q = input.value.trim();
    if (!q) return;
    input.value = "";
    void ask(q);
  });
  if (o.greeting) post(o.greeting);
  return { ask, post, startOver, focus: () => input.focus() };
}
