import { AssistantPanel } from "@toolkits/ai-assistant";
import { AppShell } from "@toolkits/app-shell";
import { useEffect, useRef } from "react";

interface Viewer {
  cursor: number[];
  destroy: () => void;
}

// from the plain scripts in index.html
declare const NDLViewer: { create: (container: HTMLElement, volume: ArrayBuffer) => Viewer };
declare const ndlSample: () => ArrayBuffer;

export function App() {
  const box = useRef<HTMLDivElement>(null);
  const viewer = useRef<Viewer | null>(null);

  useEffect(() => {
    const made = NDLViewer.create(box.current!, ndlSample());
    viewer.current = made;
    return () => made.destroy();
  }, []);

  const onScreen = () =>
    "A sample 3D volume of 96×80×64 voxels: a soft-edged ball with a smaller, brighter ball off-centre. " +
    `The slices are at position (${viewer.current?.cursor.join(", ")}).`;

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
          content: <AssistantPanel context={onScreen} suggestions={["What am I looking at?", "How would I blur this with ndl?"]} />,
        },
      ]}
    >
      <p>A sample 3D volume, shown with ndl's viewer. Click or drag in a slice to move through it.</p>
      <div className="viewer" ref={box} />
    </AppShell>
  );
}
