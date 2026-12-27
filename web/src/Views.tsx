// The view windows: each shows the volume you're editing in its own way, and any number can be open at once.
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { ImageEntry } from "./images";
import { dragged, type Lock, orthogonalAngles, rotation, startAngles } from "./turn";
import { format, LUTS, lut as lutBytes, slicePixels, valueAt, type Volume } from "./volume";

export type Kind = "slice" | "projection" | "plot" | "histogram";
export type Mode = "transparent" | "maximum" | "average" | "surface";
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
  /** projection: the third axis, and how it's drawn */
  d: number;
  mode: Mode;
  /** projection: draw the box and the crosshair (true when absent); the axis arrows in the corner stay */
  guides?: boolean;
  /** surface mode: the value (a percent of the brightness window) above which a point counts as surface, 0 to 100 */
  level?: number;
  /** opacity (or brightness) of a projection, 0 to 100 */
  alpha: number;
  /** projection: turn, tilt and roll, in degrees */
  angles: [number, number, number];
  /** projection: which way dragging may turn it (free when absent) */
  lock?: Lock;
  /** which open image this window shows (the current image when absent) */
  image?: string;
  /** false once the person has folded away this view's settings, or its position sliders */
  settings?: boolean;
  positions?: boolean;
}

/** One color for each axis, the same everywhere it appears: its crosshair line, its slider, the frame of a picture that has it as depth. */
export const PALETTE = ["#e6194b", "#3cb44b", "#4363d8", "#f58231", "#911eb4", "#46f0f0", "#f032e6", "#bcf60c"];
export const axisColor = (k: number) => PALETTE[k % PALETTE.length];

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

export const KINDS: Record<Kind, string> = { slice: "Image", projection: "Projection", plot: "Plot", histogram: "Histogram" };
export const ZOOMS = [0, 0.25, 0.5, 1, 2, 3, 4, 6, 8, 12, 16, 24, 32];
const AXES = ["x", "y", "z", "t", "u", "w"];

export const axisName = (vol: Volume, k: number, color: boolean) => (color && k === 0 ? "color" : (AXES[k - (color ? 1 : 0)] ?? `axis ${k}`)) + `[${k}]`;

/** The views a volume starts with: the ways of cutting it in two, its projection, its histogram and a plot. */
export function startingViews(dim: number, color = false): ViewState[] {
  const o = color ? 1 : 0; // a color axis isn't one to look along
  const n = dim - o;
  const base = { zoom: 0, lut: "Grays", linked: true, log: false, mode: "transparent" as Mode, alpha: 50 };
  const view = (id: number, kind: Kind, h: number, v: number, d = h): ViewState => ({ ...base, angles: startAngles(), id, kind, h: o + h, v: o + v, d: o + d });
  if (n >= 3)
    return [view(1, "slice", 0, 1), view(2, "slice", 0, 2), view(3, "slice", 1, 2), view(4, "projection", 0, 1, 2), view(5, "histogram", 0, 1), view(6, "plot", 0, 1)];
  return [view(1, "slice", 0, 1), view(2, "histogram", 0, 1), view(3, "plot", 0, 1), view(4, "plot", 1, 0), view(5, "slice", 0, 1), view(6, "histogram", 0, 1)];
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
            <i className="cross across" style={{ left: (cursor[view.h] + 0.5) * scale, background: axisColor(view.h) }} />
            <i className="cross down" style={{ top: (cursor[view.v] + 0.5) * scale, background: axisColor(view.v) }} />
          </>
        )}
        {/* each edge says which axis runs along it, in that axis's color, with its limits */}
        <span className="edge bottom-left" style={{ color: axisColor(view.h) }}>[{view.h}] 0</span>
        <span className="edge bottom-right" style={{ color: axisColor(view.h) }}>{w - 1}</span>
        <span className="edge top-left" style={{ color: axisColor(view.v) }}>[{view.v}] 0</span>
        <span className="edge mid-left" style={{ color: axisColor(view.v) }}>{n - 1}</span>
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
    g.strokeStyle = axisColor(axis);
    g.lineWidth = 2;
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

const VERT = `#version 300 es
in vec2 p;
void main() { gl_Position = vec4(p, 0.0, 1.0); }`;

// Rays through a box, front to back. The brightness window decides how see-through each value is.
const FRAG = `#version 300 es
precision highp float;
precision highp sampler3D;
uniform sampler3D uVol;
uniform sampler2D uLut;
uniform sampler3D uCol;
uniform vec3 uTexel;
uniform float uThresh;
uniform vec2 uRes;
uniform float uScale, uLo, uHi, uAlpha;
uniform mat3 uInv;
uniform vec3 uHalf;
uniform int uMode, uSteps;
out vec4 o;
void main() {
  vec2 v = (gl_FragCoord.xy - 0.5 * uRes) / uScale;
  vec3 ro = uInv * vec3(v, 10.0);
  vec3 rd = uInv * vec3(0.0, 0.0, -1.0);
  vec3 t0 = (-uHalf - ro) / rd;
  vec3 t1 = (uHalf - ro) / rd;
  vec3 tn = min(t0, t1);
  vec3 tf = max(t0, t1);
  float a = max(max(tn.x, tn.y), tn.z);
  float b = min(min(tf.x, tf.y), tf.z);
  if (b <= a) { o = vec4(0.0); return; }
  float dt = (b - a) / float(uSteps);
  vec3 acc = vec3(0.0);
  float trans = 1.0;
  float best = 0.0;
  float sum = 0.0;
  bool hit = false;
  vec3 hq = vec3(0.0);
  for (int i = 0; i < 512; i++) {
    if (i >= uSteps) break;
    vec3 q = (ro + rd * (a + (float(i) + 0.5) * dt)) / (2.0 * uHalf) + 0.5;
    if (uMode == 3) {
      if (texture(uCol, q).a > uThresh) { hit = true; hq = q; break; }
      continue;
    }
    float n = clamp((texture(uVol, q).r - uLo) / max(uHi - uLo, 1e-20), 0.0, 1.0);
    if (uMode == 0) {
      float ai = 1.0 - exp(-n * uAlpha * 12.0 * dt);
      acc += trans * ai * texture(uLut, vec2(n, 0.5)).rgb;
      trans *= 1.0 - ai;
      if (trans < 0.01) break;
    } else if (uMode == 1) {
      best = max(best, n);
    } else {
      sum += n;
    }
  }
  if (uMode == 3) {
    if (!hit) { o = vec4(0.0); return; }
    vec3 e = uTexel * 1.5;
    vec3 g = vec3(texture(uCol, hq + vec3(e.x, 0.0, 0.0)).a - texture(uCol, hq - vec3(e.x, 0.0, 0.0)).a,
                  texture(uCol, hq + vec3(0.0, e.y, 0.0)).a - texture(uCol, hq - vec3(0.0, e.y, 0.0)).a,
                  texture(uCol, hq + vec3(0.0, 0.0, e.z)).a - texture(uCol, hq - vec3(0.0, 0.0, e.z)).a) / (2.0 * e) / (2.0 * uHalf);
    vec3 nrm = length(g) > 1e-6 ? -normalize(g) : -rd;
    float d = max(dot(nrm, -rd), 0.0);
    float light = 0.35 + 0.65 * d;
    float spec = 0.12 * pow(d, 24.0);
    o = vec4(clamp(texture(uCol, hq).rgb * light + spec, 0.0, 1.0), 1.0);
    return;
  }
  if (uMode == 0) o = vec4(acc, 1.0 - trans);
  else if (uMode == 1) o = vec4(texture(uLut, vec2(best, 0.5)).rgb, 1.0);
  else o = vec4(texture(uLut, vec2(clamp(sum / float(uSteps) * uAlpha * 2.0, 0.0, 1.0), 0.5)).rgb, 1.0);
}`;

const SIDE = 256;

/** A see-through 3D rendering of three axes (the others held at the crosshair). Values outside the brightness window vanish. */
function ProjectionView({ shared, view, cursor, setCursor, patch }: Props) {
  const { vol, color } = shared;
  const box = useRef<HTMLDivElement>(null);
  const glCanvas = useRef<HTMLCanvasElement>(null);
  const overlay = useRef<HTMLCanvasElement>(null);
  const gl = useRef<{ g: WebGL2RenderingContext; program: WebGLProgram; volume: WebGLTexture; lut: WebGLTexture; surface: WebGLTexture; key: string; linear: boolean } | null>(null);
  const [width, height] = useSize(box);
  const [problem, setProblem] = useState("");
  const axes: [number, number, number] = [view.h, view.v, view.d];
  const half = (() => {
    const e = axes.map((k) => vol.extent[k]);
    const m = Math.max(...e);
    return e.map((x) => x / m);
  })();
  const R = rotation(view.angles);

  // the sub-volume: three axes, the rest at the crosshair, thinned to at most SIDE a side
  const sample = (withColor = false) => {
    const step = axes.map((k) => Math.ceil(vol.extent[k] / SIDE));
    const size = axes.map((k, i) => Math.ceil(vol.extent[k] / step[i]));
    const out = new Float32Array(size[0] * size[1] * size[2]);
    const rgba = withColor ? new Uint8Array(size[0] * size[1] * size[2] * 4) : null;      // (surface mode: true colour and 'is something here' in alpha)
    const [lo, hi] = shared.window;
    const unit = (x: number) => Math.min(255, Math.max(0, Math.round(((x - lo) / Math.max(hi - lo, 1e-20)) * 255)));
    const lumin = color && !axes.includes(0);
    let base = 0;
    for (let k = 0; k < vol.dim; k++) if (!axes.includes(k) && !(lumin && k === 0)) base += cursor[k] * vol.strides[k];
    const [sa, sb, sc] = axes.map((k) => vol.strides[k]);
    let o = 0;
    for (let z = 0; z < size[2]; z++)
      for (let y = 0; y < size[1]; y++) {
        const row = base + z * step[2] * sc + y * step[1] * sb;
        for (let x = 0; x < size[0]; x++, o++) {
          const at = row + x * step[0] * sa;
          out[o] = lumin ? (vol.data[at] + vol.data[at + 1] + vol.data[at + 2]) / 3 : vol.data[at];
          if (rgba) {
            const r = lumin ? unit(vol.data[at]) : unit(vol.data[at]);
            const gr = lumin ? unit(vol.data[at + 1]) : r;
            const bl = lumin ? unit(vol.data[at + 2]) : r;
            const n = unit(out[o]);
            rgba.set([r, gr, bl, n], o * 4);      // (alpha is the value itself: the surface is where it passes the level, and its slope gives the shading)
          }
        }
      }
    return { out, size, rgba };
  };

  useEffect(() => {
    const canvas = glCanvas.current;
    if (!canvas || width < 20 || height < 20) return;
    canvas.width = width;
    canvas.height = height;
    if (!gl.current) {
      const g = canvas.getContext("webgl2", { premultipliedAlpha: true });
      if (!g) return setProblem("This browser can't draw 3D (it needs WebGL 2).");
      const compile = (type: number, src: string) => {
        const sh = g.createShader(type)!;
        g.shaderSource(sh, src);
        g.compileShader(sh);
        if (!g.getShaderParameter(sh, g.COMPILE_STATUS)) throw new Error(g.getShaderInfoLog(sh) ?? "shader");
        return sh;
      };
      try {
        const program = g.createProgram()!;
        g.attachShader(program, compile(g.VERTEX_SHADER, VERT));
        g.attachShader(program, compile(g.FRAGMENT_SHADER, FRAG));
        g.linkProgram(program);
        g.bindBuffer(g.ARRAY_BUFFER, g.createBuffer());
        g.bufferData(g.ARRAY_BUFFER, new Float32Array([-1, -1, 1, -1, -1, 1, 1, 1]), g.STATIC_DRAW);
        const loc = g.getAttribLocation(program, "p");
        g.enableVertexAttribArray(loc);
        g.vertexAttribPointer(loc, 2, g.FLOAT, false, 0, 0);
        gl.current = { g, program, volume: g.createTexture()!, lut: g.createTexture()!, surface: g.createTexture()!, key: "", linear: !!g.getExtension("OES_texture_float_linear") };
      } catch (e) {
        return setProblem(`The 3D view couldn't start: ${(e as Error).message}`);
      }
    }
    setProblem("");
    const { g, program, volume, lut: lutTexture, linear } = gl.current;
    g.viewport(0, 0, width, height);
    g.useProgram(program);

    const key = `${view.mode === "surface"}:${shared.window}:${shared.buffer.byteLength}:${vol.data.length}:${vol.min}:${vol.max}:${axes}:${vol.extent}:${cursor.filter((_, k) => !axes.includes(k))}`;
    if (gl.current.key !== key || gl.current.key === "") {
      const { out, size, rgba } = sample(view.mode === "surface");
      g.activeTexture(g.TEXTURE0);
      g.bindTexture(g.TEXTURE_3D, volume);
      g.pixelStorei(g.UNPACK_ALIGNMENT, 1);
      g.texImage3D(g.TEXTURE_3D, 0, g.R32F, size[0], size[1], size[2], 0, g.RED, g.FLOAT, out);
      const filter = linear ? g.LINEAR : g.NEAREST;
      for (const [name, value] of [[g.TEXTURE_MIN_FILTER, filter], [g.TEXTURE_MAG_FILTER, filter], [g.TEXTURE_WRAP_S, g.CLAMP_TO_EDGE], [g.TEXTURE_WRAP_T, g.CLAMP_TO_EDGE], [g.TEXTURE_WRAP_R, g.CLAMP_TO_EDGE]]) g.texParameteri(g.TEXTURE_3D, name, value);
      if (rgba) {
        g.activeTexture(g.TEXTURE2);
        g.bindTexture(g.TEXTURE_3D, gl.current.surface);
        g.pixelStorei(g.UNPACK_ALIGNMENT, 1);
        g.texImage3D(g.TEXTURE_3D, 0, g.RGBA8, size[0], size[1], size[2], 0, g.RGBA, g.UNSIGNED_BYTE, rgba);
        for (const [name, value] of [[g.TEXTURE_MIN_FILTER, g.LINEAR], [g.TEXTURE_MAG_FILTER, g.LINEAR], [g.TEXTURE_WRAP_S, g.CLAMP_TO_EDGE], [g.TEXTURE_WRAP_T, g.CLAMP_TO_EDGE], [g.TEXTURE_WRAP_R, g.CLAMP_TO_EDGE]]) g.texParameteri(g.TEXTURE_3D, name, value);
        g.uniform3f(g.getUniformLocation(program, "uTexel"), 1 / size[0], 1 / size[1], 1 / size[2]);
      }
      gl.current.key = key;
    }
    g.activeTexture(g.TEXTURE1);
    g.bindTexture(g.TEXTURE_2D, lutTexture);
    g.pixelStorei(g.UNPACK_ALIGNMENT, 1);
    g.texImage2D(g.TEXTURE_2D, 0, g.RGB8, 256, 1, 0, g.RGB, g.UNSIGNED_BYTE, lutBytes(color ? "Grays" : view.lut));
    for (const [name, value] of [[g.TEXTURE_MIN_FILTER, g.LINEAR], [g.TEXTURE_MAG_FILTER, g.LINEAR], [g.TEXTURE_WRAP_S, g.CLAMP_TO_EDGE], [g.TEXTURE_WRAP_T, g.CLAMP_TO_EDGE]]) g.texParameteri(g.TEXTURE_2D, name, value);

    const scale = Math.min(width, height) / 2 / 1.8 * (view.zoom || 1);      // (the projection's zoom is a multiple of 'fit': 1 fits the box)
    const u = (n: string) => g.getUniformLocation(program, n);
    g.uniform1i(u("uVol"), 0);
    g.uniform1i(u("uLut"), 1);
    g.uniform1i(u("uCol"), 2);
    g.uniform1f(u("uThresh"), Math.max((view.level ?? 0) / 100, 1 / 512));      // (0 keeps every point that is not empty)
    g.uniform2f(u("uRes"), width, height);
    g.uniform1f(u("uScale"), scale);
    g.uniform1f(u("uLo"), shared.window[0]);
    g.uniform1f(u("uHi"), shared.window[1]);
    g.uniform1f(u("uAlpha"), view.alpha / 100);
    g.uniformMatrix3fv(u("uInv"), false, R); // R's rows are the columns of its transpose
    g.uniform3f(u("uHalf"), half[0], half[1], half[2]);
    g.uniform1i(u("uMode"), ["transparent", "maximum", "average", "surface"].indexOf(view.mode));
    g.uniform1i(u("uSteps"), 256);
    g.clearColor(0, 0, 0, 0);
    g.clear(g.COLOR_BUFFER_BIT);
    g.drawArrays(g.TRIANGLE_STRIP, 0, 4);

    // the box, the crosshair and the axes, each in its axis's color
    const c = overlay.current!;
    c.width = width;
    c.height = height;
    const ctx = c.getContext("2d")!;
    const project = (p: number[]): [number, number] => {
      const v = [0, 1, 2].map((i) => R[i * 3] * p[0] + R[i * 3 + 1] * p[1] + R[i * 3 + 2] * p[2]);
      return [width / 2 + v[0] * scale, height / 2 - v[1] * scale];
    };
    const line = (p: number[], q: number[], style: string, w: number) => {
      ctx.strokeStyle = style;
      ctx.lineWidth = w;
      ctx.beginPath();
      ctx.moveTo(...project(p));
      ctx.lineTo(...project(q));
      ctx.stroke();
    };
    const guides = view.guides !== false;
    ctx.globalAlpha = 0.7;
    for (let axis = 0; guides && axis < 3; axis++)
      for (const sa of [-1, 1])
        for (const sb of [-1, 1]) {
          const p = [0, 0, 0];
          const q = [0, 0, 0];
          const [i, j] = [0, 1, 2].filter((x) => x !== axis);
          p[i] = q[i] = sa * half[i];
          p[j] = q[j] = sb * half[j];
          p[axis] = -half[axis];
          q[axis] = half[axis];
          line(p, q, axisColor(axes[axis]), 1);
        }
    ctx.globalAlpha = 1;
    const at = axes.map((k, i) => ((cursor[k] + 0.5) / vol.extent[k] * 2 - 1) * half[i]);
    for (let axis = 0; guides && axis < 3; axis++) {
      const p = at.slice();
      const q = at.slice();
      p[axis] = -half[axis];
      q[axis] = half[axis];
      line(p, q, axisColor(axes[axis]), 2);
    }
    ctx.font = "bold 12px system-ui";
    ctx.textAlign = "center";
    for (let axis = 0; axis < 3; axis++) {
      const tip = [0, 0, 0];
      tip[axis] = 1;
      const [ox, oy] = [38, height - 38];
      const dx = (R[0 * 3 + axis] * 26), dy = -(R[1 * 3 + axis] * 26);
      ctx.strokeStyle = ctx.fillStyle = axisColor(axes[axis]);
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(ox, oy);
      ctx.lineTo(ox + dx, oy + dy);
      ctx.stroke();
      ctx.fillText(`[${axes[axis]}]`, ox + dx * 1.35, oy + dy * 1.35 + 4);
    }
  });

  const angles = useRef(view.angles);
  angles.current = view.angles;
  const lock = useRef<Lock>("free");
  lock.current = view.lock ?? "free";
  const drag = (e: React.MouseEvent) => {
    if (e.button !== 0) return;
    let [x, y] = [e.clientX, e.clientY];
    const move = (m: MouseEvent) => {
      patch({ angles: dragged(angles.current, m.clientX - x, m.clientY - y, lock.current) });
      [x, y] = [m.clientX, m.clientY];
    };
    const end = () => {
      window.removeEventListener("mousemove", move);
      window.removeEventListener("mouseup", end);
    };
    window.addEventListener("mousemove", move);
    window.addEventListener("mouseup", end);
  };

  const latest = useRef({ cursor, setCursor, view, vol, patch });
  latest.current = { cursor, setCursor, view, vol, patch };
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const wheel = (e: WheelEvent) => {
      const { cursor, setCursor, view, vol, patch } = latest.current;
      e.preventDefault();
      if (e.ctrlKey || e.shiftKey) {      // Ctrl or Shift + wheel (and a trackpad pinch) zooms; the plain wheel moves the crosshair
        patch({ zoom: Math.min(8, Math.max(0.25, (view.zoom || 1) * (e.deltaY > 0 ? 1 / 1.15 : 1.15))) });
        return;
      }
      const next = cursor.slice();
      next[view.d] = Math.max(0, Math.min(vol.extent[view.d] - 1, cursor[view.d] + (e.deltaY > 0 ? 1 : -1)));
      setCursor(next);
    };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => el.removeEventListener("wheel", wheel);
  }, []);

  const names = ["turn", "tilt", "roll"];
  return (
    <div className="projection">
      <div className="projection-lock" role="group" aria-label="Which way dragging turns it">
        {([["free", "Turn freely", "Drag in any direction"], ["across", "↔ Left–right", "Dragging only turns it left and right"], ["down", "↕ Up–down", "Dragging only turns it up and down"]] as const).map(([value, label, hint]) => (
          <button key={value} className={`btn${(view.lock ?? "free") === value ? " on" : ""}`} title={hint} aria-pressed={(view.lock ?? "free") === value} onClick={() => patch({ lock: value })}>
            {label}
          </button>
        ))}
        <button className="btn" title="Look straight on, with the axes square to the screen (the lock stays as it is)" onClick={() => patch({ angles: orthogonalAngles() })}>
          ⟲ Reset
        </button>
      </div>
      <div className="projection-stage" ref={box} onMouseDown={drag} title="Drag to turn it; the wheel moves the crosshair along the depth axis; Ctrl or Shift + wheel (or a pinch) zooms">
        <canvas ref={glCanvas} />
        <canvas ref={overlay} />
        {problem && <p className="error pad">{problem}</p>}
      </div>
      <details className="projection-controls">
        <summary>3D settings: {view.mode === "transparent" ? `see-through, opacity ${view.alpha}%` : view.mode === "maximum" ? "brightest along each ray" : view.mode === "surface" ? "solid surface, lit" : "average along each ray"}</summary>
        <div className="grid">
          <label>
            draw as
            <select value={view.mode} onChange={(e) => patch({ mode: e.target.value as Mode })}>
              <option value="transparent">see-through (window = opacity)</option>
              <option value="maximum">brightest along each ray</option>
              <option value="average">average along each ray</option>
              <option value="surface">solid surface, lit, in colour</option>
            </select>
          </label>
          <label className="check">
            <input type="checkbox" checked={view.guides !== false} onChange={(e) => patch({ guides: e.target.checked })} />
            show the box and crosshair
          </label>
          <label>
            zoom
            <input type="range" min={25} max={800} value={Math.round((view.zoom || 1) * 100)} onChange={(e) => patch({ zoom: Number(e.target.value) / 100 })} />
          </label>
          <label>
            {view.mode === "surface" ? "surface level" : view.mode === "transparent" ? "opacity" : "gain"}
            {view.mode === "surface"
              ? <input type="range" min={0} max={100} value={view.level ?? 0} title="Where the surface is: points brighter than this are solid (0 keeps everything that is not empty)" onChange={(e) => patch({ level: Number(e.target.value) })} />
              : <input type="range" min={1} max={100} value={view.alpha} onChange={(e) => patch({ alpha: Number(e.target.value) })} />}
          </label>
          {names.map((name, i) => (
            <label key={name}>
              {name}
              <input type="range" min={-180} max={180} value={Math.round(((view.angles[i] + 180) % 360 + 360) % 360 - 180)} onChange={(e) => { const next = view.angles.slice() as [number, number, number]; next[i] = Number(e.target.value); patch({ angles: next }); }} />
            </label>
          ))}
          <button className="btn" onClick={() => patch({ angles: orthogonalAngles() })}>Reset 3D view</button>
        </div>
      </details>
    </div>
  );
}

const BODIES = { slice: SliceView, projection: ProjectionView, plot: PlotView, histogram: HistogramView };

export function ViewWindow({ shared, view, patch, close, active, focus, maximize, images, current }: { shared: Shared; view: ViewState; patch: (c: Partial<ViewState>) => void; close: () => void; active: boolean; focus: () => void; maximize: () => void; images: ImageEntry[]; current: string }) {
  const { vol, color } = shared;
  const [own, setOwn] = useState(shared.cursor);
  const cursor = view.linked ? shared.cursor : own;
  const setCursor = view.linked ? shared.setCursor : setOwn;
  const Body = BODIES[view.kind];
  const axes = [...Array(vol.dim).keys()];
  const axisSelect = (label: string, key: "h" | "v" | "d") => (
    <label>
      {label} <i className="swatch" style={{ background: axisColor(view[key]) }} />
      <select value={view[key]} onChange={(e) => {
        const k = Number(e.target.value);
        // choosing an axis another role has swaps the two
        const clash = (["h", "v", "d"] as const).find((o) => o !== key && view[o] === k && (view.kind === "projection" || o !== "d"));
        patch(clash ? { [key]: k, [clash]: view[key] } : { [key]: k });
      }}>
        {axes.map((k) => <option key={k} value={k}>{axisName(vol, k, color)}</option>)}
      </select>
    </label>
  );
  const sliders: ReactNode[] =
    view.kind === "slice" || view.kind === "plot" || view.kind === "projection"
      ? axes
          .filter((k) => (view.kind === "projection" || (k !== view.h && (view.kind === "plot" || k !== view.v))) && !(color && k === 0))
          .map((k) => (
            <label key={k} className="axis-slider">
              <b style={{ color: axisColor(k) }}>{axisName(vol, k, color)}</b>
              <input type="range" min={0} max={vol.extent[k] - 1} value={cursor[k]} onChange={(e) => { const next = cursor.slice(); next[k] = Number(e.target.value); setCursor(next); }} />
              <span>{cursor[k] + 1}/{vol.extent[k]}</span>
            </label>
          ))
      : [];

  return (
    <section className={`view-window${active ? " active" : ""}`} onMouseDown={focus} style={view.kind === "slice" && otherAxes(vol, view, color).length ? { borderColor: axisColor(otherAxes(vol, view, color)[0]) } : undefined}>
      <header>
        <select aria-label="View type" value={view.kind} onChange={(e) => patch({ kind: e.target.value as Kind })}>
          {(Object.keys(KINDS) as Kind[]).filter((k) => k !== "projection" || vol.dim - (color ? 1 : 0) >= 3).map((k) => <option key={k} value={k}>{KINDS[k]}</option>)}
        </select>
        {images.length > 1 && (
          <select aria-label="Image shown" title="Which open image this view shows" value={view.image ?? ""} onChange={(e) => patch({ image: e.target.value || undefined })}>
            <option value="">current ({images.find((i) => i.id === current)?.name})</option>
            {images.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}
          </select>
        )}
        <button className={`fold${view.settings === false ? "" : " on"}`} title="Show or hide this view's settings" aria-label="Show or hide this view's settings" aria-pressed={view.settings !== false} onClick={() => patch({ settings: view.settings === false })}>⚙</button>
        <button className="x" title="Show this view alone" aria-label="Show this view alone" onClick={maximize} style={{ marginLeft: "auto", marginRight: 4 }}>⤢</button>
        <button className="x" style={{ marginLeft: 0 }} title="Close this view" aria-label="Close this view" onClick={close}>×</button>
        {view.settings !== false && (
          <div className="settings">
            {view.kind === "slice" && <>{axisSelect("across", "h")}{axisSelect("down", "v")}</>}
            {view.kind === "plot" && axisSelect("along", "h")}
            {view.kind === "projection" && <>{axisSelect("across", "h")}{axisSelect("down", "v")}{axisSelect("depth", "d")}</>}
            {(view.kind === "slice" || view.kind === "projection") && !color && (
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
            {view.kind !== "histogram" && (
              <label title="Move together with the other linked views">
                <input type="checkbox" checked={view.linked} onChange={(e) => { if (!e.target.checked) setOwn(shared.cursor); patch({ linked: e.target.checked }); }} /> linked
              </label>
            )}
          </div>
        )}
      </header>
      <div className="view-body"><Body shared={shared} view={view} cursor={cursor} setCursor={setCursor} patch={patch} /></div>
      {sliders.length > 0 && (
        <footer>
          <button className="fold-row" aria-expanded={view.positions !== false} onClick={() => patch({ positions: view.positions === false })}>
            {view.positions === false ? "▸" : "▾"} Position
          </button>
          {view.positions !== false && sliders}
        </footer>
      )}
    </section>
  );
}
