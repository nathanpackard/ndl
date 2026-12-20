// app-server (Bugalug toolkit): a pretend server for web tests, so a page or a toolkit's panel can be
// tested in the simulated browser without the real server.
//
//   const server = fakeServer({
//     "GET /api/backlog": () => ({ items: [] }),
//     "PATCH /api/backlog/{item_id}": ({ params, body }) => ({ ...item, ...body }),
//     "POST /api/backlog": () => ({ status: 400, json: { detail: "An item needs a title." } }),
//   });
//   ... render, click ...
//   expect(server.calls("PATCH /api/backlog/{item_id}")[0].body).toEqual({ status: "done" });
//
// A handler returns the reply's JSON, or { status, json } for anything but 200, or { text, type } for a
// reply that isn't JSON (an event stream: type "text/event-stream"). A request no handler
// knows gets a 404, and is recorded too (server.unknown), so a test can say nothing unexpected happened.
import { vi } from "vitest";

export interface FakeRequest {
  method: string;
  path: string;
  params: Record<string, string>;
  query: URLSearchParams;
  body: any; // eslint-disable-line @typescript-eslint/no-explicit-any
}
// A request's body: its JSON, or its text as sent when it is not JSON (a recording, say).
const plain = (text: string): unknown => {
  try {
    return JSON.parse(text);
  } catch {
    return text;
  }
};

type Reply = { status: number; json?: unknown } | unknown;
type Handler = (req: FakeRequest) => Reply | Promise<Reply>;

function match(pattern: string, path: string): Record<string, string> | null {
  const p = pattern.split("/"), a = path.split("/");
  if (p.length !== a.length) return null;
  const params: Record<string, string> = {};
  for (let i = 0; i < p.length; i++) {
    if (p[i].startsWith("{") && p[i].endsWith("}")) params[p[i].slice(1, -1)] = decodeURIComponent(a[i]);
    else if (p[i] !== a[i]) return null;
  }
  return params;
}

export function fakeServer(routes: Record<string, Handler>) {
  const log: (FakeRequest & { route: string })[] = [];
  const unknown: string[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const req = input instanceof Request ? input : new Request(String(input), init);
      const url = new URL(req.url);
      const text = req.method === "GET" || req.method === "HEAD" ? "" : await req.text();
      for (const [route, handler] of Object.entries(routes)) {
        const [method, pattern] = route.split(" ");
        const params = method === req.method ? match(pattern, url.pathname) : null;
        if (!params) continue;
        const r: FakeRequest = { method, path: url.pathname, params, query: url.searchParams, body: text ? plain(text) : undefined };
        log.push({ ...r, route });
        const out = await handler(r);
        if (out !== null && typeof out === "object" && typeof (out as { text?: unknown }).text === "string" && "type" in (out as object)) {
          const raw = out as { status?: number; text: string; type: string };  // a reply that isn't JSON (e.g. an event stream)
          return new Response(raw.text, { status: raw.status ?? 200, headers: { "Content-Type": raw.type } });
        }
        const explicit = out !== null && typeof out === "object" && "status" in (out as object) && typeof (out as { status: unknown }).status === "number";
        const status = explicit ? (out as { status: number }).status : 200;
        const json = explicit ? (out as { json?: unknown }).json : out;
        return new Response(JSON.stringify(json ?? {}), { status, headers: { "Content-Type": "application/json" } });
      }
      unknown.push(`${req.method} ${url.pathname}`);
      return new Response(JSON.stringify({ detail: "Not found" }), { status: 404, headers: { "Content-Type": "application/json" } });
    }),
  );
  return {
    calls: (route: string) => log.filter((c) => c.route === route),
    unknown,
  };
}
