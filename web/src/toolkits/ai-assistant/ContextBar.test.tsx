// The compact context bar and the provider notice.
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { fakeServer } from "../app-server/testing";
import { AssistantPanel } from "./AssistantPanel";

const models = [
  { id: "claude:sonnet", label: "Sonnet", provider: "claude", sends_to: "Anthropic" },
  { id: "ollama:qwen", label: "qwen", provider: "ollama", sends_to: "" },
  { id: "openai:gpt", label: "GPT", provider: "openai", sends_to: "OpenAI" },
];
const overview = () => ({ available: true, name: "Chef", modes: { chat: "Conversation" }, models, model: "claude:sonnet", team: false,
  limit: { state: "ok", message: "", resets_at: null, kind: null, utilization: null }, conversations: [] });
const sse = (...events: object[]) => ({ type: "text/event-stream", text: events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join("") });
const chatServer = () => fakeServer({
  "GET /api/assistant": () => overview(),
  "POST /api/assistant/conversations": () => ({ id: "c1" }),
  "POST /api/assistant/conversations/{cid}/send": () => ({ state: "started", queue: [] }),
  "GET /api/assistant/conversations/{cid}/stream": () => sse({ type: "start", turn: 0 }, { type: "text", text: "Hi." }, { type: "done", cost: 0, error: false, queued: 0 }),
  "GET /api/assistant/conversations/{cid}": () => ({ id: "c1", title: "", mode: "chat", busy: false, queue: [], turns: [{ time: 1, text: "Hello", cost: 0, events: [{ type: "text", text: "Hi." }] }] }),
});
const bar = { section: "Introduction", passage: "It was a dark and stormy night. The rain fell in torrents.",
  heard: { sentences: 4, stretches: 3, from: "Introduction", to: "1.1" } };

afterEach(() => { cleanup(); localStorage.clear(); });

describe("the context bar", () => {
  it("is one collapsed line with the place and what was heard, opened by a button", async () => {
    chatServer();
    render(<AssistantPanel contextBar={bar} />);
    const line = await screen.findByRole("button", { name: /Introduction/ });
    expect(line.textContent).toContain("§ Introduction");
    expect(line.textContent).toContain("🎧 4 sentences heard");
    expect(line.getAttribute("aria-expanded")).toBe("false");
    expect(screen.getByText(/Heard since your last message/).closest("[hidden]")).toBeTruthy();      // (out of sight while collapsed)
    await userEvent.click(line);
    expect(line.getAttribute("aria-expanded")).toBe("true");
    const detail = screen.getByText("Heard since your last message: § Introduction → § 1.1 · 4 sentences in 3 stretches");
    expect(detail.closest("[hidden]")).toBeNull();
    expect(screen.getByText(/dark and stormy night/).className).toContain("ai-ctx-clip");   // two lines, then "more"
    await userEvent.click(screen.getByRole("button", { name: "more" }));
    expect(screen.getByText(/dark and stormy night/).className).not.toContain("ai-ctx-clip");
    await userEvent.click(screen.getByRole("button", { name: "less" }));
    expect(screen.getByText(/dark and stormy night/).className).toContain("ai-ctx-clip");
  });

  it("can be opened from the keyboard", async () => {
    chatServer();
    render(<AssistantPanel contextBar={bar} />);
    const line = await screen.findByRole("button", { name: /Introduction/ });
    line.focus();
    await userEvent.keyboard("{Enter}");
    expect(line.getAttribute("aria-expanded")).toBe("true");
    await userEvent.keyboard(" ");
    expect(line.getAttribute("aria-expanded")).toBe("false");
  });

  it("has no listening part when nothing new was heard", async () => {
    chatServer();
    render(<AssistantPanel contextBar={{ section: "Introduction", passage: "A line." }} />);
    const line = await screen.findByRole("button", { name: /Introduction/ });
    expect(line.textContent).not.toContain("🎧");
    await userEvent.click(line);
    expect(screen.queryByText(/Heard since/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Send what you heard with your next message" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Forget what you heard so far" })).toBeNull();
  });

  it("is not there without data", async () => {
    chatServer();
    const { container } = render(<AssistantPanel />);
    await screen.findByLabelText("Message to Chef");
    expect(container.querySelector(".ai-ctx")).toBeNull();
    cleanup();
    const again = render(<AssistantPanel contextBar={{}} />);
    await screen.findByLabelText("Message to Chef");
    expect(again.container.querySelector(".ai-ctx")).toBeNull();
  });

  it("toggles include, and clears with a labelled ✕", async () => {
    chatServer();
    const onInclude = vi.fn(), onClear = vi.fn();
    const { rerender } = render(<AssistantPanel contextBar={{ ...bar, onInclude, onClear }} />);
    await userEvent.click(await screen.findByRole("button", { name: /Introduction/ }));
    const chip = screen.getByRole("button", { name: "Send what you heard with your next message" });
    expect(chip.getAttribute("aria-pressed")).toBe("true");
    await userEvent.click(chip);
    expect(onInclude).toHaveBeenCalledWith(false);
    rerender(<AssistantPanel contextBar={{ ...bar, heard: { ...bar.heard, include: false }, onInclude, onClear }} />);
    expect(screen.getByRole("button", { name: "Send what you heard with your next message" }).getAttribute("aria-pressed")).toBe("false");
    expect(screen.getByRole("button", { name: /Introduction/ }).textContent).toContain("(not sent)");
    await userEvent.click(screen.getByRole("button", { name: "Send what you heard with your next message" }));
    expect(onInclude).toHaveBeenLastCalledWith(true);
    const x = screen.getByRole("button", { name: "Forget what you heard so far" });
    x.focus();
    await userEvent.keyboard("{Enter}");
    expect(onClear).toHaveBeenCalledTimes(1);
  });

  it("lets the passage be corrected when the app takes it", async () => {
    chatServer();
    const onPassage = vi.fn();
    render(<AssistantPanel contextBar={{ section: "One", passage: "Old.", onPassage }} />);
    await userEvent.click(await screen.findByRole("button", { name: /One/ }));
    await userEvent.click(screen.getByRole("button", { name: "more" }));
    await userEvent.type(screen.getByLabelText("Passage you're responding to"), "!");
    expect(onPassage).toHaveBeenCalledWith("Old.!");
  });
});

describe("the provider notice", () => {
  it("is whole before the first message, tiny after it, and whole again when the provider changes", async () => {
    chatServer();
    render(<AssistantPanel />);
    expect(await screen.findByText("What you discuss here is sent to Anthropic.")).toBeTruthy();
    await userEvent.type(screen.getByLabelText("Message to Chef"), "Hello");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    const tiny = await screen.findByRole("button", { name: "What you discuss here is sent to Anthropic." });
    expect(tiny.textContent).toContain("Sent to Anthropic");                   // (still visible, still says where it goes)
    expect(screen.queryByText("What you discuss here is sent to Anthropic.")).toBeNull();
    await userEvent.selectOptions(screen.getByLabelText("Model"), "openai:gpt");
    expect(await screen.findByText("What you discuss here is sent to OpenAI.")).toBeTruthy();
  });

  it("says nothing for a model on this computer, and is whole in a new conversation", async () => {
    chatServer();
    render(<AssistantPanel />);
    await userEvent.selectOptions(await screen.findByLabelText("Model"), "ollama:qwen");
    expect(screen.queryByText(/sent to/i)).toBeNull();
    await userEvent.selectOptions(screen.getByLabelText("Model"), "claude:sonnet");
    await userEvent.type(screen.getByLabelText("Message to Chef"), "Hello");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    await screen.findByRole("button", { name: "What you discuss here is sent to Anthropic." });
    await userEvent.click(await screen.findByRole("button", { name: "New conversation" }));
    await waitFor(() => expect(screen.getByText("What you discuss here is sent to Anthropic.")).toBeTruthy());
  });
});
