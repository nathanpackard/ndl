// Making an image from words, or changing one with words: the model, the words, and nothing else. The job itself (progress, Cancel, the result
// opening as a new image) is the app's, shown beside the other work in progress.
import { useState } from "react";
import { Dialog } from "./Menu";
import { editProblem, modelsFor, type ImageEntry, type MediaModel } from "./images";

export interface MediaOverview {
  models: MediaModel[];
  can: string[];
}

/** `settings` are the model's own numbers (a volume's layers); `name` is what the finished image is called, when the words don't make a name. */
export type Wish = { kind: "image" | "image-edit" | "image-volume" | "image-3d" | "image-depth"; model: string; prompt: string; settings?: Record<string, number>; name?: string };

/** `overview` is what the host said (null while it is being read, "off" when there is no media service here). */
export function MediaDialog({ kind, overview, image, start, close }: { kind: "image" | "image-edit"; overview: MediaOverview | null | "off"; image: ImageEntry | undefined; start: (w: Wish) => Promise<void>; close: () => void }) {
  const editing = kind === "image-edit";
  const models = overview && overview !== "off" ? modelsFor(overview.models, kind) : [];
  const [chosen, setChosen] = useState("");
  const [prompt, setPrompt] = useState("");
  const [problem, setProblem] = useState("");
  const [sending, setSending] = useState(false);
  const model = models.find((m) => m.model === chosen) ?? models[0];
  const cannot = editing ? editProblem(image) : null;
  const blocked =
    overview === null ? "Asking this computer which models it has…"
    : overview === "off" ? "There is no media service here, so images can't be made from words on this computer."
    : !models.length ? (editing ? "There are no image-editing models on this computer." : "There are no image models on this computer.")
    : editing && !overview.can.includes("upload") ? "This app isn't allowed to send a picture to a model."
    : cannot;
  const ready = !blocked && !!model && (!model.prompt_needed || !!prompt.trim()) && !sending;
  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!ready || !model) return;
    setProblem("");
    setSending(true);
    try {
      await start({ kind, model: model.model, prompt });
      close();
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setSending(false);
    }
  };
  return (
    <Dialog title={editing ? "Edit this image with words" : "Make an image from words"} onClose={close}>
      <form className="form" onSubmit={submit}>
        {editing && image && !cannot && <p className="muted">Changes “{image.name}” into a new image; the original stays as it is.</p>}
        {blocked && <p className="error" role="alert">{blocked}</p>}
        {!blocked && model && (
          <>
            <label>
              <span>model</span>
              <select value={model.model} onChange={(e) => setChosen(e.target.value)}>
                {models.map((m) => <option key={m.model}>{m.model}</option>)}
              </select>
            </label>
            <label>
              <span>{editing ? "what to change" : "what to make"}</span>
              <textarea autoFocus rows={4} maxLength={model.prompt_max} value={prompt} placeholder={editing ? "make the sky stormy" : "a lighthouse on a cliff at dusk"} onChange={(e) => setPrompt(e.target.value)} />
            </label>
            <p className="muted">It is made on this computer, by the model chosen. It can take a while; you can go on working, and Cancel it from the bar at the top.</p>
          </>
        )}
        {problem && <p className="error" role="alert">{problem}</p>}
        <div className="buttons">
          <button type="button" className="btn" onClick={close}>{blocked ? "Close" : "Cancel"}</button>
          {!blocked && <button className="btn accent" disabled={!ready}>Make</button>}
        </div>
      </form>
    </Dialog>
  );
}
