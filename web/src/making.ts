// Making an image from words, or changing one: the browser's side of a media job. Everything goes through the media-studio toolkit's typed client (`mediaApi`)
// (which hold the creator's choices) and ndl's own load route; the models run on this computer, outside the app.
import { mediaApi, type Job } from "./toolkits/media-studio";
import type { MediaOverview, Wish } from "./MediaDialog";

const FINISHED = ["done", "failed", "cancelled"];
export const finished = (job: Job) => FINISHED.includes(job.state);

/** What a failed request said, in the server's own words. */
const said = (error: unknown, status: number): string => {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  return typeof detail === "string" ? detail : `That didn't work (${status}); try again.`;
};

/** What the host has for making pictures ("off" when there is no media service to ask). */
export async function readOverview(): Promise<MediaOverview | "off"> {
  const { data } = await mediaApi.GET("/api/media").catch(() => ({ data: undefined }));
  return data ? (data as unknown as MediaOverview) : "off";
}

/** Ask for the job. To edit, the current image goes in first: exported as a PNG and handed to the media toolkit. */
export async function startMaking(wish: Wish): Promise<Job> {
  const inputs: string[] = [];
  if (wish.kind !== "image") {
    const exported = await fetch("/api/volume/export?format=png");
    if (!exported.ok) throw new Error(said(await exported.json().catch(() => null), exported.status));
    const sent = await mediaApi.POST("/api/media/files", {
      body: (await exported.blob()) as unknown as undefined,
      bodySerializer: (b) => b as unknown as BodyInit,
      headers: { "Content-Type": "image/png" },
    });
    if (!sent.data) throw new Error(said(sent.error, sent.response.status));
    inputs.push(sent.data.id);
  }
  const { data, error, response } = await mediaApi.POST("/api/media/jobs", { body: { kind: wish.kind, model: wish.model, prompt: wish.prompt, settings: wish.settings ?? {}, inputs } });
  if (!data) throw new Error(said(error, response.status));
  return data;
}

export async function lookAt(id: string): Promise<Job> {
  const { data, error, response } = await mediaApi.GET("/api/media/jobs/{job_id}", { params: { path: { job_id: id } } });
  if (!data) throw new Error(said(error, response.status));
  return data;
}

export async function cancel(id: string): Promise<Job> {
  const { data, error, response } = await mediaApi.POST("/api/media/jobs/{job_id}/cancel", { params: { path: { job_id: id } } });
  if (!data) throw new Error(said(error, response.status));
  return data;
}

const EXTENSIONS: Record<string, string> = { "image/png": "png", "image/jpeg": "jpg", "image/bmp": "bmp", "application/x-npy": "npy" };

/** A name for the new image: the start of the words. */
export const nameFromWords = (prompt: string, ext = "png") => `${prompt.trim().replace(/\s+/g, " ").slice(0, 40).trim() || "image"}.${ext}`;

/** The finished picture, opened as a new image in the list. Returns the name it was given. */
export async function takeResult(job: Job, prompt: string, called?: string): Promise<string> {
  const file = await mediaApi.GET("/api/media/files/{file_id}", { params: { path: { file_id: job.id } }, parseAs: "blob" });
  if (!file.data) throw new Error(said(file.error, file.response.status));
  const type = (file.response.headers.get("content-type") ?? "").split(";")[0].trim();
  const ext = EXTENSIONS[type];
  if (!ext) throw new Error(`The model made a ${type || "file"} that ndl can't open as an image.`);
  const name = called ? `${called}.${ext}` : nameFromWords(prompt, ext);
  const loaded = await fetch(`/api/volume/load?${new URLSearchParams({ name })}`, { method: "POST", body: file.data });
  if (!loaded.ok) throw new Error(said(await loaded.json().catch(() => null), loaded.status));
  return name;
}
