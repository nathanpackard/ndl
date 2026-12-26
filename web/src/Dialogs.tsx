import { useState, type FormEvent } from "react";
import type { components } from "./api/schema";
import { Dialog } from "./Menu";
import { kindOf, otherImages, type ImageEntry } from "./images";
import { format, type Volume } from "./volume";

type Info = components["schemas"]["VolumeInfo"];
type Operation = components["schemas"]["OperationGroup"]["operations"][number];
type Options = components["schemas"]["Options"];

export const RAW_TYPES = ["uint8", "int8", "uint16", "int16", "uint32", "int32", "float32", "float64"];

/** What a function asks, as ImageJ's dialogs do: its settings, then OK. Used in a dialog and in the Process panel. */
export function OperationForm({ op, run, done, cancel, second }: { op: Operation; run: (values: Record<string, string>) => Promise<void>; done: () => void; cancel?: () => void; second?: string }) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [problem, setProblem] = useState("");
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setProblem("");
    try {
      await run(values);
      done();
    } catch (error) {
      setProblem((error as Error).message);
    }
  };
  return (
    <form onSubmit={submit} className="form">
      {op.settings.map((s) => (
        <label key={s.name}>
          <span>{s.name}</span>
          {s.choices.length ? (
            <select value={values[s.name] ?? s.default} onChange={(e) => setValues({ ...values, [s.name]: e.target.value })}>
              {s.choices.map((c) => <option key={c}>{c}</option>)}
            </select>
          ) : (
            <input value={values[s.name] ?? s.default} onChange={(e) => setValues({ ...values, [s.name]: e.target.value })} />
          )}
        </label>
      ))}
      {!op.settings.length && <p className="muted">No settings.</p>}
      <p className="muted"><code>{op.doc}</code></p>
      {op.note && <p className="muted">{op.note}</p>}
      {op.reference && second && <p className="muted">Compared with the second image: {second}.</p>}
      {problem && <p className="error" role="alert">{problem}</p>}
      <div className="buttons">
        {cancel && <button type="button" className="btn" onClick={cancel}>Cancel</button>}
        <button className="btn accent">{cancel ? "OK" : "Run"}</button>
      </div>
    </form>
  );
}

export function OperationDialog({ op, run, close, second }: { op: Operation; run: (values: Record<string, string>) => Promise<void>; close: () => void; second?: string }) {
  return (
    <Dialog title={op.name} onClose={close}>
      <OperationForm op={op} run={run} done={close} cancel={close} second={second} />
    </Dialog>
  );
}

/** "Which image is the second one?" for a function that compares two: the open images but the one it works on. */
export function SecondImageDialog({ op, images, current, go, close }: { op: string; images: ImageEntry[]; current: string; go: (id: string) => void; close: () => void }) {
  const others = otherImages(images, current);
  const [id, setId] = useState(others[0]?.id ?? "");
  const mine = images.find((i) => i.id === current);
  return (
    <Dialog title={op} onClose={close}>
      <form className="form" onSubmit={(e) => { e.preventDefault(); if (id) go(id); }}>
        <p>This compares “{mine?.name}” with another image. <strong>Which image is the second one?</strong></p>
        {others.length ? (
          <label>
            <span>second image</span>
            <select autoFocus value={id} onChange={(e) => setId(e.target.value)}>
              {others.map((i) => <option key={i.id} value={i.id}>{i.name} ({kindOf(i)})</option>)}
            </select>
          </label>
        ) : (
          <p className="error" role="alert">Only one image is open. Open or make a second image (File menu), then run this again.</p>
        )}
        <div className="buttons"><button type="button" className="btn" onClick={close}>Cancel</button><button className="btn accent" disabled={!id}>OK</button></div>
      </form>
    </Dialog>
  );
}

/** Several files chosen at once: slices of one scan, or separate images. */
export function SeveralDialog({ names, go, close }: { names: string[]; go: (stack: boolean) => void; close: () => void }) {
  const [stack, setStack] = useState(true);
  return (
    <Dialog title={`Open ${names.length} files`} onClose={close}>
      <form className="form" onSubmit={(e) => { e.preventDefault(); go(stack); }}>
        <p className="muted">{names.slice(0, 6).join(", ")}{names.length > 6 ? `, and ${names.length - 6} more` : ""}</p>
        <label className="choice"><input type="radio" name="how" checked={stack} onChange={() => setStack(true)} /> One stack: the files are slices of one scan, in the order of their names</label>
        <label className="choice"><input type="radio" name="how" checked={!stack} onChange={() => setStack(false)} /> Separate images: each file is its own image in the list</label>
        <div className="buttons"><button type="button" className="btn" onClick={close}>Cancel</button><button className="btn accent">Open</button></div>
      </form>
    </Dialog>
  );
}

export function RawDialog({ names, go, close }: { names: string[]; go: (r: { shape: string; dtype: string; offset: string }) => void; close: () => void }) {
  const [r, setR] = useState({ shape: "", dtype: "uint8", offset: "0" });
  const ok = /^\s*\d+(\s*[,x]\s*\d+){1,3}\s*$/.test(r.shape);
  return (
    <Dialog title="Import raw" onClose={close}>
      <form className="form" onSubmit={(e) => { e.preventDefault(); if (ok) go(r); }}>
        <p className="muted">{names.join(", ")} holds only the numbers, so say how to read them.</p>
        <label><span>sizes, slowest axis first</span><input autoFocus placeholder="100,512,512" value={r.shape} onChange={(e) => setR({ ...r, shape: e.target.value })} /></label>
        <label><span>type</span><select value={r.dtype} onChange={(e) => setR({ ...r, dtype: e.target.value })}>{RAW_TYPES.map((t) => <option key={t}>{t}</option>)}</select></label>
        <label><span>header bytes to skip</span><input type="number" min="0" value={r.offset} onChange={(e) => setR({ ...r, offset: e.target.value })} /></label>
        <div className="buttons"><button type="button" className="btn" onClick={close}>Cancel</button><button className="btn accent" disabled={!ok}>OK</button></div>
      </form>
    </Dialog>
  );
}

/** Brightness and contrast: the window of values shown from black to white. It stays open beside the pictures. */
export function WindowDialog({ vol, window: [lo, hi], set, auto, close }: { vol: Volume; window: [number, number]; set: (w: [number, number]) => void; auto: () => void; close: () => void }) {
  const span = vol.max > vol.min ? vol.max - vol.min : 1;
  const step = vol.data instanceof Float32Array || vol.data instanceof Float64Array ? span / 1000 : 1;
  const number = (value: number, change: (x: number) => void) => <input type="number" step={step} value={Number(value.toPrecision(6))} onChange={(e) => e.target.value !== "" && change(Number(e.target.value))} />;
  return (
    <Dialog title="Brightness and contrast" floating onClose={close}>
      <div className="form">
        <label><span>minimum</span><input type="range" min={vol.min} max={vol.max} step={step} value={lo} onChange={(e) => set([Math.min(Number(e.target.value), hi), hi])} />{number(lo, (x) => set([x, Math.max(x, hi)]))}</label>
        <label><span>maximum</span><input type="range" min={vol.min} max={vol.max} step={step} value={hi} onChange={(e) => set([lo, Math.max(Number(e.target.value), lo)])} />{number(hi, (x) => set([Math.min(x, lo), x]))}</label>
        <label><span>brightness (level)</span><input type="range" min={vol.min} max={vol.max} step={step} value={(lo + hi) / 2} onChange={(e) => { const half = (hi - lo) / 2; set([Number(e.target.value) - half, Number(e.target.value) + half]); }} /></label>
        <label><span>contrast (window)</span><input type="range" min={step} max={span * 2} step={step} value={hi - lo} onChange={(e) => { const mid = (lo + hi) / 2; set([mid - Number(e.target.value) / 2, mid + Number(e.target.value) / 2]); }} /></label>
        <div className="buttons">
          <button className="btn" onClick={auto}>Auto</button>
          <button className="btn" onClick={() => set([vol.min, vol.max])}>Reset</button>
          <button className="btn" onClick={() => set([0, 255])} disabled={vol.max > 255}>0–255</button>
        </div>
        <p className="muted">The data run from {format(vol.min)} to {format(vol.max)}.</p>
      </div>
    </Dialog>
  );
}

export function PropertiesDialog({ info, vol, color, close }: { info: Info; vol: Volume; color: boolean; close: () => void }) {
  const rows: [string, string][] = [
    ["Name", info.name],
    ["Type", info.dtype],
    ["Dimensions", `${vol.dim}D${color ? ", color" : ""}`],
    ["NumPy shape", info.shape.join(" × ")],
    ["Viewer extents (axis 0 first)", vol.extent.join(" × ")],
    ["Voxels", vol.data.length.toLocaleString()],
    ["Minimum", format(info.min)],
    ["Maximum", format(info.max)],
    ["Mean", format(info.mean)],
  ];
  return (
    <Dialog title="Properties" onClose={close}>
      <table className="props"><tbody>{rows.map(([k, v]) => <tr key={k}><th>{k}</th><td>{v}</td></tr>)}</tbody></table>
      <p className="muted">History: {info.history.join(" → ")}</p>
      <div className="buttons"><button className="btn accent" onClick={close}>OK</button></div>
    </Dialog>
  );
}

/** Which image is the second one, asked in a small strip over the page (not a window) while the assistant's program waits to run. */
export function SecondPicker({ title, why, options, done }: { title: string; why: string; options: { id: string; name: string }[]; done: (id: string | null) => void }) {
  return (
    <div className="second-picker" role="group" aria-label="Second image">
      <span>{why} <span className="muted">({title})</span></span>
      {options.map((o) => <button key={o.id} className="btn" onClick={() => done(o.id)}>{o.name}</button>)}
      <button className="btn" onClick={() => done(null)}>Cancel</button>
    </div>
  );
}

/** A Python program: written here, or drafted by the assistant for the person to read, change and run. */
export function ScriptDialog({ code, setCode, run, close, busy, python, others, second, setSecond }: { code: string; setCode: (c: string) => void; run: () => Promise<void>; close: () => void; busy: boolean; python: boolean; others: ImageEntry[]; second: string; setSecond: (id: string) => void }) {
  const [problem, setProblem] = useState("");
  const open = async (file: File | undefined) => file && setCode(await file.text());
  const save = () => {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([code], { type: "text/x-python" }));
    a.download = "script.py";
    a.click();
    URL.revokeObjectURL(a.href);
  };
  return (
    <Dialog title="Python script" onClose={close} wide>
      <div className="form">
        <p className="muted">
          <code>volume</code> is the image, <code>reference</code> the second image (chosen below), <code>ndl</code> the library and <code>np</code> NumPy. Assign the new image to <code>result</code>; <code>print</code> shows in the log.
          It runs in a sandbox with no files or network.
        </p>
        {others.length > 0 && (
          <label><span>second image (<code>reference</code>)</span>
            <select value={second} onChange={(e) => setSecond(e.target.value)}><option value="">none</option>{others.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}</select>
          </label>
        )}
        <textarea className="code" aria-label="Python" spellCheck={false} rows={16} value={code} onChange={(e) => setCode(e.target.value)} />
        {problem && <p className="error" role="alert">{problem}</p>}
        <div className="buttons">
          <label className="btn">Open…<input type="file" hidden accept=".py,.txt" onChange={(e) => { open(e.target.files?.[0]); e.target.value = ""; }} /></label>
          <button className="btn" onClick={save}>Save…</button>
          <span style={{ flex: 1 }} />
          <button className="btn" onClick={close}>Close</button>
          <button className="btn accent" disabled={busy || !python || !code.trim()} onClick={async () => { setProblem(""); try { await run(); } catch (e) { setProblem((e as Error).message); } }}>Run</button>
        </div>
      </div>
    </Dialog>
  );
}

export function HelpDialog({ options, close }: { options: Options | null; close: () => void }) {
  return (
    <Dialog title="What can I do here?" onClose={close} wide>
      <div className="help">
        <p>Open an image, volume, video or scan with File ▸ Open (or drop it on the window): each opens as a new image in the Images panel, where you can switch between them, rename, duplicate and close them, and each view can show whichever one you choose. Everything in ndl is under the Process and Analyze menus; the assistant at the right can use all of it for you, and writes Python for you to read and apply: it runs at once.</p>
        {options?.groups.map((g) => (
          <section key={g.title}>
            <h4>{g.title}</h4>
            <p className="muted">Ask the assistant, for example: “{g.example}”</p>
            <p>{g.functions.map((f) => f.split("(")[0]).join(", ")}</p>
          </section>
        ))}
        <h4>Images from words</h4>
        <p>File ▸ New ▸ Make an image from words… and Edit ▸ Edit this image with words… use the image models on this computer (if it has any). The result opens as a new image; editing needs an 8-bit gray or color picture, and leaves the original as it is.</p>
        <h4>The views</h4>
        <ul>
          <li>Window ▸ Layout chooses how many views are open and where they go. Each view's menu picks what it shows: an image through any two axes, a plot along an axis, the histogram, or ndl's full matrix with a 3D rendering.</li>
          <li>Click or drag in an image to move the crosshair; linked views follow. The wheel steps through slices. The tools at the top are Pointer, Zoom (click to zoom in, right-click or Alt-click out) and Hand (drag to pan).</li>
          <li>Image ▸ Adjust ▸ Brightness and contrast sets which values run from black to white; drag across the histogram to do the same.</li>
        </ul>
        {options?.viewer.length ? <><h4>The full viewer</h4><ul>{options.viewer.map((l) => <li key={l}>{l}</li>)}</ul></> : null}
      </div>
      <div className="buttons"><button className="btn accent" onClick={close}>OK</button></div>
    </Dialog>
  );
}
