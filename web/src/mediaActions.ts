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

/** Making the open flat picture 3D: its depth is estimated by a model and each pixel placed at its depth, giving a (depth, height, width, 3) volume that opens as a new image. */
export function make3dAction(make: (wish: Wish) => Promise<void>, overview: Overview, notAllowed: NotAllowed, image: () => { shape: number[]; dtype: string; color: boolean; name: string } | undefined): Action {
  const models = (): MediaModel[] =>
    overview() && overview() !== "off" ? overview().models.filter((m) => m.kinds.includes("image-volume") && (m.inputs?.image === undefined || m.inputs.image === 1)) : [];
  const check = (v: Record<string, unknown>) => {
    if (notAllowed()) throw new Error(notAllowed());
    const problem = volumeProblem(image());
    if (problem) throw new Error(problem);
    const layers = layersFrom(v.layers);
    const { thickness, label } = fillFrom(v.fill, v.thickness, layers);
    return { layers, thickness, label };
  };
  return {
    name: "make-3d",
    description:
      "Make the open flat picture 3D, on this computer's depth model (the media-studio toolkit): the depth of each pixel is estimated and the picture becomes a volume with a real depth axis (a colour picture has no depth: its three channels are red, green and blue). The volume opens as a new image; the picture stays as it is. Only a flat 8-bit picture can be made 3D.",
    fields: {
      layers: "how finely to cut the depth: 'quick 32', 'normal 64' (the default) or 'detailed 128'",
      fill: "'solid' (the default: each point is filled from its depth to the far side) or 'surface' (one layer thin, a sheet)",
      thickness: "optional: an exact number of layers each point is repeated going away from the camera (overrides fill)",
    },
    describe: (v) => {
      try {
        const { layers, label } = check(v);
        if (overview() === null) throw new Error(STILL_ASKING);
        const found = models();
        if (!found.length) throw new Error("This computer has no depth model that can make a picture 3D. Ask the creator to allow depth and 3D for this app in Bugalug, then try again.");
        return `Make "${image()?.name}" 3D: ${layers} depth layers, ${label} (on ${found[0].model}). The volume will open as a new image when it's done.`;
      } catch (e) {
        return e as Error;
      }
    },
    run: async (v) => {
      const { layers, thickness } = check(v);
      const model = models()[0];
      if (!model) throw new Error("This computer has no depth model that can make a picture 3D.");
      const base = (image()?.name ?? "image").replace(/\.[^.]*$/, "");
      await make({ kind: "image-volume", model: model.model, prompt: "", settings: { depth_layers: layers, thickness }, name: `${base} 3d` });
    },
  };
}
