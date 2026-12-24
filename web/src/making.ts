// Making an image from words, or changing one: the browser's side of a media job. Everything goes through the media-studio toolkit's routes
// (which hold the creator's choices) and ndl's own load route; the models run on this computer, outside the app.
import type { Job } from "./toolkits/media-studio";
import type { Wish } from "./MediaDialog";

const FINISHED = ["done", "failed", "cancelled"];
export const finished = (job: Job) => FINISHED.includes(job.state);

/** What a failed request said, in the server's own words. */
async function said(reply: Response): Promise<string> {
  const body = await reply.json().catch(() => null);
  const detail = (body as { detail?: unknown } | null)?.detail;
  return typeof detail === "string" ? detail : `That didn't work (${reply.status}); try again.`;
}

async function ok(reply: Response): Promise<Response> {
  if (!reply.ok) throw new Error(await said(reply));
  return reply;
}

/** Ask for the job. To edit, the current image goes in first: exported as a PNG and handed to the media toolkit. */
export async function startMaking(wish: Wish): Promise<Job> {
  const inputs: string[] = [];
  if (wish.kind === "image-edit") {
    const png = await (await ok(await fetch("/api/volume/export?format=png"))).blob();
    const sent = await (await ok(await fetch("/api/media/files", { method: "POST", body: png, headers: { "Content-Type": "image/png" } }))).json();
    inputs.push(sent.id);
  }
  const reply = await ok(await fetch("/api/media/jobs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ kind: wish.kind, model: wish.model, prompt: wish.prompt, settings: {}, inputs }),
  }));
  return reply.json();
}

export async function lookAt(id: string): Promise<Job> {
  return (await ok(await fetch(`/api/media/jobs/${id}`))).json();
}

export async function cancel(id: string): Promise<Job> {
  return (await ok(await fetch(`/api/media/jobs/${id}/cancel`, { method: "POST" }))).json();
}

const EXTENSIONS: Record<string, string> = { "image/png": "png", "image/jpeg": "jpg", "image/bmp": "bmp" };

/** A name for the new image: the start of the words. */
export const nameFromWords = (prompt: string, ext = "png") => `${prompt.trim().replace(/\s+/g, " ").slice(0, 40).trim() || "image"}.${ext}`;

/** The finished picture, opened as a new image in the list. Returns the name it was given. */
export async function takeResult(job: Job, prompt: string): Promise<string> {
  const file = await ok(await fetch(`/api/media/files/${job.id}`));
  const type = (file.headers.get("content-type") ?? "").split(";")[0].trim();
  const ext = EXTENSIONS[type];
  if (!ext) throw new Error(`The model made a ${type || "file"} that ndl can't open as an image.`);
  const name = nameFromWords(prompt, ext);
  await ok(await fetch(`/api/volume/load?${new URLSearchParams({ name })}`, { method: "POST", body: await file.blob() }));
  return name;
}
