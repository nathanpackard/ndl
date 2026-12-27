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
  inputs?: Record<string, number | number[]>;
  limits?: Record<string, (number | string)[]>;
}

type Shaped = Pick<ImageEntry, "shape" | "color">;

/** How many of an image's axes are space: a colour image's last axis (red, green, blue) is not one. Colour is not depth. */
export const spatialAxes = (i: Shaped) => i.shape.length - (i.color ? 1 : 0);

/** What an image is, in words made from its real shape: "flat picture (2 spatial axes, colour)" or "volume (3 spatial axes)". */
export function shapeWords(i: Shaped): string {
  const n = spatialAxes(i);
  return `${n <= 2 ? "flat picture" : "volume"} (${n} spatial ${n === 1 ? "axis" : "axes"}, ${i.color ? "colour" : "grey"})`;
}

/** Why an image can't be made 3D (it has to be one flat 8-bit picture), or null when it can. */
export function volumeProblem(image: Pick<ImageEntry, "shape" | "dtype" | "color"> | undefined | null): string | null {
  if (!image) return "There is no image open to make 3D.";
  const n = spatialAxes(image);
  if (n !== 2) return `This image already has ${n} spatial axes; it needs to be a flat picture (2 spatial axes, gray or color), and this one is ${image.shape.join("×")}.`;
  return editProblem(image);
}

/** What the host has for this kind of job: never assumed, read from GET /api/media. */
export const modelsFor = <M extends { kinds: string[] }>(models: M[] | undefined, kind: "image" | "image-edit" | "image-volume" | "image-3d" | "image-depth"): M[] => (models ?? []).filter((m) => m.kinds.includes(kind));

/** What a job's state means for the person: still working, finished, or ended without a result. */
export const working = (state: string) => state === "queued" || state === "running";
