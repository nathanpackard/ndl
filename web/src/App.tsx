import { AssistantPanel } from "@toolkits/ai-assistant";
import { api } from "@toolkits/app-server";
import { AppShell } from "@toolkits/app-shell";
import { useCallback, useEffect, useRef, useState } from "react";
import type { components } from "./api/schema";
import { SecondPicker, HelpDialog, OperationDialog, PropertiesDialog, RawDialog, ScriptDialog, SecondImageDialog, SeveralDialog, WindowDialog } from "./Dialogs";
import { otherImages, shapeWords, spatialAxes, working, type ImageEntry } from "./images";
import { cancel as cancelJob, finished, lookAt, readOverview, startMaking, takeResult } from "./making";
import { MediaStudio } from "./toolkits/media-studio";
import { depthImageAction, editPictureAction, make3dAction, makePictureAction } from "./mediaActions";
import { MediaDialog, type MediaOverview, type Wish } from "./MediaDialog";
import { MenuBar, type Item, type MenuSpec } from "./Menu";
import { ImagesPane, LogPane, ProcessPane } from "./Panes";
import { operations, type Others, type Step } from "./operations";
import type { Job } from "./toolkits/media-studio";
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
    return saved && saved.views?.length === 6 && saved.views.every((v) => ["slice", "projection", "plot", "histogram"].includes(v.kind) && v.angles) ? { ...saved, views: saved.views.map((v) => ({ ...v, image: undefined })) } : null;
  } catch {
    return null;
  }
}

type Pending =
  | { kind: "operation"; op: Operation; run: (values: Record<string, string>) => Promise<void>; second?: string }
  | { kind: "second"; op: Operation }
  | { kind: "several"; files: File[] }
  | { kind: "raw"; files: File[]; stack: boolean }
  | { kind: "media"; media: "image" | "image-edit" }
  | { kind: "window" | "properties" | "help" | "script" };

/** An image the page has fetched: the pixels, and how it is being looked at. */
interface Loaded {
  vol: Volume;
  buffer: ArrayBuffer;
  revision: number;
  color: boolean;
  win: [number, number];
  cursor: number[];
}

/** A job making an image from words, while it runs. */
interface Making {
  job: Job;
  wish: Wish;
}

/** Whether a window's axes exist in the image it shows. */
const fits = (v: ViewState, vol: Volume, color: boolean) => {
  const flat = vol.dim - (color ? 1 : 0) < 3;
  return v.h < vol.dim && v.v < vol.dim && v.d < vol.dim && !(flat && v.kind === "projection");
};

export function App() {
  const [info, setInfo] = useState<VolumeInfo | null>(null);                 // the current image
  const [images, setImages] = useState<ImageEntry[]>([]);                      // every open image
  const [current, setCurrent] = useState("");
  const [store, setStore] = useState<Record<string, Loaded>>({});              // the pixels of those a window shows
  const [scriptSecond, setScriptSecond] = useState("");                        // the script's second image
  const [overview, setOverview] = useState<MediaOverview | null | "off">(null);
  const [mediaWhy, setMediaWhy] = useState(""); // why this person may not make pictures here (the host's words), or "" when they may
  const [making, setMaking] = useState<Making | null>(null);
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
  const data = store[current];                                             // the current image's pixels, once fetched
  cursorNow.current = data?.cursor ?? [];
  const focusId = views.slice(0, LAYOUTS[layout][1]).find((v) => v.id === active)?.image ?? current; // brightness and contrast act on the image of the window in focus
  const focused = store[focusId];
  const setWinOf = (id: string, w: [number, number]) => setStore((old) => (old[id] ? { ...old, [id]: { ...old[id], win: w } } : old));
  /** Moving the crosshair in an image moves it in the other open images of the same shape of axes, so linked windows follow. */
  const setCursorOf = (id: string, c: number[]) =>
    setStore((old) =>
      Object.fromEntries(Object.entries(old).map(([k, l]) => [k, k === id ? { ...l, cursor: c } : l.cursor.length === c.length ? { ...l, cursor: c.map((x, i) => Math.min(x, l.vol.extent[i] - 1)) } : l])),
    );

  /** The list of images and the current one's facts; the pixels of what a window shows follow (below). */
  const show = useCallback(async () => {
    const [list, about] = await Promise.all([api.GET("/api/images"), api.GET("/api/volume")]);
    if (!list.data || !about.data) return setError("The images couldn't be loaded.");
    setInfo(about.data); // first: what can be done mustn't depend on a picture being drawn
    setImages(list.data.images);
    setCurrent(list.data.current);
    const open = new Set(list.data.images.map((i) => i.id));
    setScriptSecond((id) => (open.has(id) ? id : ""));
    setViews((old) => old.map((v) => (v.image && !open.has(v.image) ? { ...v, image: undefined } : v)));
    setStore((old) => Object.fromEntries(Object.entries(old).filter(([id]) => open.has(id))));
  }, []);

  const asking = useRef(new Set<string>());
  const mount = useCallback(async (entry: ImageEntry) => {
    const key = `${entry.id}:${entry.revision}`;
    if (asking.current.has(key)) return;
    asking.current.add(key);
    try {
      const bytes = await api.GET("/api/images/{id}/data", { params: { path: { id: entry.id } }, parseAs: "arrayBuffer" });
      if (!bytes.data) return setError("An image couldn't be loaded.");
      const buffer = bytes.data as unknown as ArrayBuffer;
      const vol = parseVolume(buffer);
      setStore((old) => {
        const before = old[entry.id];
        const cursor = before && before.cursor.length === vol.dim && before.cursor.every((x, k) => x < vol.extent[k]) ? before.cursor : vol.extent.map((n) => n >> 1);
        return { ...old, [entry.id]: { vol, buffer, revision: entry.revision, color: entry.color, cursor, win: entry.dtype === "uint8" ? [vol.min, vol.max] : autoWindow(vol) } };
      });
    } catch (e) {
      setError(`The viewer couldn't draw this: ${(e as Error).message}`);
    } finally {
      asking.current.delete(key);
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
    api.GET("/api/media-access").then(({ data }) => setMediaWhy(data && !data.allowed ? data.why : "")).catch(() => setMediaWhy(""));
    readOverview().then(setOverview); // the assistant needs the picture models before any dialog was opened
  }, []);

  useEffect(() => {
    fetch("/api/volume/folder").then((r) => r.json()).then((f) => { setFolder(!!f.available); if (f.available) listFolder(); }).catch(() => setFolder(false));
  }, [listFolder]);

  // (which image a window shows is for this visit: the ids belong to what is open now)
  useEffect(() => localStorage.setItem("ndl.layout", JSON.stringify({ layout, views: views.map((v) => ({ ...v, image: undefined })) })), [layout, views]);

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

  const upload = async (files: File[], stack: boolean, raw?: { shape: string; dtype: string; offset: string }) => {
    // each file is a new image; or, when the person said they are slices of one scan, they stack in the order of their names
    const sorted = [...files].sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
    for (const [i, file] of sorted.entries()) {
      const query = new URLSearchParams({ name: file.name, append: String(stack && i > 0) });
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
    if (files.length > 1) setDialog({ kind: "several", files });
    else startUpload(files, false);
  };
  const startUpload = (files: File[], stack: boolean) => {
    if (files.some((f) => f.name.toLowerCase().endsWith(".raw"))) setDialog({ kind: "raw", files, stack });
    else upload(files, stack);
  };

  /** Export: a copy out through the browser (its Save dialog, or the downloads folder where it has none). ndl keeps no record of it. */
  const saveAs = async (format: string) => {
    setError("");
    const reply = await fetch(`/api/volume/export?format=${format}`);
    if (!reply.ok) return setError(problem(await reply.json().catch(() => null)));
    const blob = await reply.blob();
    const name = `${(info?.name ?? "volume").replace(/\.[^.]*$/, "").replace(/[^\w.-]+/g, "_") || "volume"}.${format}`;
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
    const name = (info?.name ?? "volume").replace(/\.[^.]*$/, "");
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

  // the assistant's python action names its second image; when it can't be found, a small picker (not a window) asks
  const [picking, setPicking] = useState<{ title: string; why: string; options: { id: string; name: string }[]; done: (id: string | null) => void } | null>(null);
  const latest = useRef({ images, current });
  latest.current = { images, current };
  const others = useRef<Others>({
    list: () => otherImages(latest.current.images, latest.current.current),
    check: async (code) => {
      const reply = await fetch("/api/check-code", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ code }) }).catch(() => null);
      const found: string[] = reply?.ok ? ((await reply.json().catch(() => null))?.problems ?? []) : [];
      if (found.length) setError(`The program wasn't run; it has mistakes:\n${found.map((p) => `- ${p}`).join("\n")}`);  // the assistant is told on the next message, like any failure
      return found;
    },
    pick: (title, options, why) => new Promise<string>((resolve, reject) => setPicking({ title, why, options, done: (id) => (setPicking(null), id ? resolve(id) : reject(new Error("No second image was chosen, so nothing ran."))) })),
  }).current;

  const startMakingImage = async (wish: Wish) => {
    setError("");
    const job = await startMaking(wish);
    setMaking({ job, wish });
  };

  // What the assistant may propose: ndl's operations, plus the picture-making jobs (with the models read when the page opened, and again by the media menu)
  const currentImage = images.find((i) => i.id === current);
  const actions = [
    ...operations(run, info?.python, others),
    makePictureAction(startMakingImage, () => overview, () => mediaWhy),
    editPictureAction(startMakingImage, () => overview, () => mediaWhy, () => currentImage),
    make3dAction(startMakingImage, () => overview, () => mediaWhy, () => currentImage),
    depthImageAction(startMakingImage, () => overview, () => mediaWhy, () => currentImage),
  ];

  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || (e.target as HTMLElement).closest("input, textarea, select")) return;
      if (e.key === "o") (e.preventDefault(), picker.current?.click());
      else if (e.key === "z" && info?.undo) (e.preventDefault(), post("/api/volume/undo"));
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  });

  /** A function that compares two images first asks which image is the second one. */
  const ask = (op: Operation) => (op.reference ? setDialog({ kind: "second", op }) : setDialog({ kind: "operation", op, run: (values) => run({ op: "run", name: op.name, values }) }));
  const chooseSecond = (op: Operation, id: string) => setDialog({ kind: "operation", op, second: images.find((i) => i.id === id)?.name, run: (values) => run({ op: "run", name: op.name, values, second: id }) });
  const sphere: Operation = {
    name: "New noisy sphere",
    doc: "A test volume: a bright ball on a darker background, with noise.",
    note: "",
    reference: false,
    settings: [{ name: "size", default: "64", choices: [] }, { name: "noise", default: "40", choices: [] }],
  };

  /** Switch to, copy or close an image of the list. */
  const imageAct = (id: string, what: "current" | "duplicate" | "close") => change(() => fetch(`/api/images/${id}/${what}`, { method: "POST" }));
  const imageRename = (id: string, name: string) =>
    change(() => fetch(`/api/images/${id}/rename`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name }) }));

  // ---- making an image from words, on this computer's own models
  const openMedia = (kind: "image" | "image-edit") => {
    setOverview(null);
    setDialog({ kind: "media", media: kind });
    readOverview().then(setOverview); // what the host has, read each time
  };
  const stopMaking = async () => {
    if (!making) return;
    try {
      await cancelJob(making.job.id);
    } catch (e) {
      setError((e as Error).message);
    }
  };
  // while a job runs, look at it every second; a finished picture opens as a new image
  const jobId = making?.job.id;
  const jobState = making?.job.state;
  useEffect(() => {
    if (!jobId || !making || finished(making.job)) return;
    const timer = setInterval(async () => {
      try {
        const job = await lookAt(jobId);
        setMaking((now) => (now && now.job.id === jobId ? { ...now, job } : now));
      } catch (e) {
        setError((e as Error).message);
        setMaking(null);
      }
    }, 1000);
    return () => clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId, jobState]);
  useEffect(() => {
    if (!making || !finished(making.job)) return;
    const { job, wish } = making;
    setMaking(null);
    if (job.state !== "done") return setError(job.state === "cancelled" ? "Making the image was cancelled." : job.message || "The model couldn't make that image.");
    (async () => {
      try {
        const name = await takeResult(job, wish.prompt, wish.name);
        await show();
        setSaved(`Made ${name}: it is now the current image.`);
      } catch (e) {
        setError((e as Error).message);
      }
    })();
  }, [making, show]);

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
        { label: "New", items: [{ label: "Make an image from words…", run: () => openMedia("image"), disabled: !!making || !!mediaWhy, hint: mediaWhy }, { label: "Noisy sphere…", run: () => setDialog({ kind: "operation", op: sphere, run: (v) => run({ op: "sphere", size: Number(v.size ?? 64), noise: Number(v.noise ?? 40) }) }) }] },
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
        { label: "Duplicate this image", run: () => current && imageAct(current, "duplicate"), disabled: !info || busy },
        { label: "Edit this image with words…", run: () => openMedia("image-edit"), disabled: !info || busy || !!making || !!mediaWhy, hint: mediaWhy },
      ],
    },
    {
      title: "Image",
      items: [
        { label: "Properties…", run: () => setDialog({ kind: "properties" }), disabled: !info },
        { label: "Adjust", items: [
          { label: "Brightness and contrast…", run: () => setDialog({ kind: "window" }) },
          { label: "Auto", run: () => focused && setWinOf(focusId, autoWindow(focused.vol)) },
          { label: "Reset to the full range", run: () => focused && setWinOf(focusId, [focused.vol.min, focused.vol.max]) },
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

  /** What a window needs of the image it shows (the current one, unless it was given another). Null until that image has been fetched. */
  const sharedFor = (v: ViewState): Shared | null => {
    const id = v.image ?? current;
    const l = store[id];
    return l && { vol: l.vol, buffer: l.buffer, color: l.color, cursor: l.cursor, setCursor: (c) => setCursorOf(id, c), window: l.win, setWindow: (w) => setWinOf(id, w), tool, hover: setHover };
  };

  const shown = views.slice(0, LAYOUTS[layout][1]);
  const patch = (id: number) => (change: Partial<ViewState>) => setViews((vs) => vs.map((v) => (v.id === id ? { ...v, ...change } : v)));

  /** Closing a view hands its place to the next, and the layout shrinks by one. */
  const closeView = (id: number) => {
    if (shown.length === 1) return;
    setViews((vs) => [...vs.filter((v) => v.id !== id), ...vs.filter((v) => v.id === id)]);
    setLayout(["l1", "l1", "l2h", "l3", "l4", "l4"][shown.length - 1]);
  };

  // fetch the pixels of every image a window shows, when they are new or have changed
  useEffect(() => {
    const need = new Set(views.slice(0, LAYOUTS[layout][1]).map((v) => v.image ?? current));
    for (const entry of images) if (need.has(entry.id) && store[entry.id]?.revision !== entry.revision) mount(entry);
  }, [images, current, views, layout, store, mount]);

  // windows whose axes don't exist in the image they show start afresh for it (as they did when a file of another shape was opened)
  useEffect(() => {
    setViews((old) => {
      const now = store[current];
      let next = old;
      if (now && old.some((v) => !v.image && !fits(v, now.vol, now.color))) {
        const start = startingViews(now.vol.dim, now.color);
        next = old.map((v, i) => (v.image ? v : { ...start[i], image: undefined }));
      }
      next = next.map((v) => {
        const l = v.image ? store[v.image] : undefined;
        if (!v.image || !l || fits(v, l.vol, l.color)) return v;
        const [first] = startingViews(l.vol.dim, l.color);
        return { ...v, kind: "slice", h: first.h, v: first.v, d: first.d };
      });
      return next.every((v, i) => v === old[i]) ? old : next;
    });
  }, [store, current]);

  const onScreen = () =>
    info
      ? `A ${shapeWords({ shape: info.shape, color: info.color })}, NumPy shape ${info.shape.join("×")}, ${info.dtype}, values ${info.min} to ${info.max}, mean ${info.mean}. ` +
        `This is the current image, "${info.name}". ${images.length > 1 ? `Open images: ${images.map((i) => `"${i.name}" (${i.shape.join("×")} ${i.dtype}, ${spatialAxes(i) <= 2 ? "flat" : "volume"})`).join(", ")}. ` : ""}` +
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
          content: <AssistantPanel context={onScreen} actions={actions} suggestions={["What can you do?", "What am I looking at?", "Clean up the noise", "Write a script to find the edges"]} />,
        },
        {
          // the media-studio toolkit's own panel: video, putting clips together, the jobs, and what's kept (to play or delete)
          id: "media",
          label: "Media",
          icon: "🎬",
          content: mediaWhy ? <p className="muted pad">{mediaWhy}</p>
            : overview === "off" || overview?.models.length === 0 ? <p className="muted pad">There are no models for making media on this computer for this app.</p>
            : <MediaStudio />,
        },
        {
          id: "files",
          label: "Images",
          icon: "🖼️",
          content: <ImagesPane info={info} images={images} current={current} busy={busy} act={imageAct} rename={imageRename} post={post} />,
        },
        {
          id: "process",
          label: "Process",
          icon: "🧪",
          content: <ProcessPane groups={groups} info={info} run={(name, values) => run({ op: "run", name, values })} ask={ask} script={() => setDialog({ kind: "script" })} />,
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
          <button className="tool" title="Auto brightness and contrast" disabled={!focused} onClick={() => focused && setWinOf(focusId, autoWindow(focused.vol))}>A</button>
          <span className="sep" />
          <label className="inline">Layout <select value={layout} onChange={(e) => setLayout(e.target.value)}>{Object.entries(LAYOUTS).map(([id, [label]]) => <option key={id} value={id}>{label}</option>)}</select></label>
          <span className="grow" />
          {making && (
            <span className="making" role="status">
              {making.wish.kind === "image-edit" ? "Changing the image" : making.wish.kind === "image-volume" ? "Making a 3D relief" : making.wish.kind === "image-3d" ? "Making a 3D model (a first run loads a large model)" : making.wish.kind === "image-depth" ? "Making a depth image" : "Making an image"}: {working(making.job.state) ? `${making.job.state}${making.job.progress ? ` ${Math.round(making.job.progress * 100)}%` : ""}` : making.job.state}
              {making.job.message ? ` (${making.job.message})` : ""}{" "}
              <button className="link" onClick={stopMaking}>Cancel</button>
            </span>
          )}
          <span className="info">{busy ? "Working…" : info ? `${info.name}  ${info.shape.join("×")}  ${info.dtype}${images.length > 1 ? `  (${images.length} images open)` : ""}` : "Loading…"}</span>
        </div>
        {saved && <p className="alert" role="status">{saved} <button className="link" onClick={() => setSaved("")}>Dismiss</button></p>}
        {error && <p className="alert" role="alert">{error} <button className="link" onClick={() => setError("")}>Dismiss</button></p>}
        {info && !engine && <p className="alert">ndl's filters are off: they couldn't be built. They need a C++ compiler and Python's development headers.</p>}
        <div className={`workspace ${layout}`}>
          {shown.map((v) => { const shared = sharedFor(v); return shared ? <ViewWindow key={v.id} images={images} current={current} shared={shared} view={v} patch={patch(v.id)} active={active === v.id} focus={() => setActive(v.id)} close={() => closeView(v.id)} maximize={() => { setViews((vs) => [...vs.filter((x) => x.id === v.id), ...vs.filter((x) => x.id !== v.id)]); setLayout("l1"); }} /> : <p key={v.id} className="muted pad">Loading…</p>; })}
        </div>
        <footer className="status">
          <span className="readout">{hover || (info?.output ? "Done: see the log for what it printed." : "")}</span>
        </footer>
        {dialog?.kind === "operation" && <OperationDialog op={dialog.op} run={dialog.run} second={dialog.second} close={() => setDialog(null)} />}
        {dialog?.kind === "second" && <SecondImageDialog op={dialog.op.name} images={images} current={current} close={() => setDialog(null)} go={(id) => chooseSecond(dialog.op, id)} />}
        {dialog?.kind === "several" && <SeveralDialog names={dialog.files.map((f) => f.name)} close={() => setDialog(null)} go={(stack) => { const files = dialog.files; setDialog(null); startUpload(files, stack); }} />}
        {dialog?.kind === "raw" && <RawDialog names={dialog.files.map((f) => f.name)} close={() => setDialog(null)} go={(r) => { const { files, stack } = dialog; setDialog(null); upload(files, stack, r); }} />}
        {dialog?.kind === "media" && <MediaDialog kind={dialog.media} overview={overview} image={images.find((i) => i.id === current)} start={startMakingImage} close={() => setDialog(null)} />}
        {dialog?.kind === "window" && focused && <WindowDialog vol={focused.vol} window={focused.win} set={(w) => setWinOf(focusId, w)} auto={() => setWinOf(focusId, autoWindow(focused.vol))} close={() => setDialog(null)} />}
        {dialog?.kind === "properties" && info && data && <PropertiesDialog info={info} vol={data.vol} color={color} close={() => setDialog(null)} />}
        {picking && <SecondPicker {...picking} />}
        {dialog?.kind === "help" && <HelpDialog options={options} close={() => setDialog(null)} />}
        {dialog?.kind === "script" && <ScriptDialog code={code} setCode={setCode} busy={busy} python={python} others={otherImages(images, current)} second={scriptSecond} setSecond={setScriptSecond} close={() => setDialog(null)} run={() => run({ op: "python", title: "my script", code, second: scriptSecond || null })} />}
      </div>
    </AppShell>
  );
}
