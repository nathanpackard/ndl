// The view windows: each shows the volume you're editing in its own way, and any number can be open at once.
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { format, LUTS, slicePixels, valueAt, type Volume } from "./volume";

export type Kind = "slice" | "plot" | "histogram" | "matrix";
export type Tool = "pointer" | "zoom" | "hand";

export interface ViewState {
  id: number;
  kind: Kind;
  /** the axes across and down (ndl's numbering: 0 is NumPy's last axis) */
  h: number;
  v: number;
  /** 0 fits the window */
  zoom: number;
  lut: string;
  linked: boolean;
  log: boolean;
}

export interface Shared {
  vol: Volume;
  buffer: ArrayBuffer;
  /** the last axis holds red, green and blue */
  color: boolean;
  cursor: number[];
  setCursor: (c: number[]) => void;
  window: [number, number];
  setWindow: (w: [number, number]) => void;
  tool: Tool;
  hover: (text: string) => void;
}

export const KINDS: Record<Kind, string> = { slice: "Image", plot: "Plot", histogram: "Histogram", matrix: "Matrix and 3D" };
export const ZOOMS = [0, 0.25, 0.5, 1, 2, 3, 4, 6, 8, 12, 16, 24, 32];
const AXES = ["x", "y", "z", "t", "u", "w"];

export const axisName = (vol: Volume, k: number, color: boolean) => (color && k === 0 ? "color" : (AXES[k - (color ? 1 : 0)] ?? `axis ${k}`)) + `[${k}]`;

/** The views a volume starts with: the ways of cutting it in two, then its histogram. */
export function startingViews(dim: number): ViewState[] {
  const slice = (id: number, h: number, v: number): ViewState => ({ id, kind: "slice", h, v, zoom: 0, lut: "Grays", linked: true, log: false });
  const cuts = dim >= 3 ? [[0, 1], [0, 2], [1, 2]] : [[0, 1], [0, 1], [0, 1]];
  return [...cuts.map(([h, v], i) => slice(i + 1, h, v)), { ...slice(4, 0, 1), kind: "histogram" }];
}

/** The axes a picture can be made from: a color axis can't be one of them for true color, but may be. */
export function otherAxes(vol: Volume, view: ViewState, color: boolean): number[] {
  return [...Array(vol.dim).keys()].filter((k) => k !== view.h && k !== view.v && !(color && k === 0));
}

interface Props {
  shared: Shared;
  view: ViewState;
  cursor: number[];
  setCursor: (c: number[]) => void;
  patch: (change: Partial<ViewState>) => void;
}

function useSize(ref: React.RefObject<HTMLElement | null>): [number, number] {
  const [size, setSize] = useState<[number, number]>([300, 300]);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const look = () => setSize([el.clientWidth, el.clientHeight]);
    look();
    const watch = new ResizeObserver(look);
    watch.observe(el);
    return () => watch.disconnect();
  }, [ref]);
  return size;
}

function SliceView({ shared, view, cursor, setCursor, patch }: Props) {
  const { vol, color } = shared;
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [width, height] = useSize(box);
  const w = vol.extent[view.h];
  const n = vol.extent[view.v];
  const scale = view.zoom || Math.max(0.05, Math.min((width - 4) / w, (height - 4) / n));
  const colorAxis = color ? 0 : -1;

  useEffect(() => {
    const c = canvas.current;
    if (!c) return;
    c.width = w;
    c.height = n;
    c.getContext("2d")!.putImageData(slicePixels(vol, view.h, view.v, cursor, shared.window, view.lut, colorAxis), 0, 0);
  }, [vol, view.h, view.v, cursor, shared.window, view.lut, colorAxis, w, n]);

  // the wheel steps through the first axis the picture doesn't show
  const scrollAxis = otherAxes(vol, view, color)[0] ?? -1;
  const latest = useRef({ cursor, setCursor, scrollAxis, vol });
  latest.current = { cursor, setCursor, scrollAxis, vol };
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const wheel = (e: WheelEvent) => {
      const { cursor, setCursor, scrollAxis, vol } = latest.current;
      if (scrollAxis < 0) return;
      e.preventDefault();
      const next = cursor.slice();
      next[scrollAxis] = Math.max(0, Math.min(vol.extent[scrollAxis] - 1, cursor[scrollAxis] + (e.deltaY > 0 ? 1 : -1)));
      setCursor(next);
    };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  }, []);

  const where = (e: { clientX: number; clientY: number }) => {
    const r = canvas.current!.getBoundingClientRect();
    return [Math.max(0, Math.min(w - 1, Math.floor((e.clientX - r.left) / scale))), Math.max(0, Math.min(n - 1, Math.floor((e.clientY - r.top) / scale)))];
  };
  const move = (e: { clientX: number; clientY: number }) => {
    const [i, j] = where(e);
    const next = cursor.slice();
    next[view.h] = i;
    next[view.v] = j;
    setCursor(next);
  };
  const drag = useRef<{ x: number; y: number; left: number; top: number } | null>(null);

  const down = (e: React.MouseEvent) => {
    if (shared.tool === "zoom") {
      const i = ZOOMS.indexOf(view.zoom || ZOOMS.reduce((a, z) => (z <= scale ? z : a), 0.25));
      const next = Math.max(1, Math.min(ZOOMS.length - 1, i + (e.altKey || e.button === 2 ? -1 : 1)));
      patch({ zoom: ZOOMS[next] });
      return;
    }
    if (shared.tool === "hand") {
      drag.current = { x: e.clientX, y: e.clientY, left: box.current!.scrollLeft, top: box.current!.scrollTop };
    } else {
      move(e);
      const end = () => {
        window.removeEventListener("mousemove", move);
        window.removeEventListener("mouseup", end);
      };
      window.addEventListener("mousemove", move);
      window.addEventListener("mouseup", end);
    }
  };

  const look = (e: React.MouseEvent) => {
    if (drag.current) {
      box.current!.scrollLeft = drag.current.left - (e.clientX - drag.current.x);
      box.current!.scrollTop = drag.current.top - (e.clientY - drag.current.y);
      return;
    }
    const [i, j] = where(e);
    const at = cursor.slice();
    at[view.h] = i;
    at[view.v] = j;
    const value = color
      ? [0, 1, 2].map((c) => format(valueAt(vol, at.map((x, k) => (k === 0 ? c : x))))).join(", ")
      : format(valueAt(vol, at));
    shared.hover(`${axisName(vol, view.h, color)}=${i}  ${axisName(vol, view.v, color)}=${j}  value=${value}`);
  };

  return (
    <div className={`slice-box tool-${shared.tool}`} ref={box} onMouseUp={() => (drag.current = null)} onMouseLeave={() => { drag.current = null; shared.hover(""); }} onContextMenu={(e) => shared.tool === "zoom" && e.preventDefault()}>
      <div className="slice-stage" style={{ width: w * scale, height: n * scale }} onMouseDown={down} onMouseMove={look}>
        <canvas ref={canvas} style={{ width: w * scale, height: n * scale }} />
        {shared.tool !== "zoom" && (
          <>
            <i className="cross across" style={{ left: (cursor[view.h] + 0.5) * scale }} />
            <i className="cross down" style={{ top: (cursor[view.v] + 0.5) * scale }} />
          </>
        )}
      </div>
    </div>
  );
}

/** A line plot of the values along one axis through the cursor. */
function PlotView({ shared, view, cursor, setCursor }: Props) {
  const { vol, color } = shared;
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [width, height] = useSize(box);
  const axis = view.h;
  const count = vol.extent[axis];
  const channels = color && axis !== 0 ? 3 : 1;

  const values = (c: number) => {
    const at = cursor.slice();
    at[axis] = 0;
    if (channels === 3) at[0] = c;
    const base = at.reduce((s, x, k) => s + x * vol.strides[k], 0);
    return Array.from({ length: count }, (_, i) => vol.data[base + i * vol.strides[axis]]);
  };

  useEffect(() => {
    const c = canvas.current;
    if (!c || width < 20 || height < 20) return;
    c.width = width;
    c.height = height;
    const g = c.getContext("2d")!;
    const style = getComputedStyle(c);
    const ink = style.color;
    const pad = { l: 46, r: 8, t: 8, b: 20 };
    const [lo, hi] = [vol.min, vol.max > vol.min ? vol.max : vol.min + 1];
    const x = (i: number) => pad.l + (count > 1 ? (i / (count - 1)) * (width - pad.l - pad.r) : 0);
    const y = (val: number) => height - pad.b - ((val - lo) / (hi - lo)) * (height - pad.t - pad.b);
    g.strokeStyle = ink;
    g.globalAlpha = 0.3;
    g.strokeRect(pad.l, pad.t, width - pad.l - pad.r, height - pad.t - pad.b);
    g.globalAlpha = 1;
    g.fillStyle = ink;
    g.font = "11px system-ui";
    g.fillText(format(hi), 2, pad.t + 9);
    g.fillText(format(lo), 2, height - pad.b);
    g.fillText("0", pad.l, height - 5);
    g.fillText(String(count - 1), width - pad.r - 24, height - 5);
    for (let ch = 0; ch < channels; ch++) {
      g.strokeStyle = channels === 3 ? ["#d33", "#3a3", "#33d"][ch] : ink;
      g.beginPath();
      values(ch).forEach((val, i) => (i ? g.lineTo(x(i), y(val)) : g.moveTo(x(i), y(val))));
      g.stroke();
    }
    g.strokeStyle = "#e8a200";
    g.beginPath();
    g.moveTo(x(cursor[axis]), pad.t);
    g.lineTo(x(cursor[axis]), height - pad.b);
    g.stroke();
  });

  const pick = (e: { clientX: number; clientY: number }) => {
    const r = canvas.current!.getBoundingClientRect();
    const f = (e.clientX - r.left - 46) / (r.width - 54);
    const next = cursor.slice();
    next[axis] = Math.max(0, Math.min(count - 1, Math.round(f * (count - 1))));
    setCursor(next);
  };
  return (
    <div className="plot-box" ref={box}>
      <canvas ref={canvas} onMouseDown={(e) => { pick(e); const end = () => { window.removeEventListener("mousemove", pick); window.removeEventListener("mouseup", end); }; window.addEventListener("mousemove", pick); window.addEventListener("mouseup", end); }} />
    </div>
  );
}

/** How many voxels have each value; dragging across it sets the brightness window. */
function HistogramView({ shared, view }: Props) {
  const { vol } = shared;
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [width, height] = useSize(box);
  const pad = { l: 8, r: 8, t: 8, b: 30 };
  const span = vol.max > vol.min ? vol.max - vol.min : 1;
  const toX = (val: number) => pad.l + ((val - vol.min) / span) * (width - pad.l - pad.r);
  const toValue = (px: number) => vol.min + Math.max(0, Math.min(1, (px - pad.l) / (width - pad.l - pad.r))) * span;

  useEffect(() => {
    const c = canvas.current;
    if (!c || width < 20 || height < 20) return;
    c.width = width;
    c.height = height;
    const g = c.getContext("2d")!;
    const ink = getComputedStyle(c).color;
    const f = (x: number) => (view.log ? Math.log1p(x) : x);
    const top = Math.max(...vol.histogram.map(f)) || 1;
    const bar = (width - pad.l - pad.r) / 256;
    g.fillStyle = ink;
    g.globalAlpha = 0.75;
    vol.histogram.forEach((count, i) => {
      const hgt = (f(count) / top) * (height - pad.t - pad.b);
      g.fillRect(pad.l + i * bar, height - pad.b - hgt, Math.max(1, bar), hgt);
    });
    g.globalAlpha = 1;
    g.fillStyle = "rgba(232,162,0,.18)";
    g.fillRect(toX(shared.window[0]), pad.t, toX(shared.window[1]) - toX(shared.window[0]), height - pad.t - pad.b);
    g.fillStyle = ink;
    g.font = "11px system-ui";
    g.fillText(format(vol.min), pad.l, height - 16);
    g.textAlign = "right";
    g.fillText(format(vol.max), width - pad.r, height - 16);
    g.textAlign = "center";
    g.fillText(`window ${format(shared.window[0])} to ${format(shared.window[1])}`, width / 2, height - 3);
  });

  const start = useRef(0);
  const at = (e: { clientX: number }) => toValue(e.clientX - canvas.current!.getBoundingClientRect().left);
  const drag = (e: { clientX: number }) => {
    const x = at(e);
    shared.setWindow([Math.min(start.current, x), Math.max(start.current, x)]);
  };
  return (
    <div className="plot-box" ref={box}>
      <canvas
        ref={canvas}
        onMouseDown={(e) => {
          start.current = at(e);
          const end = () => { window.removeEventListener("mousemove", drag); window.removeEventListener("mouseup", end); };
          window.addEventListener("mousemove", drag);
          window.addEventListener("mouseup", end);
        }}
      />
    </div>
  );
}

// the plain script in index.html
declare const NDLViewer: { create: (container: HTMLElement, volume: ArrayBuffer, options?: { colorAxis?: number }) => { destroy: () => void } };

/** ndl's own viewer: every pair of axes, and a 3D rendering. It keeps its own cursor and brightness. */
function MatrixView({ shared }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const el = box.current!;
    el.replaceChildren();
    setError("");
    try {
      const viewer = NDLViewer.create(el, shared.buffer, shared.color ? { colorAxis: 0 } : {});
      return () => {
        viewer.destroy();
        el.replaceChildren();
      };
    } catch (e) {
      setError(`The viewer couldn't draw this: ${(e as Error).message}`);
    }
  }, [shared.buffer, shared.color]);
  return (
    <div className="matrix-box">
      {error && <p className="error">{error}</p>}
      <div ref={box} />
    </div>
  );
}

const BODIES = { slice: SliceView, plot: PlotView, histogram: HistogramView, matrix: MatrixView };

export function ViewWindow({ shared, view, patch, close, active, focus }: { shared: Shared; view: ViewState; patch: (c: Partial<ViewState>) => void; close: () => void; active: boolean; focus: () => void }) {
  const { vol, color } = shared;
  const [own, setOwn] = useState(shared.cursor);
  const cursor = view.linked ? shared.cursor : own;
  const setCursor = view.linked ? shared.setCursor : setOwn;
  const Body = BODIES[view.kind];
  const axes = [...Array(vol.dim).keys()];
  const axisSelect = (label: string, key: "h" | "v") => (
    <label>
      {label}{" "}
      <select value={view[key]} onChange={(e) => {
        const k = Number(e.target.value);
        const other = key === "h" ? "v" : "h";
        patch(view[other] === k ? { [key]: k, [other]: view[key] } : { [key]: k });
      }}>
        {axes.map((k) => <option key={k} value={k}>{axisName(vol, k, color)}</option>)}
      </select>
    </label>
  );
  const sliders: ReactNode[] =
    view.kind === "slice" || view.kind === "plot"
      ? axes
          .filter((k) => k !== view.h && (view.kind === "plot" || k !== view.v) && !(color && k === 0))
          .map((k) => (
            <label key={k} className="axis-slider">
              {axisName(vol, k, color)}
              <input type="range" min={0} max={vol.extent[k] - 1} value={cursor[k]} onChange={(e) => { const next = cursor.slice(); next[k] = Number(e.target.value); setCursor(next); }} />
              <span>{cursor[k] + 1}/{vol.extent[k]}</span>
            </label>
          ))
      : [];

  return (
    <section className={`view-window${active ? " active" : ""}`} onMouseDown={focus}>
      <header>
        <select aria-label="View type" value={view.kind} onChange={(e) => patch({ kind: e.target.value as Kind })}>
          {(Object.keys(KINDS) as Kind[]).map((k) => <option key={k} value={k}>{KINDS[k]}</option>)}
        </select>
        {view.kind === "slice" && <>{axisSelect("across", "h")}{axisSelect("down", "v")}</>}
        {view.kind === "plot" && axisSelect("along", "h")}
        {view.kind === "slice" && !color && (
          <select aria-label="Lookup table" value={view.lut} onChange={(e) => patch({ lut: e.target.value })}>
            {LUTS.map((l) => <option key={l}>{l}</option>)}
          </select>
        )}
        {view.kind === "slice" && (
          <select aria-label="Zoom" value={view.zoom} onChange={(e) => patch({ zoom: Number(e.target.value) })}>
            {ZOOMS.map((z) => <option key={z} value={z}>{z ? `${z * 100}%` : "Fit"}</option>)}
          </select>
        )}
        {view.kind === "histogram" && <label><input type="checkbox" checked={view.log} onChange={(e) => patch({ log: e.target.checked })} /> log</label>}
        {view.kind !== "histogram" && view.kind !== "matrix" && (
          <label title="Move together with the other linked views">
            <input type="checkbox" checked={view.linked} onChange={(e) => { if (!e.target.checked) setOwn(shared.cursor); patch({ linked: e.target.checked }); }} /> linked
          </label>
        )}
        <button className="x" title="Close this view" aria-label="Close this view" onClick={close}>×</button>
      </header>
      <div className="view-body"><Body shared={shared} view={view} cursor={cursor} setCursor={setCursor} patch={patch} /></div>
      {sliders.length > 0 && <footer>{sliders}</footer>}
    </section>
  );
}
