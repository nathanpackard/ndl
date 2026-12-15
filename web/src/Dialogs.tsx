import { useState, type FormEvent } from "react";
import type { components } from "./api/schema";
import { Dialog } from "./Menu";
import { format, type Volume } from "./volume";

type Info = components["schemas"]["VolumeInfo"];
type Operation = components["schemas"]["OperationGroup"]["operations"][number];
type Options = components["schemas"]["Options"];

export const RAW_TYPES = ["uint8", "int8", "uint16", "int16", "uint32", "int32", "float32", "float64"];

/** What a function asks, as ImageJ's dialogs do: its settings, then OK. Used in a dialog and in the Process panel. */
export function OperationForm({ op, info, run, done, cancel }: { op: Operation; info: Info; run: (values: Record<string, string>) => Promise<void>; done: () => void; cancel?: () => void }) {
  const [values, setValues] = useState<Record<string, string>>({});
  const [problem, setProblem] = useState("");
  const missing = op.reference && !info.reference;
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
      {missing && <p className="error">This compares two images. Keep one as the second image (Edit menu, or the Files panel), then open the other.</p>}
      {problem && <p className="error" role="alert">{problem}</p>}
      <div className="buttons">
        {cancel && <button type="button" className="btn" onClick={cancel}>Cancel</button>}
        <button className="btn accent" disabled={missing}>{cancel ? "OK" : "Run"}</button>
      </div>
    </form>
  );
}

export function OperationDialog({ op, info, run, close }: { op: Operation; info: Info; run: (values: Record<string, string>) => Promise<void>; close: () => void }) {
  return (
    <Dialog title={op.name} onClose={close}>
      <OperationForm op={op} info={info} run={run} done={close} cancel={close} />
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
    ["Type", info.dtype],
    ["Dimensions", `${vol.dim}D${color ? ", color" : ""}`],
    ["NumPy shape", info.shape.join(" × ")],
    ["Viewer extents (axis 0 first)", vol.extent.join(" × ")],
    ["Voxels", vol.data.length.toLocaleString()],
    ["Minimum", format(info.min)],
    ["Maximum", format(info.max)],
    ["Mean", format(info.mean)],
    ["Second image", info.reference ? info.reference.join(" × ") : "none"],
  ];
  return (
    <Dialog title="Properties" onClose={close}>
      <table className="props"><tbody>{rows.map(([k, v]) => <tr key={k}><th>{k}</th><td>{v}</td></tr>)}</tbody></table>
      <p className="muted">History: {info.history.join(" → ")}</p>
      <div className="buttons"><button className="btn accent" onClick={close}>OK</button></div>
    </Dialog>
  );
}

/** A Python program: written here, or drafted by the assistant for the person to read, change and run. */
export function ScriptDialog({ code, setCode, run, close, busy, python }: { code: string; setCode: (c: string) => void; run: () => Promise<void>; close: () => void; busy: boolean; python: boolean }) {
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
          <code>volume</code> is the image, <code>reference</code> the second image, <code>ndl</code> the library and <code>np</code> NumPy. Assign the new image to <code>result</code>; <code>print</code> shows in the log.
          It runs in a sandbox with no files or network.
        </p>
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
        <p>Open an image, volume, video or scan with File ▸ Open (or drop it on the window). Everything in ndl is under the Process and Analyze menus; the assistant at the right can use all of it for you, and drafts Python for you to check and run.</p>
        {options?.groups.map((g) => (
          <section key={g.title}>
            <h4>{g.title}</h4>
            <p className="muted">Ask the assistant, for example: “{g.example}”</p>
            <p>{g.functions.map((f) => f.split("(")[0]).join(", ")}</p>
          </section>
        ))}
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
