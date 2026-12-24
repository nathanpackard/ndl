// The open images: what the list says about each, which can be the second one, and what words can and can't do to one.
import type { components } from "./api/schema";

export type ImageEntry = components["schemas"]["ImageEntry"];

/** "64×64×64 · uint8" (color pictures say so). */
export const kindOf = (i: Pick<ImageEntry, "shape" | "dtype" | "color">) => `${i.shape.join("×")} · ${i.dtype}${i.color ? " · color" : ""}`;

export function sizeOf(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(bytes < 10240 ? 1 : 0)} KB`;
  return `${(bytes / 1024 ** 2).toFixed(bytes < 10 * 1024 ** 2 ? 1 : 0)} MB`;
}

/** The images a comparing function can take as its second one: every open image but the one it works on. */
export const otherImages = (images: ImageEntry[], current: string) => images.filter((i) => i.id !== current);

/** Why an image can't be edited with words (the picture goes to the model as a PNG), or null when it can. */
export function editProblem(image: Pick<ImageEntry, "shape" | "dtype" | "color"> | undefined | null): string | null {
  if (!image) return "There is no image open to edit.";
  if (image.dtype !== "uint8") return `Only 8-bit pictures can be edited with words, and this image is ${image.dtype}. Analyze ▸ Visualize ▸ to_displayable makes an 8-bit copy of it.`;
  const flat = image.shape.length === 2 || (image.shape.length === 3 && image.color);
  if (!flat) return `Only a flat picture (one gray or color image, not a stack or a volume) can be edited with words, and this one is ${image.shape.join("×")}.`;
  return null;
}

export interface MediaModel {
  model: string;
  kinds: string[];
  prompt_needed: boolean;
  prompt_max: number;
}

/** What the host has for this kind of job: never assumed, read from GET /api/media. */
export const modelsFor = <M extends { kinds: string[] }>(models: M[] | undefined, kind: "image" | "image-edit"): M[] => (models ?? []).filter((m) => m.kinds.includes(kind));

/** What a job's state means for the person: still working, finished, or ended without a result. */
export const working = (state: string) => state === "queued" || state === "running";
