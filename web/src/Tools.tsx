// The portal's own controls: open a file, run any of ndl's functions, write Python, undo and download.
import { useState, type FormEvent } from "react";
import type { components } from "./api/schema";
import type { Step } from "./operations";

type VolumeInfo = components["schemas"]["VolumeInfo"];
type Group = components["schemas"]["OperationGroup"];

const RAW_TYPES = ["uint8", "int8", "uint16", "int16", "uint32", "int32", "float32", "float64"];
const FILES = ".png,.jpg,.jpeg,.bmp,.nrrd,.dcm,.npy,.raw,.mp4,.mov,.mkv,.webm,.avi,.gif";

interface Props {
  info: VolumeInfo;
  groups: Group[];
  busy: boolean;
  run: (step: Step) => Promise<void>;
  /** Send something that changes the volume, then show the result (or the trouble). */
  change: (send: () => Promise<Response>) => Promise<void>;
}

export function Tools({ info, groups, busy, run, change }: Props) {
  const [raw, setRaw] = useState({ shape: "", dtype: "uint8", offset: "0" });
  const [width, setWidth] = useState("");
  const [name, setName] = useState("gaussian_blur");
  const [values, setValues] = useState<Record<string, string>>({});
  const [code, setCode] = useState("result = ndl.gaussian_blur(volume, 1)");
  const [format, setFormat] = useState("npy");
  const operation = groups.flatMap((g) => g.operations).find((o) => o.name === name);

  // several files at once are DICOM (or other) slices: stacked in the order of their names
  const open = async (files: File[]) => {
    const sorted = [...files].sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true }));
    for (const [i, file] of sorted.entries()) {
      const query = new URLSearchParams({ name: file.name, append: String(i > 0) });
      if (file.name.toLowerCase().endsWith(".raw")) {
        query.set("shape", raw.shape);
        query.set("dtype", raw.dtype);
        query.set("offset", raw.offset || "0");
      }
      if (width) query.set("width", width);
      await change(() => fetch(`/api/volume/load?${query}`, { method: "POST", body: file }));
    }
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    run({ op: "run", name, values }).catch(() => {});
  };

  return (
    <div className="tools">
      <div className="row">
        <label className="btn">
          Open a file…
          <input
            type="file"
            hidden
            multiple
            accept={FILES}
            disabled={busy}
            onChange={(e) => {
              open([...(e.target.files ?? [])]);
              e.target.value = "";
            }}
          />
        </label>
        <button className="btn" disabled={busy || !info.undo} onClick={() => change(() => fetch("/api/volume/undo", { method: "POST" }))}>
          Undo
        </button>
        <button className="btn" disabled={busy} onClick={() => change(() => fetch("/api/volume/reference", { method: "POST" }))}>
          Keep as second image
        </button>
        <span className="muted">{info.reference ? `second image: ${info.reference.join("×")}` : ""}</span>
        <select aria-label="Download format" value={format} onChange={(e) => setFormat(e.target.value)}>
          {["npy", "nrrd", "raw", "png", "bmp", "mp4"].map((f) => (
            <option key={f}>{f}</option>
          ))}
        </select>
        <a className="btn" href={`/api/volume/export?format=${format}`} download>
          Download
        </a>
      </div>
      <details>
        <summary>Settings for .raw files and video</summary>
        <div className="row">
          <label>
            raw shape <input value={raw.shape} placeholder="100,512,512" onChange={(e) => setRaw({ ...raw, shape: e.target.value })} />
          </label>
          <label>
            type{" "}
            <select value={raw.dtype} onChange={(e) => setRaw({ ...raw, dtype: e.target.value })}>
              {RAW_TYPES.map((t) => (
                <option key={t}>{t}</option>
              ))}
            </select>
          </label>
          <label>
            header bytes <input type="number" min="0" value={raw.offset} onChange={(e) => setRaw({ ...raw, offset: e.target.value })} />
          </label>
          <label>
            video width <input type="number" min="16" value={width} placeholder="original" onChange={(e) => setWidth(e.target.value)} />
          </label>
        </div>
      </details>

      <details open>
        <summary>Run an ndl function</summary>
        <form className="row" onSubmit={submit}>
          <select
            aria-label="Function"
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              setValues({});
            }}
          >
            {groups.map((g) => (
              <optgroup key={g.title} label={g.title}>
                {g.operations.map((o) => (
                  <option key={o.name}>{o.name}</option>
                ))}
              </optgroup>
            ))}
          </select>
          {operation?.settings.map((s) => (
            <label key={`${name}.${s.name}`}>
              {s.name}{" "}
              {s.choices.length ? (
                <select value={values[s.name] ?? s.default} onChange={(e) => setValues({ ...values, [s.name]: e.target.value })}>
                  {s.choices.map((c) => (
                    <option key={c}>{c}</option>
                  ))}
                </select>
              ) : (
                <input value={values[s.name] ?? s.default} onChange={(e) => setValues({ ...values, [s.name]: e.target.value })} />
              )}
            </label>
          ))}
          <button className="btn accent" disabled={busy || !info.python || (operation?.reference && !info.reference)}>
            Run
          </button>
        </form>
        {operation && (
          <p className="muted">
            {operation.note} {operation.reference && !info.reference ? "Compares two images: keep one as the second image first. " : ""}
            <code>{operation.doc}</code>
          </p>
        )}
      </details>

      <details>
        <summary>Write Python</summary>
        <p className="muted">
          <code>volume</code>, <code>reference</code>, <code>ndl</code> and <code>np</code> are defined. Assign to <code>result</code> to show it.
        </p>
        <textarea aria-label="Python" rows={6} value={code} onChange={(e) => setCode(e.target.value)} />
        <div className="row">
          <button className="btn" disabled={busy || !info.python} onClick={() => run({ op: "python", title: "my code", code }).catch(() => {})}>
            Run code
          </button>
        </div>
      </details>
    </div>
  );
}
