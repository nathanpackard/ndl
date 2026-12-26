// What the in-app assistant may propose about making pictures: the same media-studio jobs the New ▸ "Make an image from words…"
// menu asks for, so "load a new picture of a generated dog" works from the assistant's chat too. The person approves first (an Apply card).
import type { Action } from "@toolkits/ai-assistant/actions";
import type { MediaOverview, Wish } from "./MediaDialog";
import { editProblem } from "./images";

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