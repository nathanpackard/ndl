// ai-assistant toolkit, web side: the panel's contract, with a pretend server (and a pretend event stream).
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fakeServer } from "../app-server/testing";
import { AssistantPanel } from "./AssistantPanel";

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
    expect(server.unknown).toEqual([]);
  });

  it("queues what's sent while it works, and the person can edit or cancel it", async () => {
    let queue = [{ id: "q1", text: "also fix the title", time: 1, editing: false }];
    const server = fakeServer({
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
    expect(screen.getByRole("button", { name: "Stop" })).toBeTruthy();
    await userEvent.type(screen.getByLabelText("Message to Chef"), "and the ending");
    await userEvent.click(screen.getByRole("button", { name: "Queue" }));
    expect(await screen.findByText("and the ending")).toBeTruthy();
    await userEvent.click(screen.getAllByRole("button", { name: "Edit" })[0]);
    expect(server.calls("PATCH /api/assistant/conversations/{cid}/queue/{qid}")[0].body).toEqual({ editing: true }); // holds the queue
    const box = screen.getByLabelText("Edit queued message");
    await userEvent.clear(box);
    await userEvent.type(box, "fix the title too");
    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(server.calls("PATCH /api/assistant/conversations/{cid}/queue/{qid}")[1].body).toEqual({ text: "fix the title too", editing: false });
    await userEvent.click(screen.getAllByRole("button", { name: "Cancel" })[1]);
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
    render(<AssistantPanel contextId="kite" context={() => "The storyboard: a kite."} actions={[redraw]} />);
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
    render(<AssistantPanel context={() => "Chapter nine."} />);
    await userEvent.click(await screen.findByRole("button", { name: "Earlier" }));
    await userEvent.click(await screen.findByRole("button", { name: "About the ending" }));
    expect(await screen.findByText("A little.")).toBeTruthy();
    await userEvent.click(screen.getByRole("button", { name: "What it’s told" }));
    expect(screen.getByText("Chapter nine.")).toBeTruthy();
    expect(server.unknown).toEqual([]);
  });

  it("lets the person change what it works from, and keep what was learned only when they say", async () => {
    const files = { helpers: true, files: [{ kind: "agent", name: "editor", file: ".claude/agents/editor.md", text: "Be kind." }] };
    const said = "Here:\n```learned\nPrefers short lines.\n```";
    const server = fakeServer({
      "GET /api/assistant": () => ({ ...overview(), guidance: true }),
      "GET /api/assistant/conversations/{cid}": () => ({ id: "c9", title: "t", mode: "chat", busy: false, queue: [],
        turns: [{ time: 1, text: "learn", cost: 0, events: [{ type: "text", text: said }] }] }),
      "GET /api/assistant/guidance": () => files,
      "PUT /api/assistant/guidance": () => files,
      "POST /api/assistant/learned": () => files,
    });
    render(<AssistantPanel conversation="c9" />);
    const keep = await screen.findByLabelText("What to keep");
    expect((keep as HTMLTextAreaElement).value).toBe("Prefers short lines.");
    expect(server.calls("POST /api/assistant/learned")).toEqual([]);
    await userEvent.type(keep, " Always.");
    await userEvent.click(screen.getByRole("button", { name: "Keep" }));
    expect(server.calls("POST /api/assistant/learned")[0].body).toEqual({ text: "Prefers short lines. Always." });
    await userEvent.click(screen.getByRole("button", { name: "Guidance" }));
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
    await userEvent.click(await screen.findByRole("button", { name: "Guidance" }));
    expect(await screen.findByText("(not written yet)")).toBeTruthy();
    await userEvent.click(await screen.findByRole("button", { name: "Style guide" }));
    await userEvent.type(screen.getByLabelText("Text of Style guide"), " Plain.");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(server.calls("PUT /api/assistant/documents")[0].body).toEqual({ name: "style", text: "Short. Plain." });
  });

  it("draws the team, offers a fix for what looks wrong, checks a pasted skill, and saves a helper's settings", async () => {
    const member = (name: string, more = {}) => ({ name, description: "Edits prose gently", file: `.claude/agents/${name}.md`, tools: ["Read"], skills: ["ghost"], ...more });
    const team = { agents: [member("editor")], skills: [{ name: "check-terms", description: "Checks terms", file: "s", tools: [], skills: [] }],
      nodes: [{ id: "assistant", name: "Chef", kind: "assistant", layer: 0, used: 0 }, { id: "agent:editor", name: "editor", kind: "agent", layer: 1, used: 1 },
              { id: "skill:ghost", name: "ghost", kind: "missing", layer: 2, used: 1 }, { id: "skill:check-terms", name: "check-terms", kind: "skill", layer: 2, used: 0 }],
      edges: [["assistant", "agent:editor"], ["agent:editor", "skill:ghost"]],
      findings: [{ subject: "agent:editor", level: "problem", message: "It uses a skill that doesn't exist: ghost.", advice: "Write it, or take it off.",
                   fix: "The helper editor uses a skill called ghost, but there is none." }] };
    const server = fakeServer({
      "GET /api/assistant": () => ({ ...overview(), team: true }),
      "GET /api/assistant/team": () => team,
      "PUT /api/assistant/helpers/{name}": () => ({ ...team, findings: [] }),
      "POST /api/assistant/skills/check": () => ({ ok: true, error: "", name: "tidy-up", description: "Tidies", lines: 1, exists: false }),
    });
    render(<AssistantPanel />);
    await userEvent.click(await screen.findByRole("button", { name: "Team" }));
    expect(await screen.findByRole("img", { name: "How the helpers and skills connect" })).toBeTruthy();
    expect(screen.getByText("ghost ✗")).toBeTruthy(); // the broken link is drawn
    await userEvent.click(screen.getByRole("button", { name: "Ask Chef to fix this" }));
    expect((screen.getByLabelText("Message to Chef") as HTMLTextAreaElement).value).toContain("uses a skill called ghost");
    await userEvent.click(await screen.findByRole("button", { name: "Team" }));
    await userEvent.click(await screen.findByText("Add a skill"));
    await userEvent.type(screen.getByLabelText("The skill's SKILL.md"), "---");
    await userEvent.click(screen.getByRole("button", { name: "Check" }));
    await userEvent.click(await screen.findByRole("button", { name: "Save tidy-up" }));
    expect(server.calls("POST /api/assistant/skills/check").map((c) => c.body.dry)).toEqual([true, false]);
    await userEvent.click(await screen.findByRole("button", { name: "Settings" }));
    await userEvent.click(screen.getByLabelText("Glob"));
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(server.calls("PUT /api/assistant/helpers/{name}")[0].body).toEqual({ description: "Edits prose gently", tools: ["Read", "Glob"], skills: ["ghost"] });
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
    expect(server.unknown).toEqual([]);
  });

  it("shows the settings (⚙) and saves what the person changes", async () => {
    const got = { categories: { small: "Small fixes", rewrite: "Rewriting" }, uses: { chat: "Conversations" },
      interactive: { small: "do", rewrite: "ask" }, unattended: { small: "do", rewrite: "never" }, models: {},
      suggest_models: true, auto_continue: true, ask_first: true, max_per_run: 5, budget_per_task: 3,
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
    expect(server.unknown).toEqual([]);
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
});
