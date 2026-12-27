// What the in-app assistant may propose about making pictures: the same media-studio jobs the New ▸ "Make an image from words…"
// menu asks for, so "load a new picture of a generated dog" works from the assistant's chat too. The person approves first (an Apply card).
import type { Action } from "@toolkits/ai-assistant/actions";
import type { MediaModel } from "./images";
import type { MediaOverview, Wish } from "./MediaDialog";
import { editProblem, volumeProblem } from "./images";

/** Words saying why this person may not make pictures here (from `access.may("media")`), or "" when they may. */
type NotAllowed = () => string;

/** What the host has for making pictures (null while it is being asked), looked at when an action is proposed or run. */
type Overview = () => MediaOverview | null | "off";

const STILL_ASKING = "Still asking this computer which picture models it has: ask again in a moment.";

const pictureModels = (overview: Overview) =>
  overview() && overview() !== "off" ? overview().models.filter((m) => m.kinds.includes("image")) : [];

/** Making a picture from words: one media-studio job, shown by the app's own progress bar, the finished picture opening as a new image. */
export function makePictureAction(make: (wish: Wish) => Promise<void>, overview: Overview, notAllowed: NotAllowed = () => ""): Action {
  return {
    name: "make-picture",
    description:
      "Make a new picture from words, on this computer's own picture models (the media-studio toolkit). While it works, its progress shows beside the images, and the finished picture opens as a new image in the viewer. Give the words for the picture in 'words'.",
    fields: { words: "what to make, in a few words (e.g. 'a generated dog sitting in a park, photograph')" },
    describe: (v) => {
      try {
        if (notAllowed()) throw new Error(notAllowed());
        const words = String(v.words ?? "").trim();
        if (!words) throw new Error("There's nothing to make: say what picture to make, in a few words.");
        if (overview() === null) throw new Error(STILL_ASKING);
        const models = pictureModels(overview);
        if (!models.length) throw new Error("This computer has no picture models to make pictures with. Ask the creator to allow pictures for this app in Bugalug, then try again.");
        return `Make a new picture: "${words}" (on ${models.length === 1 ? models[0].model : `one of ${models.length} picture models`}). It will open as a new image when it's done.`;
      } catch (e) {
        return e as Error;
      }
    },
    run: async (v) => {
      if (notAllowed()) throw new Error(notAllowed());
      const words = String(v.words ?? "").trim();
      if (!words) throw new Error("There's nothing to make: say what picture to make, in a few words.");
      const model = pictureModels(overview)[0];
      if (!model) throw new Error("This computer has no picture models to make pictures with.");
      await make({ kind: "image", model: model.model, prompt: words });
    },
  };
}

/** Changing the picture open in the viewer with words: it goes to the model as a PNG first, and the changed one opens as a new image. */
export function editPictureAction(make: (wish: Wish) => Promise<void>, overview: Overview, notAllowed: NotAllowed, image: () => { shape: string[]; dtype: string; color: boolean; name: string } | undefined): Action {
  return {
    name: "edit-picture",
    description:
      "Change the picture open in the viewer with words, on this computer's picture models (the media-studio toolkit): the picture is sent to the model and the changed one opens as a new image. Only 8-bit flat pictures can be changed. Give the change in 'words'.",
    fields: { words: "how to change the picture, in a few words" },
    describe: (v) => {
      try {
        if (notAllowed()) throw new Error(notAllowed());
        const words = String(v.words ?? "").trim();
        if (!words) throw new Error("There's nothing to change: say what to change the picture by, in a few words.");
        const problem = editProblem(image());
        if (problem) throw new Error(problem);
        if (overview() === null) throw new Error(STILL_ASKING);
        const models = overview() && overview() !== "off" ? overview().models.filter((m) => m.kinds.includes("image-edit")) : [];
        if (!models.length) throw new Error("This computer has no picture models that can change a picture. Ask the creator to allow picture changes for this app in Bugalug, then try again.");
        return `Change the open picture: "${words}" (on ${models[0].model}). The changed picture will open as a new image.`;
      } catch (e) {
        return e as Error;
      }
    },
    run: async (v) => {
      if (notAllowed()) throw new Error(notAllowed());
      const words = String(v.words ?? "").trim();
      if (!words) throw new Error("There's nothing to change: say what to change the picture by, in a few words.");
      const problem = editProblem(image());
      if (problem) throw new Error(problem);
      const models = overview() && overview() !== "off" ? overview().models.filter((m) => m.kinds.includes("image-edit")) : [];
      const model = models[0];
      if (!model) throw new Error("This computer has no picture models that can change a picture.");
      await make({ kind: "image-edit", model: model.model, prompt: words });
    },
  };
}

/** The depth choices, by name: more layers are a finer depth and a bigger volume. */
export const LAYER_CHOICES: Record<string, number> = { quick: 32, normal: 64, detailed: 128 };
const DEFAULT_LAYERS = LAYER_CHOICES.normal;

/** "detailed", "detailed 128", "quick 32" or a number; nothing means normal. Throws in plain words for what it can't read. */
export function layersFrom(value: unknown): number {
  const text = String(value ?? "").trim().toLowerCase();
  if (!text) return DEFAULT_LAYERS;
  const word = Object.keys(LAYER_CHOICES).find((w) => text.startsWith(w));
  if (word) return LAYER_CHOICES[word];
  const n = Number(text);
  if (!Number.isInteger(n) || n < 2 || n > 1024) throw new Error("layers is quick 32, normal 64 or detailed 128 (or a whole number from 2 to 1024).");
  return n;
}

/** "solid" (the default: filled from its depth to the far side), "surface" (one layer thin), or a whole number of layers; returns the thickness asked for and what to call it, or null for the thickness when it is solid (= the layers). */
function fillFrom(fill: unknown, thickness: unknown, layers: number): { thickness: number; label: string } {
  const num = String(thickness ?? "").trim();
  if (num) {
    const n = Number(num);
    if (!Number.isInteger(n) || n < 1 || n > 1024) throw new Error("thickness is a whole number from 1 (thin) up.");
    return { thickness: n, label: `thickness ${n}` };
  }
  const text = String(fill ?? "").trim().toLowerCase();
  if (!text || text.startsWith("solid")) return { thickness: layers, label: "solid" };
  if (text.startsWith("surface")) return { thickness: 1, label: "surface" };
  throw new Error("fill is 'solid' (the default) or 'surface'.");
}

const RELIEF = "Relief (3D from one picture)";

/** The voxel choices of the real 3D model, by name: more voxels are a finer model and a bigger volume. */
export const VOXEL_CHOICES: Record<string, number> = { quick: 64, normal: 128, detailed: 256 };

/** "detailed", "detailed 256", "quick 64" or a number; nothing means normal. Throws in plain words for what it can't read. */
export function voxelsFrom(value: unknown): number {
  const text = String(value ?? "").trim().toLowerCase();
  if (!text) return VOXEL_CHOICES.detailed;      // (the default: 256, a finer model than 'normal 128'; it costs about ten seconds more)
  const word = Object.keys(VOXEL_CHOICES).find((w) => text.startsWith(w));
  if (word) return VOXEL_CHOICES[word];
  const n = Number(text);
  if (!Number.isInteger(n) || n < 32 || n > 512) throw new Error("voxels is quick 64, normal 128 or detailed 256 (or a whole number from 32 to 512).");
  return n;
}

/** "yes"/"solid" (the default) or "no"/"hollow" (a shell); returns whether the inside is filled. */
function solidFrom(value: unknown): boolean {
  const text = String(value ?? "").trim().toLowerCase();
  if (!text || ["yes", "true", "1", "solid", "filled"].some((w) => text.startsWith(w))) return true;
  if (["no", "false", "0", "hollow", "shell"].some((w) => text.startsWith(w))) return false;
  throw new Error("solid is 'yes' (filled inside, the default) or 'no' (a hollow shell).");
}

/** The model's own resolution, only when asked for by number (512 is its default and the lowest memory). */
function resolutionFrom(value: unknown): number | undefined {
  const text = String(value ?? "").trim();
  if (!text) return undefined;
  const n = Number(text);
  if (!Number.isInteger(n) || n < 512 || n > 1536) throw new Error("resolution is a whole number from 512 (the default) to 1536.");
  return n;
}

type Open = () => { shape: number[]; dtype: string; color: boolean; name: string } | undefined;

/** Making the open flat picture 3D, two ways. method "model" (the default): a real image-to-3D model, which guesses the hidden sides. method "relief": a model's depth for each pixel, each pixel placed at its depth (one side only). Either opens as a (depth, height, width, 3) volume, a new image. */
export function make3dAction(make: (wish: Wish) => Promise<void>, overview: Overview, notAllowed: NotAllowed, image: Open): Action {
  const found = (kind: string): MediaModel[] =>
    overview() && overview() !== "off" ? overview().models.filter((m) => m.kinds.includes(kind) && (m.inputs?.image === undefined || m.inputs.image === 1)) : [];
  const NO_MODEL = `This computer has no real 3D model for this app (the picture-to-3D model isn't installed or isn't allowed for this app). The relief is still possible: ${RELIEF} makes a depth map into a volume, with one side only and nothing known of the hidden sides. Say method relief to use it. To get the real model, ask the creator to allow "a real 3D model from a picture" for this app in Bugalug.`;
  const NO_DEPTH = "This computer has no depth model that can make a picture 3D. Ask the creator to allow depth and 3D for this app in Bugalug, then try again.";
  const methodOf = (v: Record<string, unknown>): "model" | "relief" => {
    const text = String(v.method ?? "").trim().toLowerCase();
    if (!text || text.startsWith("model") || text === "real") return "model";
    if (text.startsWith("relief")) return "relief";
    throw new Error("method is 'model' (a real 3D model, the default) or 'relief' (a depth map as a volume).");
  };
  const check = (v: Record<string, unknown>) => {
    if (notAllowed()) throw new Error(notAllowed());
    const method = methodOf(v);
    const problem = volumeProblem(image());
    if (problem) throw new Error(problem);
    if (method === "model") {
      const voxels = voxelsFrom(v.voxels);
      const solid = solidFrom(v.solid);
      return { method, voxels, solid, resolution: resolutionFrom(v.resolution) } as const;
    }
    const layers = layersFrom(v.layers);
    const { thickness, label } = fillFrom(v.fill, v.thickness, layers);
    return { method, layers, thickness, label } as const;
  };
  const base = () => (image()?.name ?? "image").replace(/\.[^.]*$/, "");
  return {
    name: "make-3d",
    description:
      "Make the open flat picture 3D, on this computer's own models (the media-studio toolkit); the result opens as a new image with a real depth axis and the picture stays as it is (a colour picture has no depth: its three channels are red, green and blue). method 'model' (the default) is a real 3D model: it guesses the hidden sides, a first run loads a large model and takes a few minutes. method 'relief' is " +
      RELIEF +
      ": the depth of each pixel is estimated and laid out as a volume, one side only, cheaper and quicker. If there is no real 3D model here, say so plainly and offer the relief. Only a flat 8-bit picture can be made 3D.",
    fields: {
      method: "'model' (the default: a real 3D model that guesses the hidden sides) or 'relief' (a depth map as a volume, one side only)",
      voxels: "model only, the fineness. LEAVE THIS OUT unless the person asks for a coarser or finer model: left out it is 256 (detailed). Otherwise 'quick 64' or 'normal 128'",
      solid: "model only. LEAVE THIS OUT unless the person asks for a hollow shell ('no'): left out it is filled inside (solid)",
      resolution: "model only, optional: the model's own resolution as a number, 512 (the default) to 1536 (slower, more memory)",
      layers: "relief only, how finely to cut the depth: 'quick 32', 'normal 64' (the default) or 'detailed 128'",
      fill: "relief only: 'solid' (the default: each point is filled from its depth to the far side) or 'surface' (one layer thin, a sheet)",
      thickness: "relief only, optional: an exact number of layers each point is repeated going away from the camera (overrides fill)",
    },
    describe: (v) => {
      try {
        const c = check(v);
        if (overview() === null) throw new Error(STILL_ASKING);
        if (c.method === "model") {
          const models = found("image-3d");
          if (!models.length) throw new Error(NO_MODEL);
          return `Make "${image()?.name}" 3D with a real 3D model: it guesses the hidden sides. ${c.voxels} voxels along its longest side, ${c.solid ? "filled inside" : "a hollow shell"}${c.resolution ? `, resolution ${c.resolution}` : ""} (on ${models[0].model}). The first run loads a large model and takes a few minutes. The volume will open as a new image when it's done.`;
        }
        const models = found("image-volume");
        if (!models.length) throw new Error(NO_DEPTH);
        return `${RELIEF}: make "${image()?.name}" 3D from its depth, one side only: ${c.layers} depth layers, ${c.label} (on ${models[0].model}). The volume will open as a new image when it's done.`;
      } catch (e) {
        return e as Error;
      }
    },
    run: async (v) => {
      const c = check(v);
      if (overview() === null) throw new Error(STILL_ASKING);
      if (c.method === "model") {
        const model = found("image-3d")[0];
        if (!model) throw new Error(NO_MODEL);
        await make({ kind: "image-3d", model: model.model, prompt: "", settings: { voxels: c.voxels, solid: c.solid ? 1 : 0, ...(c.resolution ? { resolution: c.resolution } : {}) }, name: `${base()} 3d` });
        return;
      }
      const model = found("image-volume")[0];
      if (!model) throw new Error(NO_DEPTH);
      await make({ kind: "image-volume", model: model.model, prompt: "", settings: { depth_layers: c.layers, thickness: c.thickness }, name: `${base()} relief` });
    },
  };
}

/** A grey picture of distance (a depth map) from the open flat picture; it opens as a new image. */
export function depthImageAction(make: (wish: Wish) => Promise<void>, overview: Overview, notAllowed: NotAllowed, image: Open): Action {
  const models = (): MediaModel[] =>
    overview() && overview() !== "off" ? overview().models.filter((m) => m.kinds.includes("image-depth") && (m.inputs?.image === undefined || m.inputs.image === 1)) : [];
  const NONE = "This computer has no depth model that can make a depth image. Ask the creator to allow depth and 3D for this app in Bugalug, then try again.";
  const check = () => {
    if (notAllowed()) throw new Error(notAllowed());
    const problem = volumeProblem(image());
    if (problem) throw new Error(problem.replace("already has", "has").replace("to make 3D", "for a depth image"));
  };
  return {
    name: "depth-image",
    description:
      "Make a depth image of the open flat picture, on this computer's depth model (the media-studio toolkit): a grey picture of distance, light near and dark far. It opens as a new image; the picture stays as it is. Only a flat 8-bit picture can have one.",
    fields: {},
    describe: () => {
      try {
        check();
        if (overview() === null) throw new Error(STILL_ASKING);
        const found = models();
        if (!found.length) throw new Error(NONE);
        return `Make a depth image of "${image()?.name}": a grey picture of distance, light near and dark far (on ${found[0].model}). It will open as a new image when it's done.`;
      } catch (e) {
        return e as Error;
      }
    },
    run: async () => {
      check();
      if (overview() === null) throw new Error(STILL_ASKING);
      const model = models()[0];
      if (!model) throw new Error(NONE);
      const base = (image()?.name ?? "image").replace(/\.[^.]*$/, "");
      await make({ kind: "image-depth", model: model.model, prompt: "", name: `${base} depth` });
    },
  };
}
