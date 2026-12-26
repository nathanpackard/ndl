// ai-assistant toolkit, web side: the panel's contract, with a pretend server (and a pretend event stream).
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fakeServer } from "../app-server/testing";
import { AssistantPanel } from "./AssistantPanel";

const openTab = async (tab: string) => {  // ⚙, then one of its tabs
  await userEvent.click(await screen.findByRole("button", { name: "Settings" }));
  await userEvent.click(await screen.findByRole("tab", { name: tab }));
};
const openSent = async () => {  // what each message carries: folded under the assistant's own tab, else a tab
  await userEvent.click(await screen.findByRole("button", { name: "Settings" }));
  await screen.findAllByRole("tab");
  const own = screen.queryByRole("tab", { name: "What’s sent" });
  await userEvent.click(own ?? (await screen.findByText("What’s sent", { selector: "summary" })));
};
const overview = (limit: Record<string, unknown> = { state: "ok", message: "", resets_at: null, kind: null, utilization: null }) => ({
  available: true, name: "Chef", modes: { chat: "Conversation" }, models: [], model: "", team: false, limit, conversations: [],
});
const sse = (...events: object[]) => ({ type: "text/event-stream", text: events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join("") });
const permission = { type: "permission", id: "r1", tool: "Edit", file: "notes/a.md", place: "your notes", where: "line 3",
                     diff: "The <del>cold</del><ins>warm</ins> day." };

afterEach(() => {
  cleanup();
  localStorage.clear();
});

describe("AssistantPanel", () => {
  it("sends, follows the reply, and asks before an edit", async () => {
    const server = fakeServer({
      "GET /api/assistant": () => overview(),
      "POST /api/assistant/conversations": () => ({ id: "c1" }),
      "POST /api/assistant/conversations/{cid}/send": () => ({ state: "started", queue: [] }),
      "GET /api/assistant/conversations/{cid}/stream": () => sse({ type: "start", turn: 0 }, { type: "text", text: "Warming it up." }, permission),
      "GET /api/assistant/conversations/{cid}": () => ({ id: "c1", title: "", mode: "chat", busy: true, queue: [],
        turns: [{ time: 1, text: "Make it warmer", cost: 0, events: [{ type: "text", text: "Warming it up." }, permission] }] }),
      "POST /api/assistant/approvals/{rid}": () => ({ ok: true, message: "" }),
    });
    const onConversation = vi.fn();
    render(<AssistantPanel onConversation={onConversation} />);
    await userEvent.type(await screen.findByLabelText("Message to Chef"), "Make it warmer");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Warming it up.")).toBeTruthy();
    expect(onConversation).toHaveBeenCalledWith("c1");
    expect(screen.getByText(/Change to your notes/)).toBeTruthy();
    expect(screen.getByText("warm").tagName).toBe("INS");
    await userEvent.type(screen.getByLabelText("Note (optional)"), "nice");
    await userEvent.click(screen.getByRole("button", { name: "Approve edit" }));
    expect(server.calls("POST /api/assistant/approvals/{rid}")[0]).toMatchObject({ params: { rid: "r1" }, body: { allow: true, note: "nice" } });
    expect(server.unknown.filter((u) => !u.endsWith("/api/assistant/work"))).toEqual([]);
  });

  it("joins the next turn when the record says it is still working after one ended", async () => {
    let reads = 0;
    const server = fakeServer({
      "GET /api/assistant": () => overview(),
      "GET /api/assistant/conversations/{cid}/stream": () => sse({ type: "text", text: "Step one." }, { type: "done", cost: 0, error: false, queued: 1 }),
      // busy on the first read (the page opening) and the second (just after the turn ended: the queued message started the next one), then not
      "GET /api/assistant/conversations/{cid}": () => ({ id: "c1", title: "", mode: "chat", busy: ++reads <= 2, queue: [],
        turns: [{ time: 1, text: "go", cost: 0, events: [{ type: "text", text: "Step one." }] }] }),
    });
    render(<AssistantPanel conversation="c1" />);
    await waitFor(() => expect(server.calls("GET /api/assistant/conversations/{cid}/stream").length).toBe(2), { timeout: 4000 });
    await waitFor(() => expect(screen.queryByRole("status")).toBeNull(), { timeout: 4000 });  // and settles when it is over
  });

  it("goes on into the next turn in the same stream when a queued message starts as one ends", async () => {
    let streams = 0;
    const server = fakeServer({
      "GET /api/assistant": () => overview(),
      "GET /api/assistant/conversations/{cid}/stream": () => (++streams, sse({ type: "text", text: "Part one." }, { type: "done", cost: 0, error: false, queued: 1 },
        { type: "start", text: "and then this" }, { type: "text", text: "Part two." }, { type: "done", cost: 0, error: false, queued: 0 })),
      // (the record, as it is once both turns are over: what the page read from the stream is what the record says)
      "GET /api/assistant/conversations/{cid}": () => ({ id: "c1", title: "", mode: "chat", busy: streams === 0, queue: [],
        turns: streams === 0 ? [{ time: 1, text: "go", cost: 0, events: [] }] : [
          { time: 1, text: "go", cost: 0, events: [{ type: "text", text: "Part one." }] },
          { time: 2, text: "and then this", cost: 0, events: [{ type: "text", text: "Part two." }] }] }),
    });
    render(<AssistantPanel conversation="c1" />);
    expect(await screen.findByText("Part two.")).toBeTruthy();
    expect(screen.getByText("Part one.")).toBeTruthy();
    expect(screen.getByText("and then this")).toBeTruthy();                     // the next turn is shown, as the person wrote it
    await waitFor(() => expect(screen.queryByRole("status")).toBeNull());
    expect(server.calls("GET /api/assistant/conversations/{cid}/stream").length).toBe(1);   // one stream, not a second one joined later
  });

  it("says Working only while the server says a turn is running and has been heard from", async () => {
    fakeServer({
      "GET /api/assistant": () => overview(),
      "GET /api/assistant/conversations/{cid}/stream": () => sse({ type: "heartbeat", state: "tool", quiet: 0 }),
      "GET /api/assistant/conversations/{cid}": () => ({ id: "c1", title: "", mode: "chat", busy: true, queue: [],
        turns: [{ time: Date.now() / 1000, text: "go", cost: 0, events: [] }] }),
    });
    render(<AssistantPanel conversation="c1" />);
    expect((await screen.findByRole("status")).textContent).toMatch(/Working/);
    cleanup(); localStorage.clear();
    // the server says nothing is running (though the page last heard "busy"): never Working
    fakeServer({
      "GET /api/assistant": () => overview(),
      "GET /api/assistant/conversations/{cid}/stream": () => sse({ type: "heartbeat", state: "idle" }),
      "GET /api/assistant/conversations/{cid}": () => ({ id: "c1", title: "", mode: "chat", busy: true, queue: [],
        turns: [{ time: Date.now() / 1000, text: "go", cost: 0, events: [] }] }),
    });
    render(<AssistantPanel conversation="c1" />);
    await screen.findByLabelText("Message to Chef");
    await new Promise((r) => setTimeout(r, 100));
    expect(screen.queryByText(/Working/)).toBeNull();
  });

  it("says it lost contact when nothing is heard for 15 seconds, and Retry joins the turn again", async () => {
    vi.useFakeTimers({ toFake: ["Date", "setInterval", "clearInterval"] });
    try {
      let streams = 0;
      const server = fakeServer({
        "GET /api/assistant": () => overview(),
        "GET /api/assistant/conversations/{cid}/stream": () => (++streams === 1 ? new Promise(() => {}) : sse({ type: "heartbeat", state: "model" })), // the first goes quiet
        "GET /api/assistant/conversations/{cid}": () => ({ id: "c1", title: "", mode: "chat", busy: true, queue: [],
          turns: [{ time: Date.now() / 1000, text: "go", cost: 0, events: [] }] }),
      });
      render(<AssistantPanel conversation="c1" />);
      expect((await screen.findByRole("status")).textContent).toMatch(/Working/);
      await vi.advanceTimersByTimeAsync(16_000);
      expect((await screen.findByRole("status")).textContent).toMatch(/Lost contact/);
      expect(screen.queryByText(/Working/)).toBeNull();
      await userEvent.click(screen.getByRole("button", { name: "Retry" }));
      await vi.advanceTimersByTimeAsync(1500);
      expect(server.calls("GET /api/assistant/conversations/{cid}/stream").length).toBe(2);
      expect((await screen.findByRole("status")).textContent).toMatch(/Working/);
    } finally {
      vi.useRealTimers();
    }
  });

  it("counts the time from when the turn began, not from when the page showed it", async () => {
    fakeServer({
      "GET /api/assistant": () => overview(),
      "GET /api/assistant/conversations/{cid}/stream": () => sse({ type: "text", text: "Part one." }),
      "GET /api/assistant/conversations/{cid}": () => ({ id: "c1", title: "", mode: "chat", busy: true, queue: [],
        turns: [{ time: Date.now() / 1000 - 195, text: "go", cost: 0, events: [{ type: "tool", text: "Reading" }] }] }),
    });
    render(<AssistantPanel conversation="c1" />);
    expect(await screen.findByText(/Working · Reading · 3:1\d/)).toBeTruthy();
  });

  it("shows the model's words and that it is thinking as they come", async () => {
    fakeServer({
      "GET /api/assistant": () => overview(),
      "GET /api/assistant/conversations/{cid}/stream": () => sse({ type: "thinking" }, { type: "delta", text: "Let me look at" }, { type: "delta", text: " the server." }),
      "GET /api/assistant/conversations/{cid}": () => ({ id: "c1", title: "", mode: "chat", busy: true, queue: [],
        turns: [{ time: Date.now() / 1000, text: "go", cost: 0, events: [] }] }),
    });
    render(<AssistantPanel conversation="c1" />);
    expect(await screen.findByText(/Let me look at the server\./)).toBeTruthy();
    expect(screen.getByRole("status").textContent).toMatch(/Writing/);
  });

  it("takes up a stream that dropped before the turn was over", async () => {
    let streams = 0;
    const server = fakeServer({
      "GET /api/assistant": () => overview(),
      "GET /api/assistant/conversations/{cid}/stream": () => (++streams === 1 ? sse({ type: "text", text: "Part one." })
        : sse({ type: "text", text: "Part two." }, { type: "done", cost: 0, error: false, queued: 0 })),
      "GET /api/assistant/conversations/{cid}": () => ({ id: "c1", title: "", mode: "chat", busy: streams < 2, queue: [],
        turns: [{ time: 1, text: "go", cost: 0, events: [{ type: "text", text: "Part one." }] }] }),
    });
    render(<AssistantPanel conversation="c1" />);
    await waitFor(() => expect(server.calls("GET /api/assistant/conversations/{cid}/stream").length).toBe(2), { timeout: 4000 });
  });

  it("folds a run of reading lines into one, and hides a finished change until asked", async () => {
    const answered = { ...permission, verdict: "approved" };
    const tools = ["Reading the notes", "Searching the book", "Reading part 2"].map((text) => ({ type: "tool", text }));
    fakeServer({
      "GET /api/assistant": () => overview(),
      "GET /api/assistant/conversations/{cid}": () => ({ id: "c3", title: "t", mode: "chat", busy: false, queue: [],
        turns: [{ time: 1, text: "look it over", cost: 0, events: [...tools, answered, { type: "text", text: "Done." }] }] }),
    });
    render(<AssistantPanel conversation="c3" />);
    expect(await screen.findByText("Done.")).toBeTruthy();
    const run = screen.getByText(/3 steps/).closest("details") as HTMLDetailsElement;
    expect(run.open).toBe(false);                                               // one line, not three
    expect(screen.getByText(/Change to your notes/)).toBeTruthy();              // what was changed still says so
    const shown = screen.getByText("Show the change").closest("details") as HTMLDetailsElement;
    expect(shown.open).toBe(false);                                             // the change itself is a click away
    await userEvent.click(screen.getByText("Show the change"));
    expect(shown.open).toBe(true);
  });

  it("says plainly whether it is working or waiting for the person", async () => {
    const turn = (events: object[]) => ({ id: "c4", title: "t", mode: "chat", busy: true, queue: [], turns: [{ time: 1, text: "go", cost: 0, events }] });
    fakeServer({
      "GET /api/assistant": () => overview(),
      "GET /api/assistant/conversations/{cid}": () => turn([{ type: "tool", text: "Reading part 2" }]),
      "GET /api/assistant/conversations/{cid}/stream": () => sse({ type: "start", turn: 0 }),
    });
    render(<AssistantPanel conversation="c4" />);
    expect((await screen.findByRole("status")).textContent).toMatch(/Working · Reading part 2 · 0:0/);
    cleanup(); localStorage.clear();
    fakeServer({
      "GET /api/assistant": () => overview(),
      "GET /api/assistant/conversations/{cid}": () => turn([{ type: "tool", text: "Reading part 2" }, permission]),
      "GET /api/assistant/conversations/{cid}/stream": () => sse({ type: "start", turn: 0 }),
    });
    render(<AssistantPanel conversation="c4" />);
    const waiting = await screen.findByText(/Waiting for you/);
    expect(waiting.textContent).not.toMatch(/Working/);
  });

  it("queues what's sent while it works, and the person can edit or cancel it", async () => {
    let queue = [{ id: "q1", text: "also fix the title", time: 1, editing: false }];
    fakeServer({
      "GET /api/assistant": () => overview(),
      "GET /api/assistant/conversations/{cid}": () => ({ id: "c2", title: "t", mode: "chat", busy: true, queue,
        turns: [{ time: 1, text: "first", cost: 0, events: [] }] }),
      "GET /api/assistant/conversations/{cid}/stream": () => new Promise(() => {}), // still working
      "POST /api/assistant/conversations/{cid}/send": ({ body }) => {
        queue = [...queue, { id: "q2", text: body.text, time: 2, editing: false }];
        return { state: "queued", queue };
      },
      "GET /api/assistant/conversations/{cid}/queue": () => queue,
      "PATCH /api/assistant/conversations/{cid}/queue/{qid}": ({ params, body }) => {
        queue = queue.map((q) => (q.id === params.qid ? { ...q, ...body } : q));
        return queue.find((q) => q.id === params.qid);
      },
      "DELETE /api/assistant/conversations/{cid}/queue/{qid}": ({ params }) => {
        queue = queue.filter((q) => q.id !== params.qid);
        return { ok: true, message: "" };
      },
    });
    render(<AssistantPanel conversation="c2" />);
    expect(await screen.findByText("also fix the title")).toBeTruthy();
    expect(screen.getByRole("button", { name: "■ Stop" })).toBeTruthy();
    await userEvent.type(screen.getByLabelText("Message to Chef"), "and the ending");
    await userEvent.click(screen.getByRole("button", { name: "Queue" }));
    expect(await screen.findByText("and the ending")).toBeTruthy();
    await userEvent.click(screen.getAllByRole("button", { name: "Edit" })[0]);   // editing takes it back into the message box
    await waitFor(() => expect((screen.getByLabelText("Message to Chef") as HTMLTextAreaElement).value).toBe("also fix the title"));
    await waitFor(() => expect(screen.getByLabelText("Waiting to send").textContent).not.toContain("also fix the title"));   // (not waiting any more)
    expect(screen.queryByLabelText("Edit queued message")).toBeNull();
    await userEvent.type(screen.getByLabelText("Message to Chef"), " too");
    await userEvent.click(screen.getByRole("button", { name: "Queue" }));
    expect(await screen.findByText("also fix the title too")).toBeTruthy();
    await userEvent.click(screen.getAllByRole("button", { name: "Cancel" })[0]);
    await waitFor(() => expect(screen.queryByText("and the ending")).toBeNull());
  });

  it("shows a decided edit with undo, and says plainly when the usage limit is reached", async () => {
    const server = fakeServer({
      "GET /api/assistant": () => overview({ state: "limited", message: "Chef's 5-hour limit is reached.", resets_at: null, kind: "five_hour", utilization: 1 }),
      "GET /api/assistant/conversations/{cid}": () => ({ id: "c3", title: "t", mode: "chat", busy: false, queue: [],
        turns: [{ time: 1, text: "warmer", cost: 0, events: [{ ...permission, verdict: "approved", note: "", undoable: true }] }] }),
      "POST /api/assistant/edits/{rid}/undo": () => ({ ok: true, message: "Undone." }),
    });
    render(<AssistantPanel conversation="c3" />);
    expect(await screen.findByText(/5-hour limit is reached/)).toBeTruthy();
    expect(await screen.findByText("✓ Approved")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(server.calls("POST /api/assistant/edits/{rid}/undo")[0].params).toEqual({ rid: "r1" });
  });

  it("offers the person's models, tells what they're looking at, and does a suggestion only when applied", async () => {
    const answer = 'I can redraw it.\n```action\n{"do": "redraw", "shot": 2}\n```\n```choices\nMake it darker (recommended)\nLeave it\n```';
    const events = [{ type: "text", text: answer }];
    const server = fakeServer({
      "GET /api/assistant": () => ({ ...overview(), model: "ollama:qwen", models: [
        { id: "claude:sonnet", label: "Sonnet (your Claude login)", provider: "claude", sends_to: "Anthropic" },
        { id: "ollama:qwen", label: "qwen", provider: "ollama", sends_to: "" }] }),
      "POST /api/assistant/conversations": () => ({ id: "c4" }),
      "POST /api/assistant/conversations/{cid}/send": () => ({ state: "started", queue: [] }),
      "GET /api/assistant/conversations/{cid}/stream": () => sse({ type: "start", turn: 0 }, ...events, { type: "done", cost: 0, error: false, queued: 0 }),
      "GET /api/assistant/conversations/{cid}": () => ({ id: "c4", title: "", mode: "chat", busy: false, queue: [],
        turns: [{ time: 1, text: "Shot 2 is dull", cost: 0, events }] }),
    });
    const run = vi.fn();
    const redraw = { name: "redraw", description: "Draw a shot again.", fields: { shot: "number" }, describe: () => "Redraw shot 2", preview: () => "draw(shot=2)\nsave()", run };
    render(<><button disabled>Approve</button><AssistantPanel contextId="kite" context={() => "The storyboard: a kite."} actions={[redraw]} /></>);
    const model = await screen.findByLabelText("Model");
    expect((model as HTMLSelectElement).value).toBe("ollama:qwen");
    await userEvent.selectOptions(model, "claude:sonnet");
    expect(screen.getByText(/sent to Anthropic/)).toBeTruthy();
    await userEvent.type(screen.getByLabelText("Message to Chef"), "Shot 2 is dull");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("I can redraw it.")).toBeTruthy();
    const sent = server.calls("POST /api/assistant/conversations/{cid}/send")[0].body;
    expect(sent.model).toBe("claude:sonnet");
    expect(sent.context).toContain("The storyboard: a kite.");
    expect(sent.context).toContain("What is on the screen right now:");
    expect(sent.context).toContain("Buttons switched off: Approve.");
    expect(sent.context).toContain("redraw: Draw a shot again.");
    expect(run).not.toHaveBeenCalled();
    expect(screen.getByText(/draw\(shot=2\)/).textContent).toBe("draw(shot=2)\nsave()"); // all of it, before Apply
    expect(screen.queryByRole("button", { name: "Team" })).toBeNull(); // no helpers: no sign of them
    await userEvent.click(await screen.findByRole("button", { name: "Apply" }));
    expect(run).toHaveBeenCalledWith({ shot: 2 });
    expect(await screen.findByText("Applied")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Make it darker (recommended)" })).toBeTruthy();
  });

  it("opens an earlier conversation, and shows what it will be told", async () => {
    const server = fakeServer({
      "GET /api/assistant": () => ({ ...overview(), conversations: [{ id: "old", title: "About the ending", created: 1, updated: 1, mode: "chat", turns: 1 }] }),
      "GET /api/assistant/conversations/{cid}": () => ({ id: "old", title: "About the ending", mode: "chat", busy: false, queue: [],
        turns: [{ time: 1, text: "Is it too sad?", cost: 0, events: [{ type: "text", text: "A little." }] }] }),
    });
    const onConversation = vi.fn();
    render(<AssistantPanel context={() => "Chapter nine."} onConversation={onConversation} />);
    const earlier = await screen.findByLabelText("Conversations");
    await userEvent.selectOptions(earlier, await screen.findByRole("option", { name: /About the ending/ }));
    expect(await screen.findByText("A little.")).toBeTruthy();
    expect(onConversation).toHaveBeenCalledWith("old");  // the app is told which conversation is showing
    await openSent();
    expect(screen.getByText("Chapter nine.")).toBeTruthy();
    expect(server.unknown.filter((u) => !u.endsWith("/api/assistant/work"))).toEqual([]);
  });

  it("offers Learn from this session, which opens the learn mode on that conversation", async () => {
    const files = { helpers: true, files: [{ kind: "agent", name: "editor", file: ".claude/agents/editor.md", text: "Be kind." }] };
    const server = fakeServer({
      "GET /api/assistant": () => ({ ...overview(), guidance: true, modes: { chat: "Conversation", learn: "Learn from this session" } }),
      "GET /api/assistant/conversations/{cid}": () => ({ id: "c9", title: "t", mode: "chat", busy: false, queue: [],
        turns: [{ time: 1, text: "make it shorter", cost: 0, events: [{ type: "text", text: "Done." }] }] }),
      "POST /api/assistant/conversations": () => ({ id: "n1" }),
      "POST /api/assistant/conversations/{cid}/send": () => ({ state: "started", queue: [] }),
      "GET /api/assistant/conversations/{cid}/stream": () => sse({ type: "start", turn: 0 }, { type: "done", cost: 0 }),
      "GET /api/assistant/guidance": () => files,
      "PUT /api/assistant/guidance": () => files,
      "GET /api/assistant/team": () => ({ agents: [], skills: [], nodes: [], edges: [], findings: [], connections: [], can_connect: false }),
    });
    render(<AssistantPanel conversation="c9" />);
    await userEvent.click(await screen.findByRole("button", { name: "Learn from this session" }));
    await waitFor(() => expect(server.calls("POST /api/assistant/conversations")[0].body).toEqual({ mode: "learn" }));
    await waitFor(() => expect(JSON.stringify(server.calls("POST /api/assistant/conversations/{cid}/send")[0].body)).toContain("[Learn from conversation c9]"));
  });

  it("doesn't offer Learn from this session inside a learning conversation", async () => {
    fakeServer({
      "GET /api/assistant": () => ({ ...overview(), guidance: true, modes: { chat: "Conversation", learn: "Learn from this session" } }),
      "GET /api/assistant/conversations/{cid}": () => ({ id: "l1", title: "t", mode: "learn", busy: false, queue: [],
        turns: [{ time: 1, text: "[Learn from conversation c9] what did we learn?", cost: 0, events: [{ type: "text", text: "Nothing yet." }] }] }),
      "GET /api/assistant/guidance": () => ({ helpers: true, files: [], documents: [] }),
    });
    render(<AssistantPanel conversation="l1" />);
    await screen.findByText("Nothing yet.");
    expect(screen.queryByRole("button", { name: "Learn from this session" })).toBeNull();
  });

  it("lets the person change what it works from", async () => {
    const files = { helpers: true, files: [{ kind: "agent", name: "editor", file: ".claude/agents/editor.md", text: "Be kind." }] };
    const server = fakeServer({
      "GET /api/assistant": () => ({ ...overview(), guidance: true }),
      "GET /api/assistant/guidance": () => files,
      "PUT /api/assistant/guidance": () => files,
      "GET /api/assistant/team": () => ({ agents: [], skills: [], nodes: [], edges: [], findings: [], connections: [], can_connect: false }),
    });
    render(<AssistantPanel />);
    await openTab("Team");
    await userEvent.click(await screen.findByText("Add a helper or skill, or edit one’s instructions"));
    await userEvent.click(await screen.findByRole("button", { name: "editor" }));
    await userEvent.type(screen.getByLabelText("Text of editor"), " Be brief.");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(server.calls("PUT /api/assistant/guidance")[0].body).toEqual({ kind: "agent", name: "editor", text: "Be kind. Be brief." });
    await userEvent.click(await screen.findByRole("button", { name: "Ask" }));
    expect((screen.getByLabelText("Message to Chef") as HTMLTextAreaElement).value).toBe("Ask editor to ");
  });

  it("shows the documents the app named, and saves the person's change to one", async () => {
    const files = { helpers: false, files: [], documents: [{ name: "style", label: "Style guide", file: "docs/style-guide.md", text: "Short.", exists: true },
                                                          { name: "philosophy", label: "Philosophy notes", file: "docs/p.md", text: "", exists: false }] };
    const server = fakeServer({
      "GET /api/assistant": () => ({ ...overview(), guidance: true }),
      "GET /api/assistant/guidance": () => files,
      "PUT /api/assistant/documents": () => files,
    });
    render(<AssistantPanel />);
    await openTab("Guidance");
    expect(await screen.findByText("(not written yet)")).toBeTruthy();
    await userEvent.click(await screen.findByRole("button", { name: "Style guide" }));
    await userEvent.type(screen.getByLabelText("Text of Style guide"), " Plain.");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(server.calls("PUT /api/assistant/documents")[0].body).toEqual({ name: "style", text: "Short. Plain." });
  });

  it("shows how often each helper was asked and its connections, and gives or takes one away", async () => {
    const helper = (mcp: string[]) => ({ name: "scout", description: "Looks things up", file: ".claude/agents/scout.md", tools: ["Read"], skills: [], mcp, consulted: 3, last: 1_700_000_000 });
    const team = (mcp: string[], can: boolean) => ({ agents: [helper(mcp)], skills: [], nodes: [{ id: "assistant", name: "Chef", kind: "assistant", layer: 0, used: 0 }], edges: [], findings: [],
      connections: [{ name: "web", kind: "stdio", configured: true, used_by: mcp.includes("web") ? ["scout"] : [] }, { name: "docs", kind: "http", configured: true, used_by: [] }], can_connect: can });
    let now = team([], true);
    const server = fakeServer({
      "GET /api/assistant": () => ({ ...overview(), team: true, guidance: true }),
      "GET /api/assistant/team": () => now,
      "GET /api/assistant/guidance": () => ({ helpers: true, files: [], documents: [] }),
      "PUT /api/assistant/helpers/{name}/connections": ({ body }) => (now = team(body.give ? [body.server] : [], true)),
    });
    render(<AssistantPanel />);
    await openTab("Team");
    expect(await screen.findByText(/Asked 3 times/)).toBeTruthy();
    expect(screen.getByRole("heading", { name: "Connections" })).toBeTruthy();
    await userEvent.click((await screen.findAllByRole("button", { name: "Settings" })).at(-1)!);
    await userEvent.click(screen.getByLabelText(/^web/));
    await waitFor(() => expect(server.calls("PUT /api/assistant/helpers/{name}/connections")[0].body).toEqual({ server: "web", give: true }));
    await waitFor(() => expect((screen.getByLabelText(/^web/) as HTMLInputElement).checked).toBe(true));
  });

  it("changes a document one rule at a time when the app offers that", async () => {
    const doc = (rules: string[]) => ({ name: "style", label: "Style guide", file: "style.md", exists: true, text: "",
      pieces: [{ kind: "heading", level: 1, text: "Rules" }, ...rules.map((text) => ({ kind: "item", text, marker: "-" }))] });
    let files = { helpers: false, files: [], documents: [doc(["Short sentences."])] };
    const server = fakeServer({
      "GET /api/assistant": () => ({ ...overview(), guidance: true }),
      "GET /api/assistant/guidance": () => files,
      "PUT /api/assistant/documents/{name}/piece": ({ body }) => (files = { ...files, documents: [doc([body.new])] }),
    });
    render(<AssistantPanel />);
    await openTab("Guidance");
    await userEvent.click(await screen.findByText("Style guide"));
    expect(screen.getByText(/Short sentences\./)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Change this rule" }));
    const box = screen.getByLabelText("Its text") as HTMLTextAreaElement;
    await userEvent.clear(box);
    await userEvent.type(box, "Plain words.");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(server.calls("PUT /api/assistant/documents/{name}/piece")[0].body).toEqual({ op: "change", index: 1, old: "Short sentences.", new: "Plain words." }));
    expect(await screen.findByText(/Plain words\./)).toBeTruthy();
  });

  it("draws the team, offers a fix for what looks wrong, checks a pasted skill, and saves a helper's settings", async () => {
    const member = (name: string, more = {}) => ({ name, description: "Edits prose gently", file: `.claude/agents/${name}.md`, tools: ["Read"], skills: ["ghost"], mcp: [], consulted: 0, last: null, ...more });
    const team = { agents: [member("editor")], skills: [{ name: "check-terms", description: "Checks terms", file: "s", tools: [], skills: [], mcp: [], consulted: 0, last: null }],
      nodes: [{ id: "assistant", name: "Chef", kind: "assistant", layer: 0, used: 0 }, { id: "agent:editor", name: "editor", kind: "agent", layer: 1, used: 1 },
              { id: "skill:ghost", name: "ghost", kind: "missing", layer: 2, used: 1 }, { id: "skill:check-terms", name: "check-terms", kind: "skill", layer: 2, used: 0 }],
      edges: [["assistant", "agent:editor"], ["agent:editor", "skill:ghost"]],
      findings: [{ subject: "agent:editor", level: "problem", message: "It uses a skill that doesn't exist: ghost.", advice: "Write it, or take it off.",
                   fix: "The helper editor uses a skill called ghost, but there is none." }], connections: [], can_connect: false };
    const server = fakeServer({
      "GET /api/assistant": () => ({ ...overview(), team: true, guidance: true }),
      "GET /api/assistant/team": () => team,
      "GET /api/assistant/guidance": () => ({ helpers: true, files: [], documents: [] }),
      "PUT /api/assistant/helpers/{name}": () => ({ ...team, findings: [] }),
      "POST /api/assistant/skills/check": () => ({ ok: true, error: "", name: "tidy-up", description: "Tidies", lines: 1, exists: false }),
    });
    render(<AssistantPanel />);
    await openTab("Team");
    expect(await screen.findByRole("img", { name: "How the helpers and skills connect" })).toBeTruthy();
    expect(screen.getByText("ghost ✗")).toBeTruthy(); // the broken link is drawn
    await userEvent.click(screen.getByRole("button", { name: "Ask Chef to fix this" }));
    expect((screen.getByLabelText("Message to Chef") as HTMLTextAreaElement).value).toContain("uses a skill called ghost");
    await openTab("Team");
    await userEvent.click(await screen.findByText("Add a helper or skill, or edit one’s instructions"));  // writing one and pasting one are the same
    await userEvent.selectOptions(await screen.findByLabelText("Kind"), "skill");
    await userEvent.type(screen.getByLabelText("Name"), "tidy-up");
    await userEvent.click(screen.getByRole("button", { name: "Add" }));
    await userEvent.type(await screen.findByLabelText("Text of tidy-up"), " Paste or write here.");
    await userEvent.click(screen.getByRole("button", { name: "Check" }));
    expect(await screen.findByText(/tidy-up: Tidies/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(server.calls("POST /api/assistant/skills/check").map((c) => c.body.dry)).toEqual([true, false]));
    await userEvent.click((await screen.findAllByRole("button", { name: "Settings" })).at(-1)!);  // the helper's (the ⚙ is the first)
    await userEvent.click(screen.getByLabelText("Glob"));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(server.calls("PUT /api/assistant/helpers/{name}")[0].body).toEqual({ description: "Edits prose gently", tools: ["Read", "Glob"], skills: ["ghost"] });
  });

  it("starts a new conversation from under the one showing, which is kept", async () => {
    fakeServer({
      "GET /api/assistant": () => overview(),
      "GET /api/assistant/conversations/{cid}": () => ({ id: "c9", title: "t", mode: "chat", busy: false, queue: [],
        turns: [{ time: 1, text: "an earlier question", cost: 0, events: [] }] }),
    });
    render(<AssistantPanel conversation="c9" />);
    expect(await screen.findByText("an earlier question")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "New conversation" }));
    expect(screen.queryByText("an earlier question")).toBeNull();
    expect(screen.queryByRole("button", { name: "New conversation" })).toBeNull(); // nothing said yet: not offered
  });

  it("offers Try again after a provider was busy, and sends the same message", async () => {
    const server = fakeServer({
      "GET /api/assistant": () => overview(),
      "GET /api/assistant/conversations/{cid}": () => ({ id: "c8", title: "t", mode: "chat", busy: false, queue: [],
        turns: [{ time: 1, text: "improve it", cost: 0, events: [{ type: "retry", why: "Opus: its service is overloaded", at: 0, again: "improve it" }] }] }),
      "POST /api/assistant/conversations/{cid}/send": () => ({ state: "started", queue: [] }),
      "GET /api/assistant/conversations/{cid}/stream": () => sse({ type: "done", cost: 0, error: false, queued: 0 }),
    });
    render(<AssistantPanel conversation="c8" />);
    expect(await screen.findByText(/its service is overloaded/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(server.calls("POST /api/assistant/conversations/{cid}/send")[0].body.text).toBe("improve it");
  });

  it("offers a model switch, a button for an app change, and keeps the chosen option highlighted", async () => {
    const said = "Next?\n```choices\nTighter (recommended)\nClearer\n```\n```model\nOpus\nThis needs careful rewriting.\n```\n```app-request\nMake the text bigger.\n```";
    const models = [{ id: "claude:sonnet", label: "Sonnet (your Claude login)", provider: "claude", sends_to: "Anthropic" },
                    { id: "claude:opus", label: "Opus (your Claude login)", provider: "claude", sends_to: "Anthropic" }];
    const server = fakeServer({
      "GET /api/assistant": () => ({ ...overview(), models, model: "claude:sonnet", suggest_models: true, coding_url: "http://127.0.0.1:8760/coding" }),
      "GET /api/assistant/conversations/{cid}": () => ({ id: "c7", title: "t", mode: "chat", busy: false, queue: [],
        turns: [{ time: 1, text: "improve it", cost: 0, events: [{ type: "text", text: said }] }] }),
      "POST /api/assistant/conversations/{cid}/note": () => ({ ok: true, message: "" }),
    });
    render(<AssistantPanel conversation="c7" />);
    expect(await screen.findByText(/Suggests Opus for this: This needs careful rewriting/)).toBeTruthy();
    expect(screen.getByRole("link", { name: /Ask the coding assistant/ }).getAttribute("href")).toContain("prompt=Make%20the%20text%20bigger.");
    expect(screen.getByRole("button", { name: "Tighter (recommended)" })).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Stay on Sonnet" }));
    expect(server.calls("POST /api/assistant/conversations/{cid}/note")[0].body.text).toContain("declined switching to Opus");
    expect(await screen.findByText(/Staying on Sonnet/)).toBeTruthy();
    expect(server.unknown.filter((u) => !u.endsWith("/api/assistant/work"))).toEqual([]);
  });

  it("leaves out what means nothing for this assistant", async () => {
    const got = { categories: {}, uses: { chat: "Changing the app" }, interactive: {}, unattended: {}, models: {}, suggest_models: false, auto_continue: false,
      ask_first: false, max_per_run: 1, budget_per_task: 1, told: {}, offered: [], hidden: ["approvals", "suggest_models", "auto_continue", "ask_first", "max_per_run", "budget_per_task"] };
    fakeServer({ "GET /api/assistant": () => ({ ...overview(), settings: true, told: {} }), "GET /api/assistant/settings": () => got });
    render(<AssistantPanel />);
    await userEvent.click(await screen.findByRole("button", { name: "Settings" }));
    expect(await screen.findByLabelText("Model for Changing the app")).toBeTruthy();
    expect(screen.queryByRole("table")).toBeNull();
    expect(screen.queryByLabelText(/Tasks per run/)).toBeNull();
    expect(screen.queryByRole("tab", { name: "What’s sent" })).toBeNull();
  });

  it("shows status in an app and sends the person to Bugalug: keys are never typed into an app", async () => {
    fakeServer({ "GET /api/assistant": () => ({ ...overview(), account_url: "http://bugalug.test/me#ai" }) });
    render(<AssistantPanel />);
    await userEvent.click(await screen.findByRole("button", { name: "Settings" }));
    await userEvent.click(screen.getByRole("tab", { name: "Account" }));
    expect(screen.getByRole("link", { name: /Manage in Bugalug/ }).getAttribute("href")).toBe("http://bugalug.test/me#ai");
    expect(screen.queryByLabelText(/ key$/)).toBeNull();
  });

  it("manages keys on Bugalug's own pages, never showing a saved one", async () => {
    const sent: unknown[] = [];
    const account = { summary: "", meters: [], settings: [], keys: [{ id: "google", label: "Google", hint: "", link: "", saved: "" }] };
    fakeServer({ "GET /api/assistant": () => ({ ...overview(), account_here: true }), "GET /api/assistant/account": () => account,
      "POST /api/assistant/account": (body: unknown) => { sent.push(body); return { ok: true, message: "Saved", account: { ...account, keys: [{ ...account.keys[0], saved: "…1234" }] } }; } });
    render(<AssistantPanel />);
    await userEvent.click(await screen.findByRole("button", { name: "Settings" }));
    await userEvent.click(screen.getByRole("tab", { name: "Account" }));
    const box = await screen.findByLabelText("Google key");
    await userEvent.type(box, "abc-1234");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("saved …1234")).toBeTruthy();
    expect((box as HTMLInputElement).value).toBe("");
    expect(sent.length).toBe(1);
  });

  it("shows an app's own settings as tabs beside the assistant's", async () => {
    fakeServer({ "GET /api/assistant": () => ({ ...overview(), settings: false }) });
    render(<AssistantPanel settingsSections={[{ id: "plan", label: "Plan & keys", content: <button>Your plan</button> }]} />);
    await userEvent.click(await screen.findByRole("button", { name: "Settings" }));
    await userEvent.click(screen.getByRole("tab", { name: "Plan & keys" }));
    expect(screen.getByRole("button", { name: "Your plan" })).toBeTruthy();
  });

  it("shows the settings (⚙) and saves what the person changes", async () => {
    const got = { categories: { small: "Small fixes", rewrite: "Rewriting" }, uses: { chat: "Conversations" },
      interactive: { small: "do", rewrite: "ask" }, unattended: { small: "do", rewrite: "never" }, models: {},
      suggest_models: true, auto_continue: true, ask_first: true, max_per_run: 5, budget_per_task: 3,
      told: { context: true, news: true, actions: true },
      offered: [{ id: "ollama:q", label: "q (on this computer)", provider: "ollama", sends_to: "" }] };
    const server = fakeServer({
      "GET /api/assistant": () => ({ ...overview(), settings: true }),
      "GET /api/assistant/settings": () => got,
      "PUT /api/assistant/settings": ({ body }) => ({ ...got, ...body }),
    });
    render(<AssistantPanel />);
    await userEvent.click(await screen.findByRole("button", { name: "Settings" }));
    await userEvent.selectOptions(await screen.findByLabelText("While talking: Rewriting"), "do");
    await userEvent.selectOptions(screen.getByLabelText("Model for Conversations"), "ollama:q");
    await userEvent.click(screen.getByRole("button", { name: "Save settings" }));
    const sent = server.calls("PUT /api/assistant/settings")[0].body;
    expect(sent.interactive).toEqual({ small: "do", rewrite: "do" });
    expect(sent.models).toEqual({ chat: "ollama:q" });
    expect(await screen.findByText("Settings saved")).toBeTruthy();
    expect(server.unknown.filter((u) => !u.endsWith("/api/assistant/work"))).toEqual([]);
  });

  it("one conversations drop-down: New conversation first, earlier ones grouped by day, other modes marked", async () => {
    const now = Date.now() / 1000;
    const server = fakeServer({
      "GET /api/assistant": () => ({ ...overview(), modes: { chat: "Chat", reflect: "Learn from this session" },
        conversations: [{ id: "a", title: "Today's talk", created: now, updated: now, mode: "chat", turns: 2 },
                        { id: "b", title: "Looking back", created: now - 3 * 86400, updated: now - 3 * 86400, mode: "reflect", turns: 1 },
                        { id: "c", title: "Long ago", created: 1, updated: 1, mode: "chat", turns: 4 }] }),
    });
    render(<AssistantPanel />);
    const earlier = await screen.findByLabelText("Conversations");
    expect(Array.from(earlier.querySelectorAll("optgroup")).map((g) => g.getAttribute("label"))).toEqual(["Today", "This week", "Older"]);
    expect(screen.getByRole("option", { name: /\[Learn from this session\] Looking back \(1\)/ })).toBeTruthy();
    expect(screen.getByRole("option", { name: /Today's talk \(2\)/ }).textContent).not.toContain("[");  // the usual mode isn't marked
    expect((earlier as HTMLSelectElement).options[0].textContent).toContain("New conversation");
    expect(server.unknown.filter((u) => !u.endsWith("/api/assistant/work"))).toEqual([]);
  });

  it("sends only what the settings let it carry, and shows only that under What it's told", async () => {
    const server = fakeServer({
      "GET /api/assistant": () => ({ ...overview(), settings: true, told: { context: false, news: true, actions: false } }),
      "PUT /api/assistant/settings": () => ({}),
      "POST /api/assistant/conversations": () => ({ id: "c1" }),
      "POST /api/assistant/conversations/{cid}/send": () => ({ state: "started", queue: [] }),
      "GET /api/assistant/conversations/{cid}": () => ({ id: "c1", title: "t", mode: "chat", busy: false, queue: [], turns: [] }),
    });
    const act = [{ name: "redraw", description: "Draw a shot again.", fields: { shot: "number" }, describe: () => "Redraw", run: vi.fn() }];
    render(<><button>Page button</button><AssistantPanel context={() => "SECRET PAGE"} actions={act} /></>);
    await userEvent.type(await screen.findByPlaceholderText(/./), "hello");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(server.calls("POST /api/assistant/conversations/{cid}/send").length).toBe(1));
    const sent = server.calls("POST /api/assistant/conversations/{cid}/send")[0].body;
    expect(sent.context).not.toContain("SECRET PAGE");
    expect(sent.context).not.toContain("Page button");                  // (what is on the screen is the page's too: under the same switch)
    expect(sent.context).not.toContain("redraw");
    await openSent();
    expect(screen.queryByText("SECRET PAGE")).toBeNull();
    expect((screen.getByLabelText(/What changed since its last answer/) as HTMLInputElement).checked).toBe(true);
    expect((screen.getByLabelText(/What you’re looking at/) as HTMLInputElement).checked).toBe(false);
    expect((screen.getByLabelText(/What it may suggest doing/) as HTMLInputElement).checked).toBe(false);
    await userEvent.click(screen.getByLabelText(/What you’re looking at/));  // switching one back on saves at once
    expect(server.calls("PUT /api/assistant/settings")[0].body).toEqual({ told: { context: true } });
  });

  it("keeps the header to the conversation and puts the rest behind one ⚙ with tabs", async () => {
    const server = fakeServer({
      "GET /api/assistant": () => ({ ...overview(), settings: true, guidance: true, team: true }),
      "GET /api/assistant/settings": () => ({ categories: {}, uses: {}, interactive: {}, unattended: {}, models: {}, suggest_models: true, auto_continue: true,
        ask_first: true, max_per_run: 5, budget_per_task: 3, told: { context: true, news: true, actions: true }, offered: [] }),
      "GET /api/assistant/team": () => ({ agents: [], skills: [], nodes: [], edges: [], findings: [], connections: [], can_connect: false }),
      "GET /api/assistant/guidance": () => ({ helpers: true, files: [{ kind: "rules", name: "CLAUDE", file: "CLAUDE.md", text: "Be kind." }], documents: [] }),
    });
    render(<AssistantPanel />);
    await screen.findByRole("button", { name: "Settings" });
    for (const gone of ["Guidance", "Team", "What it’s told"]) expect(screen.queryByRole("button", { name: gone })).toBeNull();  // not in the way
    await userEvent.click(screen.getByRole("button", { name: "Settings" }));
    expect((await screen.findAllByRole("tab")).map((t) => t.textContent)).toEqual(["Chef", "Team", "Guidance"]);
    expect(await screen.findByRole("columnheader", { name: "While we talk" })).toBeTruthy();  // the assistant's own tab first
    await userEvent.click(screen.getByRole("tab", { name: "Guidance" }));
    expect(await screen.findByRole("button", { name: "CLAUDE" })).toBeTruthy();
    await userEvent.click(screen.getByRole("tab", { name: "Team" }));
    expect(await screen.findByText(/No helpers or skills yet/)).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "Close settings" }));
    expect(screen.queryByRole("tab")).toBeNull();
    expect(server.unknown.filter((u) => !u.endsWith("/api/assistant/work"))).toEqual([]);
  });

  it("shows only what the creator left open, in the look the creator chose", async () => {
    fakeServer({
      "GET /api/assistant": () => ({ ...overview(), settings: true, guidance: true, team: true, models: [{ id: "ollama:q", label: "q", provider: "ollama", sends_to: "" }],
        can: { settings: true, model: false, told: false, team: false, rules: false, conversations: false },
        look: { theme: "dark", accent: "#336699", icon: "🍳" },
        conversations: [{ id: "a", title: "x", created: 1, updated: 1, mode: "chat", turns: 1 }] }),
      "GET /api/assistant/settings": () => ({ categories: {}, uses: {}, interactive: {}, unattended: {}, models: {}, suggest_models: true, auto_continue: true,
        ask_first: true, max_per_run: 5, budget_per_task: 3, told: { context: true, news: true, actions: true }, offered: [] }),
    });
    render(<AssistantPanel />);
    const gear = await screen.findByRole("button", { name: "Settings" });
    expect(screen.queryByLabelText("Model")).toBeNull();                       // fixed: no control
    expect(screen.queryByLabelText("Conversations")).toBeNull();
    expect(screen.getByText(/🍳 Chef/)).toBeTruthy();
    const panel = screen.getByLabelText("Chef");
    expect(panel.className).toContain("ai-dark");
    expect(panel.getAttribute("style")).toContain("--ai-accent: #336699");
    await userEvent.click(gear);
    expect((await screen.findAllByRole("tab")).map((t) => t.textContent)).toEqual(["Chef"]);  // no Team, no Guidance
  });

  it("shows a part of what is sent as fixed when the app's creator fixed it", async () => {
    fakeServer({
      "GET /api/assistant": () => ({ ...overview(), settings: true, told: { context: true, news: false, actions: true }, told_open: { context: false, news: false, actions: true } }),
    });
    render(<AssistantPanel context={() => "Chapter nine."} />);
    await openSent();
    const box = (label: RegExp) => screen.getByLabelText(label) as HTMLInputElement;
    expect(box(/What you’re looking at/).disabled).toBe(true);
    expect(box(/What changed since its last answer/).disabled).toBe(true);
    expect(box(/What it may suggest doing/).disabled).toBe(false);
    expect(screen.getAllByText(/fixed by the app/).length).toBe(2);
  });

  it("shows the assistant's question as a card; one click answers, several choices wait for Send", async () => {
    const one = { type: "question", id: "q1", questions: [{ question: "Which tone?", header: "Tone", multiSelect: false,
                  options: [{ label: "Warm", description: "friendly" }, { label: "Dry", description: "" }] }] };
    const many = { type: "question", id: "q2", questions: [
      { question: "Which parts?", header: "", multiSelect: true, options: [{ label: "Intro", description: "" }, { label: "Ending", description: "" }] }] };
    const events = [{ type: "text", text: "Two questions." }, one, many];
    const server = fakeServer({
      "GET /api/assistant": () => overview(),
      "POST /api/assistant/conversations": () => ({ id: "c9" }),
      "POST /api/assistant/conversations/{cid}/send": () => ({ state: "started", queue: [] }),
      "GET /api/assistant/conversations/{cid}/stream": () => sse({ type: "start", turn: 0 }, ...events, { type: "done", cost: 0, error: false, queued: 0 }),
      "GET /api/assistant/conversations/{cid}": () => ({ id: "c9", title: "", mode: "chat", busy: false, queue: [],
        turns: [{ time: 1, text: "Help me", cost: 0, events }] }),
    });
    render(<AssistantPanel />);
    await userEvent.type(await screen.findByLabelText("Message to Chef"), "Help me");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Which tone?")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Send my answers" }) as HTMLButtonElement).disabled).toBe(true); // nothing picked yet
    await userEvent.click(screen.getByRole("button", { name: /Intro/ }));
    await userEvent.click(screen.getByRole("button", { name: /Ending/ }));
    await userEvent.click(screen.getByRole("button", { name: "Send my answers" }));
    await waitFor(() => expect(server.calls("POST /api/assistant/conversations/{cid}/send").length).toBe(2));
    expect(server.calls("POST /api/assistant/conversations/{cid}/send")[1].body.text).toBe("My answers:\n- Which parts? Intro; Ending");
  });

  it("lets the app send a command from outside, and put its own buttons under a reply, and tells it when it finishes", async () => {
    const server = fakeServer({
      "GET /api/assistant": () => overview(),
      "POST /api/assistant/conversations": () => ({ id: "c9" }),
      "POST /api/assistant/conversations/{cid}/send": () => ({ state: "started", queue: [] }),
      "GET /api/assistant/conversations/{cid}/stream": () => new Promise((done) => setTimeout(() => done(sse({ type: "start", turn: 0 }, { type: "text", text: "Here." }, { type: "done" })), 50)),
      "GET /api/assistant/conversations/{cid}": () => ({ id: "c9", title: "", mode: "reflect", busy: false, queue: [],
        turns: [{ time: 1, text: "Look back", cost: 0, events: [{ type: "text", text: "Here." }] }] }),
    });
    const status = vi.fn();
    const afterReply = vi.fn((box: HTMLElement) => { box.textContent = "Mark done"; });
    render(<AssistantPanel command={{ id: 1, text: "Look back", mode: "reflect", fresh: true }} onStatus={status} afterReply={afterReply} />);
    expect(await screen.findByText("Here.")).toBeTruthy();
    await waitFor(() => expect(afterReply).toHaveBeenCalledWith(expect.anything(), "c9"));
    expect(server.calls("POST /api/assistant/conversations")[0]).toMatchObject({ body: { mode: "reflect" } });
    expect(server.calls("POST /api/assistant/conversations/{cid}/send")[0]).toMatchObject({ body: { text: "Look back", mode: "reflect" } });
    await waitFor(() => expect(status.mock.calls.map((c) => JSON.stringify(c[0])).join(" ")).toContain("\"done\":true"));
  });

  it("offers dictation only where the browser can, and tells the app so it can pause its reading", async () => {
    fakeServer({ "GET /api/assistant": () => overview() });
    render(<AssistantPanel />);
    await screen.findByLabelText("Message to Chef");
    expect(screen.queryByRole("button", { name: "Dictate" })).toBeNull();
    cleanup(); localStorage.clear();
    const rec = { start: vi.fn(), stop: vi.fn() } as Record<string, unknown>;
    (window as unknown as Record<string, unknown>).SpeechRecognition = function () { return rec; };
    const onDictate = vi.fn();
    render(<AssistantPanel onDictate={onDictate} />);
    await userEvent.click(await screen.findByRole("button", { name: "Dictate" }));
    expect(onDictate).toHaveBeenCalled();
    expect(rec.start).toHaveBeenCalled();
    (rec.onresult as (e: unknown) => void)({ resultIndex: 0, results: [Object.assign([{ transcript: "hello there" }], { isFinal: true })] });
    expect((await screen.findByLabelText("Message to Chef") as HTMLTextAreaElement).value).toContain("hello there");
    delete (window as unknown as Record<string, unknown>).SpeechRecognition;
  });

  it("gives the app two places to fill: the end of the header and just under it", async () => {
    fakeServer({ "GET /api/assistant": () => overview() });
    let got: { headerEnd: HTMLElement; belowHeader: HTMLElement } | undefined;
    render(<AssistantPanel slots={(s) => { got = s; s.belowHeader.textContent = "Responding to: chapter 1"; }} />);
    await screen.findByLabelText("Message to Chef");
    expect(got?.headerEnd.closest("header")).toBeTruthy();
    expect(got?.belowHeader.previousElementSibling?.tagName).toBe("HEADER");
    expect(screen.getByText("Responding to: chapter 1")).toBeTruthy();
  });

  it("offers learning only where the guidance may be changed, and tells the app", async () => {
    const closed = { ...overview(), guidance: true, can: { settings: true, model: true, told: true, team: true, rules: false, conversations: true } };
    fakeServer({ "GET /api/assistant": () => closed });
    const learning = vi.fn();
    render(<AssistantPanel onLearning={learning} />);
    await screen.findByLabelText("Message to Chef");
    await waitFor(() => expect(learning).toHaveBeenCalledWith(false));
    cleanup(); localStorage.clear();
    fakeServer({ "GET /api/assistant": () => ({ ...closed, can: { ...closed.can, rules: true } }) });
    const open = vi.fn();
    render(<AssistantPanel onLearning={open} />);
    await waitFor(() => expect(open).toHaveBeenCalledWith(true));
  });

  it("fills the message box when the app asks, for the person to edit and send", async () => {
    fakeServer({ "GET /api/assistant": () => overview() });
    const { rerender } = render(<AssistantPanel />);
    const box = (await screen.findByLabelText("Message to Chef")) as HTMLTextAreaElement;
    expect(box.value).toBe("");
    rerender(<AssistantPanel prefill={{ id: 1, text: "Which thinkers would help?" }} />);
    await waitFor(() => expect(box.value).toBe("Which thinkers would help?"));
    await userEvent.clear(box);
    rerender(<AssistantPanel prefill={{ id: 1, text: "Which thinkers would help?" }} />);
    expect(box.value).toBe("");  // the same request isn't applied twice
  });
});

describe("answers and long conversations", () => {
  const open = (turns: object[], more: object = {}) => {
    fakeServer({
      "GET /api/assistant": () => ({ ...overview(), ...more }),
      "GET /api/assistant/conversations/{cid}": () => ({ id: "m1", title: "t", mode: "chat", busy: false, queue: [], turns }),
    });
  };
  const turn = (text: string, answer: string, cost = 0) => ({ time: 1, text, cost, events: [{ type: "text", text: answer }] });

  it("shows formatting, never as HTML, and only safe links", async () => {
    open([turn("q", "## Done\n\n**What changed**\n- one `file`\n- two\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n<img src=x> [bad](javascript:alert(1)) [web](https://example.com)")]);
    const onDocument = vi.fn();
    const { container } = render(<AssistantPanel conversation="m1" onDocument={onDocument} />);
    expect((await screen.findByText("What changed")).tagName).toBe("STRONG");
    expect(container.querySelectorAll(".ai-text li").length).toBe(2);
    expect(container.querySelector(".ai-text table td")?.textContent).toBe("1");
    expect(container.querySelector(".ai-text img")).toBeNull();
    expect([...container.querySelectorAll(".ai-text a")].map((a) => a.textContent)).toEqual(["web"]);
  });

  it("opens at the latest turns, and shows each cost only when the creator says so", async () => {
    const turns = Array.from({ length: 25 }, (_, n) => turn(`question ${n}`, "yes", 0.5));
    open(turns);
    const { container, unmount } = render(<AssistantPanel conversation="m1" />);
    expect(await screen.findByText("question 24")).toBeTruthy();
    expect(screen.queryByText("question 4")).toBeNull();
    expect(container.querySelector(".ai-cost")).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Show earlier (5 more)" }));
    expect(screen.getByText("question 0")).toBeTruthy();
    unmount();
    open(turns, { cost: true });
    render(<AssistantPanel conversation="m1" />);
    expect((await screen.findAllByText("≈ $0.50")).length).toBe(20);
  });
});

describe("proposals the framework checks", () => {
  const show = (action: Record<string, unknown>, extra: object[] = []) => {
    const answer = 'Here.\n```action\n{"do": "run", "code": "print(("}\n```';
    const events = [...extra, { type: "text", text: answer }];
    fakeServer({
      "GET /api/assistant": () => overview(),
      "POST /api/assistant/conversations": () => ({ id: "c9" }),
      "POST /api/assistant/conversations/{cid}/send": () => ({ state: "started", queue: [] }),
      "GET /api/assistant/conversations/{cid}/stream": () => sse({ type: "start", turn: 0 }, ...events, { type: "done", cost: 0, error: false, queued: 0 }),
      "GET /api/assistant/conversations/{cid}": () => ({ id: "c9", title: "", mode: "chat", busy: false, queue: [],
        turns: [{ time: 1, text: "go", cost: 0, events }] }),
    });
    const run = vi.fn();
    const act = { name: "run", description: "Run it.", fields: { code: "text" }, describe: () => "Run the program", run, ...action };
    render(<AssistantPanel actions={[act as never]} />);
    return run;
  };
  const go = async () => {
    await userEvent.type(await screen.findByLabelText("Message to Chef"), "go");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
  };

  it("shows the problems in words and keeps Apply off, even when the check is async", async () => {
    const run = show({ validate: async () => { await Promise.resolve(); return ["The program does not compile."]; } });
    await go();
    expect(await screen.findByText("The program does not compile.")).toBeTruthy();
    expect((screen.getByRole("button", { name: "Apply" }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.queryByRole("button", { name: /Apply anyway/ })).toBeNull();
    expect(run).not.toHaveBeenCalled();
  });

  it("switches Apply on when the check finds nothing, and an action with no check works as before", async () => {
    const run = show({ validate: async () => null });
    await go();
    await waitFor(() => expect((screen.getByRole("button", { name: "Apply" }) as HTMLButtonElement).disabled).toBe(false));
    await userEvent.click(screen.getByRole("button", { name: "Apply" }));
    expect(run).toHaveBeenCalledWith({ code: "print((" });
  });

  it("offers Apply anyway only when the action allows it, and asks again first", async () => {
    const run = show({ validate: () => ["Looks wrong."], allowApplyAnyway: true });
    await go();
    await userEvent.click(await screen.findByRole("button", { name: "Apply anyway" }));
    expect(run).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Apply anyway (sure?)" }));
    expect(run).toHaveBeenCalled();
  });

  it("shows a secondary action as a link that runs with the values", async () => {
    const edit = vi.fn();
    const run = show({ secondary: [{ label: "Edit first", run: edit }] });
    await go();
    await userEvent.click(await screen.findByRole("button", { name: "Edit first" }));
    expect(edit).toHaveBeenCalledWith({ code: "print((" });
    expect(run).not.toHaveBeenCalled();
    expect((screen.getByRole("button", { name: "Apply" }) as HTMLButtonElement).disabled).toBe(false);
  });

  it("does not show the card of a proposal the framework sent back for a fix", async () => {
    show({ validate: () => ["bad"] }, [{ type: "note", text: "asking for a fix (round 1).", repair: 1 }]);
    await go();
    expect(await screen.findByText(/asking for a fix/)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Apply" })).toBeNull();
  });
});

describe("run-time repair", () => {
  const setup = (action: Record<string, unknown>, rounds: number, state = "started") => {
    const events = [{ type: "text", text: 'Here.\n```action\n{"do": "run", "code": "x"}\n```' }];
    let sends = 0;
    const server = fakeServer({
      "GET /api/assistant": () => ({ ...overview(), apply_repair_rounds: rounds }),
      "POST /api/assistant/conversations": () => ({ id: "c8" }),
      "POST /api/assistant/conversations/{cid}/send": () => ({ state: sends++ ? state : "started", queue: [] }),
      "GET /api/assistant/conversations/{cid}/stream": () => sse({ type: "start", turn: 0 }, ...events, { type: "done", cost: 0, error: false, queued: 0 }),
      "GET /api/assistant/conversations/{cid}": () => ({ id: "c8", title: "", mode: "chat", busy: false, queue: [],
        turns: [{ time: 1, text: "go", cost: 0, events }] }),
    });
    const run = vi.fn(() => { throw new Error("'UInt8DType' object has no attribute '__name__' (line 33)"); });
    render(<AssistantPanel actions={[{ name: "run", description: "d", fields: { code: "text" }, describe: () => "Run it", run, ...action } as never]} />);
    return server;
  };
  const apply = async () => {
    await userEvent.type(await screen.findByLabelText("Message to Chef"), "go");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    await userEvent.click(await screen.findByRole("button", { name: "Apply" }));
  };

  it("shows the plain error and sends only its text back when the action opts in", async () => {
    const server = setup({ onError: "repair" }, 1);
    await apply();
    expect(await screen.findByText(/Couldn't apply: 'UInt8DType'/)).toBeTruthy();
    await waitFor(() => expect(server.calls("POST /api/assistant/conversations/{cid}/send").length).toBe(2));
    const body = server.calls("POST /api/assistant/conversations/{cid}/send")[1].body;
    expect(body.apply_failed).toBe("'UInt8DType' object has no attribute '__name__' (line 33)");
    expect(body.action).toBe("run");
  });

  it("does nothing more by default, or when the rounds are 0, or when the server refuses", async () => {
    for (const [action, rounds] of [[{}, 1], [{ onError: "repair" }, 0]] as const) {
      cleanup(); localStorage.clear();
      const server = setup(action, rounds);
      await apply();
      expect(await screen.findByText(/Couldn't apply/)).toBeTruthy();
      expect(server.calls("POST /api/assistant/conversations/{cid}/send").length).toBe(1);
    }
    cleanup(); localStorage.clear();
    setup({ onError: "repair" }, 1, "refused");
    await apply();
    expect(await screen.findByText(/Couldn't apply/)).toBeTruthy();
  });
});
