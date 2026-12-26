// The ask mode: one question posted to <base>/ask, the answer shown as text with safe links, and nothing stored.
import { describe, expect, it, vi } from "vitest";
import { mountAsk } from "./ask";

const answer = (body: unknown) => vi.fn(async () => ({ json: async () => body }) as Response);

describe("ask mode", () => {
  it("posts one question to <base>/ask and shows the text with only local links", async () => {
    const fetcher = answer({ text: "<b>Open it.</b>", links: [{ label: "Settings", href: "/settings" }, { label: "Evil", href: "//evil.example" }, { label: "Abs", href: "https://evil.example/" }] });
    const host = document.createElement("div");
    const h = mountAsk(host, { transport: "ask", base: "/api/guide", extra: () => ({ page: "/me" }), fetcher: fetcher as unknown as typeof fetch });
    await h.ask("Where?");
    const [url, init] = fetcher.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/guide/ask");
    expect(JSON.parse(init.body as string)).toEqual({ question: "Where?", history: [], page: "/me" });
    expect(host.querySelector("b")).toBeNull();                              // (text, never HTML)
    expect(host.textContent).toContain("<b>Open it.</b>");
    const links = [...host.querySelectorAll("a")];
    expect(links.map((a) => a.getAttribute("href"))).toEqual(["/settings"]);
    expect(links[0].textContent).toBe("Take me there: Settings");
  });

  it("stores nothing and survives a failure", async () => {
    const before = Object.keys(localStorage).length;
    const host = document.createElement("div");
    const h = mountAsk(host, { transport: "ask", base: "/g", fetcher: (async () => { throw new Error("down"); }) as unknown as typeof fetch });
    await h.ask("hi");
    expect(host.textContent).toContain("couldn’t reach");
    expect(Object.keys(localStorage).length).toBe(before);
    expect(host.querySelector("button")?.disabled).toBe(false);
  });

  it("keeps the last 6 turns and the walk in memory, sends them with each question, shows suggestions as buttons, and starts over", async () => {
    const replies = [{ text: "Step 1 of 3. Do it.\nOk?", suggestions: ["Done", "Skip this", "Show me where", "extra"], walk: { doc: "d", step: 1, of: 3 } }, { text: "Step 2 of 3.", suggestions: ["Done"], walk: { doc: "d", step: 2, of: 3 } }];
    const fetcher = vi.fn(async () => ({ json: async () => replies.shift() ?? { text: "more" } }) as Response);
    const host = document.createElement("div");
    const h = mountAsk(host, { transport: "ask", base: "/g", greeting: "Hi", fetcher: fetcher as unknown as typeof fetch });
    const before = JSON.stringify(Object.entries(localStorage)) + JSON.stringify(Object.entries(sessionStorage));
    await h.ask("help me");
    const tray = () => [...host.querySelectorAll(".ai-ask-suggest button")].map((b) => b.textContent);
    expect(tray()).toEqual(["Done", "Skip this", "Show me where"]);          // (at most three)
    (host.querySelector(".ai-ask-suggest button") as HTMLButtonElement).click();   // "Done" sends itself
    await vi.waitFor(() => expect(fetcher).toHaveBeenCalledTimes(2));
    const second = JSON.parse((fetcher.mock.calls[1] as unknown as [string, RequestInit])[1].body as string);
    expect(second).toMatchObject({ question: "Done", walk: { doc: "d", step: 1 }, history: [{ role: "me", text: "help me" }, { role: "guide", text: "Step 1 of 3. Do it.\nOk?" }] });
    for (let i = 0; i < 6; i++) await h.ask(`q${i}`);
    const last = JSON.parse((fetcher.mock.calls.at(-1) as unknown as [string, RequestInit])[1].body as string);
    expect(last.history).toHaveLength(6);
    (host.querySelector(".ai-ask-over") as HTMLButtonElement).click();
    expect(host.querySelector(".ai-ask-log")!.textContent).toBe("Hi");
    await h.ask("again");
    const fresh = JSON.parse((fetcher.mock.calls.at(-1) as unknown as [string, RequestInit])[1].body as string);
    expect(fresh.history).toEqual([]);
    expect(fresh.walk).toBeUndefined();
    expect(JSON.stringify(Object.entries(localStorage)) + JSON.stringify(Object.entries(sessionStorage))).toBe(before);
  });
});
