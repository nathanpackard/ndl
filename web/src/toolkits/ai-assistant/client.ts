// The ai-assistant toolkit's own typed client (types generated from its API: schema.d.ts), and the
// live stream of a turn's events.
import createClient from "openapi-fetch";
import { lateFetch, origin } from "../app-server";
import type { components, paths } from "./schema";

export type Overview = components["schemas"]["Overview"];
export type ConversationView = components["schemas"]["ConversationView"];
export type QueueItem = components["schemas"]["QueueItem"];
export type LimitView = components["schemas"]["LimitView"];
export type Model = components["schemas"]["Model"];
export type Team = components["schemas"]["Team"];

// What a turn is made of, as the server sends it (one shape per `type`).
export type AssistantEvent =
  | { type: "retry"; why: string; at: number; again: string; auto?: boolean; choose?: boolean } // a provider was busy or limited: send `again` to carry on
  | { type: "start"; turn: number }
  | { type: "text"; text: string }
  | { type: "delta"; text: string } // the answer as it's written (the whole of it follows as "text")
  | { type: "tool"; tool?: string; text: string; sub?: boolean }
  | { type: "permission"; id: string; tool: string; file?: string; place?: string; where?: string; diff?: string; category?: string;
      verdict?: "approved" | "declined" | "auto" | "held" | "held-approved" | "held-declined"; note?: string; undoable?: boolean }
  | { type: "decided"; id: string; verdict: string }
  | { type: "refused"; text: string }
  | { type: "edited"; file: string; ok: boolean }
  | { type: "undo"; tool: string; file: string }
  | ({ type: "limit" } & LimitView)
  | { type: "error"; text: string }
  | { type: "note"; text: string }
  | { type: "steps"; steps: { text: string; now: string; state: "todo" | "doing" | "done" }[] }
  | { type: "question"; id: string; questions: { question: string; header: string; multiSelect: boolean; options: { label: string; description: string }[] }[] }
  | { type: "done"; cost: number; error: boolean; queued: number }
  | { type: "idle" };

// Which film, book, … this is about, when the app has one assistant for each.
const about = (contextId?: string): Record<string, string> => (contextId ? { "x-assistant-context": encodeURIComponent(contextId) } : {});

export const assistantClient = (contextId?: string) => createClient<paths>({ baseUrl: origin(), fetch: lateFetch, headers: about(contextId) });

export function problem(error: unknown): string {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((d) => (d as { msg?: string }).msg ?? "").join("; ");
  return "Something went wrong; try again.";
}

// Follow a turn as it happens (Server-Sent Events over fetch, so it works the same everywhere, tests
// included). Calls onEvent for each event; resolves when the turn is done (or nothing was running).
export async function follow(cid: string, since: number, onEvent: (ev: AssistantEvent) => void, signal?: AbortSignal, contextId?: string): Promise<void> {
  const url = `${origin()}/api/assistant/conversations/${encodeURIComponent(cid)}/stream?since=${since}`;
  const res = await lateFetch(new Request(url, { signal, headers: about(contextId) }));
  if (!res.ok || !res.body) return;
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let cut;
    while ((cut = buffer.indexOf("\n\n")) >= 0) {
      const chunk = buffer.slice(0, cut);
      buffer = buffer.slice(cut + 2);
      for (const line of chunk.split("\n")) {
        if (!line.startsWith("data: ")) continue;
        const ev = JSON.parse(line.slice(6)) as AssistantEvent;
        onEvent(ev);
        if (ev.type === "done" || ev.type === "idle") return;
      }
    }
  }
}
