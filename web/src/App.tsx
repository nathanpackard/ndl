import { AssistantPanel } from "@toolkits/ai-assistant";
import { api } from "@toolkits/app-server";
import { AppShell } from "@toolkits/app-shell";
import { useCallback, useEffect, useRef, useState } from "react";
import type { components } from "./api/schema";
import { operations, type Step } from "./operations";

interface Viewer {
  cursor: number[];
  destroy: () => void;
}

// from the plain script in index.html
declare const NDLViewer: { create: (container: HTMLElement, volume: ArrayBuffer) => Viewer };

type VolumeInfo = components["schemas"]["VolumeInfo"];

const problem = (error: unknown) => {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  return typeof detail === "string" ? detail : "That didn't work; try again.";
};

export function App() {
  const box = useRef<HTMLDivElement>(null);
  const viewer = useRef<Viewer | null>(null);
  const [info, setInfo] = useState<VolumeInfo | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const show = useCallback(async () => {
    const about = await api.GET("/api/volume");
    const data = await api.GET("/api/volume/data", { parseAs: "arrayBuffer" });
    if (!about.data || !data.data || !box.current) return setError("The volume couldn't be loaded.");
    setInfo(about.data); // first: what can be done mustn't depend on the picture being drawn
    viewer.current?.destroy();
    viewer.current = null;
    box.current.replaceChildren();
    try {
      viewer.current = NDLViewer.create(box.current, data.data as unknown as ArrayBuffer);
    } catch (e) {
      setError(`The viewer couldn't draw this: ${(e as Error).message}`);
    }
  }, []);

  useEffect(() => {
    show();
  }, [show]);

  const run = useCallback(
    async (step: Step) => {
      setBusy(true);
      setError("");
      try {
        const { error } = await api.POST("/api/volume/step", { body: step });
        if (error) {
          setError(problem(error));
          throw new Error(problem(error));
        }
        await show();
      } finally {
        setBusy(false);
      }
    },
    [show],
  );

  const actions = operations(run, info?.python);
  const button = (name: string, label: string, needsEngine = true) => (
    <button
      className="btn"
      disabled={busy || (needsEngine && !info?.engine)}
      onClick={() => actions.find((a) => a.name === name)!.run({})?.catch(() => {})}
    >
      {label}
    </button>
  );

  const onScreen = () =>
    info
      ? `A ${info.shape.length}D volume, NumPy shape ${info.shape.join("×")}, 8-bit, values ${info.min} to ${info.max}, mean ${info.mean}. ` +
        `Made by, in order: ${info.history.join("; ")}. The slices are at position (${viewer.current?.cursor.join(", ")}).` +
        (info.output ? `\nThe last Python run printed:\n${info.output}` : "") +
        (error ? `\nThe last operation failed: ${error}` : "") +
        (info.engine ? "" : " ndl's filters aren't available on this computer.")
      : "The volume hasn't loaded.";

  return (
    <AppShell
      brand="ndl"
      wide
      dockInitial="assistant"
      panes={[
        {
          id: "assistant",
          label: "Assistant",
          icon: "🤖",
          content: (
            <AssistantPanel
              context={onScreen}
              actions={actions}
              suggestions={["What am I looking at?", "Clean up the noise", "Make a 4D cube"]}
            />
          ),
        },
      ]}
    >
      <div className="row">
        {button("sphere", "New noisy sphere", false)}
        {button("gaussian_blur", "Blur")}
        {button("median_filter", "Median filter")}
        {button("threshold", "Threshold")}
      </div>
      {error && <p role="alert">{error}</p>}
      {info && !info.engine && <p>ndl's filters are off: they couldn't be built. They need a C++ compiler and Python's development headers.</p>}
      <p className="muted">{busy ? "Working…" : info?.history.join(" → ")}</p>
      {info?.output && <pre className="muted">{info.output}</pre>}
      <div className="viewer" ref={box} />
    </AppShell>
  );
}
