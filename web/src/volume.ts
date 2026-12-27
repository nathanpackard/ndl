// A volume as the viewer sees it (the NDLV bytes from server/workspace.py), and the pictures made from it.
// Axis 0 is the fastest-moving one (NumPy's last axis); axis 1 is the picture's x-down... see slicePixels().

export type Typed = Uint8Array | Int8Array | Uint16Array | Int16Array | Uint32Array | Int32Array | Float32Array | Float64Array;

export interface Volume {
  dim: number;
  extent: number[];
  strides: number[];
  data: Typed;
  min: number;
  max: number;
  /** 256 counts between min and max */
  histogram: number[];
}

const KINDS = [Uint8Array, Int8Array, Uint16Array, Int16Array, Uint32Array, Int32Array, Float32Array, Float64Array];

export function parseVolume(buffer: ArrayBuffer): Volume {
  const view = new DataView(buffer);
  if (String.fromCharCode(view.getUint8(0), view.getUint8(1), view.getUint8(2), view.getUint8(3)) !== "NDLV") throw new Error("Not a volume.");
  const Kind = KINDS[view.getUint8(5)];
  const dim = view.getUint8(6);
  const extent: number[] = [];
  let at = 7;
  for (let i = 0; i < dim; i++, at += 4) extent.push(view.getUint32(at, true));
  const count = extent.reduce((a, b) => a * b, 1);
  const bytes = new Uint8Array(count * Kind.BYTES_PER_ELEMENT);
  bytes.set(new Uint8Array(buffer, at, bytes.length));
  const data = new Kind(bytes.buffer) as Typed;
  const strides = extent.map((_, k) => extent.slice(0, k).reduce((a, b) => a * b, 1));
  let min = Infinity;
  let max = -Infinity;
  for (let i = 0; i < data.length; i++) {
    const v = data[i];
    if (v < min) min = v;
    if (v > max) max = v;
  }
  const histogram = new Array(256).fill(0);
  const scale = max > min ? 255 / (max - min) : 0;
  for (let i = 0; i < data.length; i++) histogram[Math.round((data[i] - min) * scale)]++;
  return { dim, extent, strides, data, min, max, histogram };
}

/** The window holding all but a sliver of the values (ImageJ's "Auto"). */
export function autoWindow(vol: Volume, saturated = 0.0035): [number, number] {
  const total = vol.histogram.reduce((a, b) => a + b, 0);
  let low = 0;
  let sum = 0;
  while (low < 255 && (sum += vol.histogram[low]) < total * saturated) low++;
  let high = 255;
  sum = 0;
  while (high > low && (sum += vol.histogram[high]) < total * saturated) high--;
  const step = (vol.max - vol.min) / 255;
  return high > low ? [vol.min + low * step, vol.min + high * step] : [vol.min, vol.max];
}

// ---- lookup tables: 256 colors each, as r,g,b bytes ----

const ramp = (stops: [number, number, number, number][]) => (t: number): [number, number, number] => {
  for (let i = 1; i < stops.length; i++) {
    if (t <= stops[i][0]) {
      const [t0, ...a] = stops[i - 1];
      const [t1, ...b] = stops[i];
      const f = (t - t0) / (t1 - t0 || 1);
      return [0, 1, 2].map((k) => Math.round(255 * (a[k] + (b[k] - a[k]) * f))) as [number, number, number];
    }
  }
  const last = stops[stops.length - 1];
  return [Math.round(255 * last[1]), Math.round(255 * last[2]), Math.round(255 * last[3])];
};

const MAKERS: Record<string, (t: number) => [number, number, number]> = {
  Grays: (t) => [t * 255, t * 255, t * 255].map(Math.round) as [number, number, number],
  "Inverted grays": (t) => [(1 - t) * 255, (1 - t) * 255, (1 - t) * 255].map(Math.round) as [number, number, number],
  Fire: ramp([[0, 0, 0, 0], [0.3, 0.6, 0, 0.5], [0.6, 1, 0.3, 0], [0.85, 1, 0.9, 0.1], [1, 1, 1, 1]]),
  Ice: ramp([[0, 0, 0, 0.1], [0.4, 0, 0.3, 0.8], [0.8, 0.3, 0.9, 1], [1, 1, 1, 1]]),
  Viridis: ramp([[0, 0.27, 0, 0.33], [0.25, 0.23, 0.32, 0.55], [0.5, 0.13, 0.57, 0.55], [0.75, 0.37, 0.79, 0.38], [1, 0.99, 0.91, 0.14]]),
  Rainbow: ramp([[0, 0.3, 0, 0.5], [0.2, 0, 0, 1], [0.4, 0, 1, 1], [0.6, 0, 1, 0], [0.8, 1, 1, 0], [1, 1, 0, 0]]),
  Red: (t) => [Math.round(t * 255), 0, 0],
  Green: (t) => [0, Math.round(t * 255), 0],
  Blue: (t) => [0, 0, Math.round(t * 255)],
};

export const LUTS = Object.keys(MAKERS);
const made: Record<string, Uint8Array> = {};

export function lut(name: string): Uint8Array {
  if (!made[name]) {
    const table = new Uint8Array(768);
    for (let i = 0; i < 256; i++) table.set((MAKERS[name] ?? MAKERS.Grays)(i / 255), i * 3);
    made[name] = table;
  }
  return made[name];
}

/**
 * The picture of the plane through `cursor` along axes h (across) and v (down), as RGBA bytes.
 * colorAxis (-1 for none) holds red, green and blue: planes not made of it are shown in true color.
 */
export function slicePixels(vol: Volume, h: number, v: number, cursor: number[], window: [number, number], table: string, colorAxis: number): ImageData {
  const w = vol.extent[h];
  const n = vol.extent[v];
  if (!(w > 0 && n > 0)) return new ImageData(1, 1);      // (an axis with no length has no picture: never a thrown error that blanks the page)
  const out = new ImageData(w, n);
  const [lo, hi] = window;
  const scale = hi > lo ? 255 / (hi - lo) : 0;
  const colors = lut(table);
  let base = 0;
  for (let k = 0; k < vol.dim; k++) if (k !== h && k !== v) base += cursor[k] * vol.strides[k];
  const rgb = colorAxis >= 0 && h !== colorAxis && v !== colorAxis;
  if (rgb) base -= cursor[colorAxis] * vol.strides[colorAxis];
  const sh = vol.strides[h];
  const sv = vol.strides[v];
  const sc = rgb ? vol.strides[colorAxis] : 0;
  const px = out.data;
  const level = (x: number) => (x <= lo ? 0 : x >= hi ? 255 : Math.round((x - lo) * scale));
  for (let j = 0, o = 0; j < n; j++) {
    for (let i = 0; i < w; i++, o += 4) {
      const at = base + i * sh + j * sv;
      if (rgb) {
        px[o] = level(vol.data[at]);
        px[o + 1] = level(vol.data[at + sc]);
        px[o + 2] = level(vol.data[at + 2 * sc]);
      } else {
        const c = level(vol.data[at]) * 3;
        px[o] = colors[c];
        px[o + 1] = colors[c + 1];
        px[o + 2] = colors[c + 2];
      }
      px[o + 3] = 255;
    }
  }
  return out;
}

export const valueAt = (vol: Volume, at: number[]): number => vol.data[at.reduce((s, x, k) => s + x * vol.strides[k], 0)];

export function format(x: number): string {
  return Number.isInteger(x) ? String(x) : Math.abs(x) >= 1000 || Math.abs(x) < 0.001 ? x.toExponential(3) : x.toPrecision(5).replace(/\.?0+$/, "");
}
