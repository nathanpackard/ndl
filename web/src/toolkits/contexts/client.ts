// The contexts toolkit's own typed client (types generated from its API: schema.d.ts).
import createClient from "openapi-fetch";
import { lateFetch, origin } from "../app-server";
import type { components, paths } from "./schema";

export type ContextItem = components["schemas"]["ContextItem"];
export type ContextList = components["schemas"]["ContextList"];
export type Change = components["schemas"]["Change"];
export type Version = components["schemas"]["Version"];
export type CollabStatus = components["schemas"]["TeamStatus"];

export const contextsApi = createClient<paths>({ baseUrl: origin(), fetch: lateFetch });

export function problem(error: unknown): string {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((d) => (d as { msg?: string }).msg ?? "").join("; ");
  return "Something went wrong; try again.";
}

export const plural = (noun: string) => (noun.endsWith("s") ? noun : `${noun}s`);
export const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

export function ago(seconds?: number | null): string {
  if (!seconds) return "";
  const d = Date.now() / 1000 - seconds;
  if (d < 60) return "just now";
  if (d < 3600) return `${Math.round(d / 60)} min ago`;
  if (d < 86400) return `${Math.round(d / 3600)} h ago`;
  if (d < 86400 * 30) return `${Math.round(d / 86400)} days ago`;
  return new Date(seconds * 1000).toLocaleDateString();
}
