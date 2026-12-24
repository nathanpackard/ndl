// The media-studio toolkit's own typed client (types generated from its API: schema.d.ts).
import createClient from "openapi-fetch";
import { lateFetch, origin } from "../app-server";
import type { components, paths } from "./schema";

export type Overview = components["schemas"]["Overview"];
export type Model = components["schemas"]["Model"];
export type Job = components["schemas"]["Job"];
export type MediaFile = components["schemas"]["File"];
export type SavedVoice = components["schemas"]["Voice"];
export const mediaApi = createClient<paths>({ baseUrl: origin(), fetch: lateFetch });

/** Where a made or brought-in file can be read (an <img>, <video> or <audio> takes this: it streams with ranges). */
export const fileUrl = (id: string) => `${origin()}/api/media/files/${id}`;
