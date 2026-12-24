import { AssistantPanel } from "@toolkits/ai-assistant";
import { api } from "@toolkits/app-server";
import { AppShell } from "@toolkits/app-shell";
import { useCallback, useEffect, useRef, useState } from "react";
import type { components } from "./api/schema";
import { HelpDialog, OperationDialog, PropertiesDialog, RawDialog, ScriptDialog, WindowDialog } from "./Dialogs";
import { MenuBar, type Item, type MenuSpec } from "./Menu";
import { FilesPane, LogPane, ProcessPane } from "./Panes";
import { operations, type Step } from "./operations";
import { startingViews, ViewWindow, type Shared, type Tool, type ViewState } from "./Views";
import { autoWindow, LUTS, parseVolume, type Volume } from "./volume";

type VolumeInfo = components["schemas"]["VolumeInfo"];
type Options = components["schemas"]["Options"];
type Group = components["schemas"]["OperationGroup"];
type Operation = Group["operations"][number];

const problem = (error: unknown) => {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  return typeof detail === "string" ? detail : "That didn't work; try again.";
};

const LAYOUTS: Record<string, [string, number]> = {
  l1: ["One view", 1],
  l2h: ["Two side by side", 2],
  l2v: ["Two stacked", 2],
  l3: ["Three (one large)", 3],
  l4: ["Four (2 × 2)", 4],
  l6: ["Six (3 × 2)", 6],
};
const SAVE_AS = ["npy", "nrrd", "raw", "png", "bmp", "mp4"];
const DRAFT = "# volume is the image on screen\nresult = ndl.gaussian_blur(volume, 1)\n";

interface Saved {
  layout: string;
  views: ViewState[];
}

/** The layout last used, kept in this browser. */
function remembered(): Saved | null {
  try {
    const saved = JSON.parse(localStorage.getItem("ndl.layout") ?? "null") as Saved | null;
    // an earlier version's views (no projection, other kinds) are started afresh
    return saved && saved.views?.length === 6 && saved.views.every((v) => ["slice", "projection", "plot", "histogram"].includes(v.kind) && v.angles) ? saved : null;
  } catch {
    return null;
  }
}

type Pending =
  | { kind: "operation"; op: Operation; run: (values: Record<string, string>) => Promise<void> }
  | { kind: "raw"; files: File[] }
  | { kind: "window" | "properties" | "help" | "script" };

export function App() {
  const [info, setInfo] = useState<VolumeInfo | null>(null);
  const [data, setData] = useState<{ vol: Volume; buffer: ArrayBuffer } | null>(null);
  const [cursor, setCursor] = useState<number[]>([]);
  const [win, setWin] = useState<[number, number]>([0, 255]);
  const [layout, setLayout] = useState(remembered()?.layout ?? "l6");
  const [views, setViews] = useState<ViewState[]>(remembered()?.views ?? startingViews(3));
  const [active, setActive] = useState(1);
  const [tool, setTool] = useState<Tool>("pointer");
  const [hover, setHover] = useState("");
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");              // the last file saved into the app's folder
  const [files, setFiles] = useState<string[]>([]);  // what is in that folder (to open)
  const [folder, setFolder] = useState(false);         // whether the owner gave this app a folder to save into
  const [busy, setBusy] = useState(false);
  const [options, setOptions] = useState<Options | null>(null);
  const [groups, setGroups] = useState<Group[]>([]);
  const [dialog, setDialog] = useState<Pending | null>(null);
  const [code, setCode] = useState(DRAFT);
  const [dropping, setDropping] = useState(false);
  const picker = useRef<HTMLInputElement>(null);
  const cursorNow = useRef<number[]>([]);
  cursorNow.current = cursor;

  const show = useCallback(async () => {
    const about = await api.GET("/api/volume");
    const bytes = await api.GET("/api/volume/data", { parseAs: "arrayBuffer" });
    if (!about.data || !bytes.data) return setError("The volume couldn't be loaded.");
    setInfo(about.data); // first: what can be done mustn't depend on the picture being drawn
    try {
      const buffer = bytes.data as unknown as ArrayBuffer;
      const vol = parseVolume(buffer);
      setData({ vol, buffer });
      setCursor((old) => (old.length === vol.dim && old.every((x, k) => x < vol.extent[k]) ? old : vol.extent.map((n) => n >> 1)));
      setWin(about.data.dtype === "uint8" ? [vol.min, vol.max] : autoWindow(vol));
      setViews((old) => {
        const flat = vol.dim - (about.data.color ? 1 : 0) < 3;
        const fits = old.length === 6 && old.every((v) => v.h < vol.dim && v.v < vol.dim && v.d < vol.dim && !(flat && v.kind === "projection"));
        return fits ? old : startingViews(vol.dim, about.data.color);
      });
    } catch (e) {
      setError(`The viewer couldn't draw this: ${(e as Error).message}`);
    }
  }, []);

  useEffect(() => {
    show();
    api.GET("/api/volume/options").then(({ data }) => data && setOptions(data));
    api.GET("/api/volume/operations").then(({ data }) => data && setGroups(data));
  }, [show]);

  const listFolder = useCallback(() => {
    fetch("/api/volume/folder/files").then((r) => r.json()).then((f) => setFiles(f.names ?? [])).catch(() => setFiles([]));
  }, []);

  useEffect(() => {
    fetch("/api/volume/folder").then((r) => r.json()).then((f) => { setFolder(!!f.available); if (f.available) listFolder(); }).catch(() => setFolder(false));
  }, [listFolder]);

  useEffect(() => localStorage.setItem("ndl.layout", JSON.stringify({ layout, views })), [layout, views]);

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

  const change = useCallback(
    async (send: () => Promise<Response>) => {
      setBusy(true);
      setError("");
      try {
        const reply = await send();
        if (!reply.ok) return setError(problem(await reply.json().catch(() => null)));
        await show();
      } finally {
        setBusy(false);
      }
    },
    [show],
  );

  const post = (path: string) => change(() => fetch(path, { method: "POST" }));

  const upload = async (files: File[], raw?: { shape: string; dtype: string; offset: string }) => {
    // slices of one scan arrive together: stacked in the order of their names
    const sorted = [...files].sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
    for (const [i, file] of sorted.entries()) {
      const query = new URLSearchParams({ name: file.name, append: String(i > 0) });
      if (raw && file.name.toLowerCase().endsWith(".raw")) {
        query.set("shape", raw.shape);
        query.set("dtype", raw.dtype);
        query.set("offset", raw.offset || "0");
      }
      await change(() => fetch(`/api/volume/load?${query}`, { method: "POST", body: file }));
    }
  };

  const open = (files: File[]) => {
    if (!files.length) return;
    if (files.some((f) => f.name.toLowerCase().endsWith(".raw"))) setDialog({ kind: "raw", files });
    else upload(files);
  };

  /** Export: a copy out through the browser (its Save dialog, or the downloads folder where it has none). ndl keeps no record of it. */
  const saveAs = async (format: string) => {
    setError("");
    const reply = await fetch(`/api/volume/export?format=${format}`);
    if (!reply.ok) return setError(problem(await reply.json().catch(() => null)));
    const blob = await reply.blob();
    const name = `${(info?.history[0] ?? "volume").replace(/^opened /, "").replace(/\.[^.]*$/, "").replace(/[^\w.-]+/g, "_") || "volume"}.${format}`;
    const picker = (window as unknown as { showSaveFilePicker?: (o: unknown) => Promise<{ createWritable: () => Promise<{ write: (b: Blob) => Promise<void>; close: () => Promise<void> }> }> }).showSaveFilePicker;
    if (picker) {
      try {
        const file = await picker({ suggestedName: name, types: [{ description: format, accept: { "application/octet-stream": [`.${format}`] } }] });
        const out = await file.createWritable();
        await out.write(blob);
        return out.close();
      } catch (e) {
        if ((e as Error).name === "AbortError") return;
      }
    }
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = name;
    a.click();
    URL.revokeObjectURL(a.href);
  };

  /** Save into the folder the owner gave this app (kept by Bugalug, never replacing a file), instead of a download. */
  const saveToFolder = async (format: string) => {
    setError("");
    setSaved("");
    const name = (info?.history[0] ?? "volume").replace(/^opened /, "").replace(/\.[^.]*$/, "");
    const reply = await fetch(`/api/volume/save?format=${format}&name=${encodeURIComponent(name)}`, { method: "POST" });
    const body = await reply.json().catch(() => null);
    if (!reply.ok) return setError(problem(body));
    setSaved(`Saved ${body.name} in your folder.`);
    listFolder();
  };

  /** Open one of the files in that folder, as if it had been picked from this computer. */
  const openFromFolder = async (name: string) => {
    setError("");
    setSaved("");
    setBusy(true);
    try {
      const reply = await fetch(`/api/volume/folder/open?name=${encodeURIComponent(name)}`, { method: "POST" });
      if (!reply.ok) return setError(problem(await reply.json().catch(() => null)));
      await show();
    } finally {
      setBusy(false);
    }
  };

  const draft = useCallback((title: string, program: string) => {
    setCode(`# ${title}\n${program}`);
    setDialog({ kind: "script" });
  }, []);
  const actions = operations(run, info?.python, draft);

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || (e.target as HTMLElement).closest("input, textarea, select")) return;
      if (e.key === "o") (e.preventDefault(), picker.current?.click());
      else if (e.key === "z" && info?.undo) (e.preventDefault(), post("/api/volume/undo"));
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });

  const ask = (op: Operation) => setDialog({ kind: "operation", op, run: (values) => run({ op: "run", name: op.name, values }) });
  const sphere: Operation = {
    name: "New noisy sphere",
    doc: "A test volume: a bright ball on a darker background, with noise.",
    note: "",
    reference: false,
    settings: [{ name: "size", default: "64", choices: [] }, { name: "noise", default: "40", choices: [] }],
  };

  const color = !!info?.color;
  const python = !!info?.python;
  const engine = !!info?.engine;
  const submenus = (titles: string[]): Item[] =>
    groups.filter((g) => titles.includes(g.title)).map((g) => ({ label: g.title, items: g.operations.map((o) => ({ label: `${o.name}…`, run: () => ask(o), disabled: !python || busy })) }));

  const menus: MenuSpec[] = [
    {
      title: "File",
      items: [
        folder
          ? { label: "Open", items: [{ label: "From this computer…", shortcut: "Ctrl+O", run: () => picker.current?.click() }, { rule: true },
              ...(files.length ? files.slice(-30).reverse().map((n) => ({ label: `${n} (my folder)`, run: () => openFromFolder(n), disabled: busy })) : [{ label: "(nothing saved in my folder yet)", run: () => undefined, disabled: true }])] }
          : { label: "Open…", shortcut: "Ctrl+O", run: () => picker.current?.click() },
        { label: "New", items: [{ label: "Noisy sphere…", run: () => setDialog({ kind: "operation", op: sphere, run: (v) => run({ op: "sphere", size: Number(v.size ?? 64), noise: Number(v.noise ?? 40) }) }) }] },
        { rule: true },
        ...(folder ? [{ label: "Save", items: SAVE_AS.map((f) => ({ label: `.${f}`, run: () => saveToFolder(f), disabled: !info || busy })) }] : []),
        { label: "Export", items: SAVE_AS.map((f) => ({ label: `.${f}`, run: () => saveAs(f), disabled: !info || busy })) },
      ],
    },
    {
      title: "Edit",
      items: [
        { label: "Undo", shortcut: "Ctrl+Z", run: () => post("/api/volume/undo"), disabled: !info?.undo || busy },
        { rule: true },
        { label: "Keep as second image", run: () => post("/api/volume/reference"), disabled: !info || busy },
      ],
    },
    {
      title: "Image",
      items: [
        { label: "Properties…", run: () => setDialog({ kind: "properties" }), disabled: !info },
        { label: "Adjust", items: [
          { label: "Brightness and contrast…", run: () => setDialog({ kind: "window" }) },
          { label: "Auto", run: () => data && setWin(autoWindow(data.vol)) },
          { label: "Reset to the full range", run: () => data && setWin([data.vol.min, data.vol.max]) },
        ] },
        { label: "Lookup table", items: LUTS.map((l) => ({ label: l, run: () => setViews((vs) => vs.map((v) => ({ ...v, lut: l }))), disabled: color })) },
        { rule: true },
        ...submenus(["Resample and transform"]),
      ],
    },
    { title: "Process", items: [...submenus(["Filter", "Shapes and segmentation", "Frequency", "CT projection", "Motion and keypoints"]), { rule: true }, { label: "Python script…", run: () => setDialog({ kind: "script" }), disabled: !python }] },
    { title: "Analyze", items: [...submenus(["Measure", "Visualize"])] },
    {
      title: "Window",
      items: [
        ...Object.entries(LAYOUTS).map(([id, [label]]) => ({ label, checked: layout === id, run: () => setLayout(id) })),
        { rule: true },
        { label: "Reset the views", run: () => data && setViews(startingViews(data.vol.dim, color)) },
      ],
    },
    { title: "Help", items: [{ label: "What can I do here?", run: () => setDialog({ kind: "help" }) }] },
  ];

  const shared: Shared | null = data && {
    vol: data.vol,
    buffer: data.buffer,
    color,
    cursor,
    setCursor,
    window: win,
    setWindow: setWin,
    tool,
    hover: setHover,
  };

  const shown = views.slice(0, LAYOUTS[layout][1]);
  const patch = (id: number) => (change: Partial<ViewState>) => setViews((vs) => vs.map((v) => (v.id === id ? { ...v, ...change } : v)));

  /** Closing a view hands its place to the next, and the layout shrinks by one. */
  const closeView = (id: number) => {
    if (shown.length === 1) return;
    setViews((vs) => [...vs.filter((v) => v.id !== id), ...vs.filter((v) => v.id === id)]);
    setLayout(["l1", "l1", "l2h", "l3", "l4", "l4"][shown.length - 1]);
  };

  const onScreen = () =>
    info
      ? `A ${info.shape.length}D volume, NumPy shape ${info.shape.join("×")}, ${info.dtype}, values ${info.min} to ${info.max}, mean ${info.mean}. ` +
        (info.reference ? `A second image (\`reference\`) of shape ${info.reference.join("×")} is kept. ` : "") +
        `Made by, in order: ${info.history.join("; ")}. The crosshair is at viewer position (${cursorNow.current.join(", ")}) (axis 0 is NumPy's last axis).` +
        (info.output ? `\nThe last Python run printed:\n${info.output}` : "") +
        (error ? `\nThe last operation failed: ${error}` : "") +
        (engine ? "" : " ndl's filters aren't available on this computer.")
      : "The volume hasn't loaded.";

  const toolButton = (id: Tool, label: string, title: string) => (
    <button className={`tool${tool === id ? " on" : ""}`} aria-pressed={tool === id} title={title} onClick={() => setTool(id)}>{label}</button>
  );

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
          content: <AssistantPanel context={onScreen} actions={actions} suggestions={["What can you do?", "What am I looking at?", "Clean up the noise", "Draft a script to find the edges"]} />,
        },
        {
          id: "files",
          label: "Files",
          icon: "📂",
          content: <FilesPane info={info} busy={busy} post={post} />,
        },
        {
          id: "process",
          label: "Process",
          icon: "🧪",
          content: <ProcessPane groups={groups} info={info} run={(name, values) => run({ op: "run", name, values })} script={() => setDialog({ kind: "script" })} />,
        },
        { id: "log", label: "Log", icon: "📜", badge: error ? "!" : 0, content: <LogPane info={info} error={error} /> },
      ]}
    >
      <div
        className={`editor${dropping ? " dropping" : ""}`}
        onDragOver={(e) => { e.preventDefault(); setDropping(true); }}
        onDragLeave={() => setDropping(false)}
        onDrop={(e) => { e.preventDefault(); setDropping(false); open([...e.dataTransfer.files]); }}
      >
        <input ref={picker} type="file" hidden multiple accept=".png,.jpg,.jpeg,.bmp,.nrrd,.dcm,.npy,.raw,.mp4,.mov,.mkv,.webm,.avi,.gif,*/*" onChange={(e) => { open([...(e.target.files ?? [])]); e.target.value = ""; }} />
        <MenuBar menus={menus} />
        <div className="toolbar" role="toolbar">
          <button className="tool" title="Open a file (Ctrl+O)" onClick={() => picker.current?.click()}>📂</button>
          <button className="tool" title="Undo (Ctrl+Z)" disabled={!info?.undo || busy} onClick={() => post("/api/volume/undo")}>↶</button>
          <span className="sep" />
          {toolButton("pointer", "✛", "Pointer: click or drag to move the crosshair")}
          {toolButton("zoom", "🔍", "Zoom: click to zoom in, right-click or Alt-click to zoom out")}
          {toolButton("hand", "✋", "Hand: drag to pan a zoomed picture")}
          <span className="sep" />
          <button className="tool" title="Brightness and contrast" onClick={() => setDialog({ kind: "window" })}>◐</button>
          <button className="tool" title="Auto brightness and contrast" disabled={!data} onClick={() => data && setWin(autoWindow(data.vol))}>A</button>
          <span className="sep" />
          <label className="inline">Layout <select value={layout} onChange={(e) => setLayout(e.target.value)}>{Object.entries(LAYOUTS).map(([id, [label]]) => <option key={id} value={id}>{label}</option>)}</select></label>
          <span className="grow" />
          <span className="info">{busy ? "Working…" : info ? `${info.shape.join("×")}  ${info.dtype}${info.reference ? "  (+ second image)" : ""}` : "Loading…"}</span>
        </div>
        {saved && <p className="alert" role="status">{saved} <button className="link" onClick={() => setSaved("")}>Dismiss</button></p>}
        {error && <p className="alert" role="alert">{error} <button className="link" onClick={() => setError("")}>Dismiss</button></p>}
        {info && !engine && <p className="alert">ndl's filters are off: they couldn't be built. They need a C++ compiler and Python's development headers.</p>}
        <div className={`workspace ${layout}`}>
          {shared && shown.map((v) => <ViewWindow key={v.id} shared={shared} view={v} patch={patch(v.id)} active={active === v.id} focus={() => setActive(v.id)} close={() => closeView(v.id)} maximize={() => { setViews((vs) => [...vs.filter((x) => x.id === v.id), ...vs.filter((x) => x.id !== v.id)]); setLayout("l1"); }} />)}
          {!shared && <p className="muted pad">Loading…</p>}
        </div>
        <footer className="status">
          <span className="readout">{hover || (info?.output ? "Done: see the log for what it printed." : "")}</span>
        </footer>
        {dialog?.kind === "operation" && info && <OperationDialog op={dialog.op} info={info} run={dialog.run} close={() => setDialog(null)} />}
        {dialog?.kind === "raw" && <RawDialog names={dialog.files.map((f) => f.name)} close={() => setDialog(null)} go={(r) => { const files = dialog.files; setDialog(null); upload(files, r); }} />}
        {dialog?.kind === "window" && data && <WindowDialog vol={data.vol} window={win} set={setWin} auto={() => setWin(autoWindow(data.vol))} close={() => setDialog(null)} />}
        {dialog?.kind === "properties" && info && data && <PropertiesDialog info={info} vol={data.vol} color={color} close={() => setDialog(null)} />}
        {dialog?.kind === "help" && <HelpDialog options={options} close={() => setDialog(null)} />}
        {dialog?.kind === "script" && <ScriptDialog code={code} setCode={setCode} busy={busy} python={python} close={() => setDialog(null)} run={() => run({ op: "python", title: "my script", code })} />}
      </div>
    </AppShell>
  );
}
