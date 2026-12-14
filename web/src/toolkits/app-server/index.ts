// app-server (Bugalug toolkit), web side: talking to the app's own server.
//
//   import { api, onAppChange } from "@toolkits/app-server";
//   const { data, error } = await api.GET("/api/health");      // typed from the server's OpenAPI
//
// `api` is an openapi-fetch client typed with the app's generated schema (src/api/schema.d.ts,
// made by `npm run api` from the server's OpenAPI description), so the browser and the server
// can't disagree about a request or a reply without the type check failing.

import createClient from "openapi-fetch";
import type { paths } from "../../api/schema";

// The page's own origin: requests need a full URL (servers and test runners can't resolve relative ones).
export const origin = () => (typeof window !== "undefined" ? window.location.origin : "http://localhost");

// fetch looked up on every request (not captured once), so tests and other tooling can stand in for it.
export const lateFetch = (req: Request) => globalThis.fetch(req);

export const api = createClient<paths>({ baseUrl: origin(), fetch: lateFetch });

// Reload the page when the app restarts with new code (a kept or undone change), unless the
// person is in the middle of something (pass a function that says so).
export function onAppChange(busy: () => boolean = () => false, everyMs = 2000): () => void {
  let first: string | null = null;
  let stopped = false;
  const tick = async () => {
    if (stopped) return;
    try {
      // A build names its script by its content hash, so a new build means a new name.
      const page = await (await fetch("/", { cache: "no-store" })).text();
      const id = page.match(/assets\/[^"']+\.js/)?.[0] ?? page.length.toString();
      if (first === null) first = id;
      else if (id !== first && !busy()) return location.reload();
    } catch {
      /* the app is restarting: try again */
    }
    setTimeout(tick, everyMs);
  };
  setTimeout(tick, everyMs);
  return () => {
    stopped = true;
  };
}
