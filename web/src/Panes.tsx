// The panels in the rail at the window's side, as in FilmBuddy: the middle is for looking, the side for getting files
// in and out, asking ndl to do things, and reading what happened. (The assistant is the panel above these.)
import { useState } from "react";
import type { components } from "./api/schema";
import { OperationForm } from "./Dialogs";

type Info = components["schemas"]["VolumeInfo"];
type Group = components["schemas"]["OperationGroup"];
type Operation = Group["operations"][number];

const SAVE_AS: [string, string][] = [
  ["npy", "NumPy: any type, any shape"],
  ["nrrd", "NRRD: any type, 2–4 axes"],
  ["raw", "Raw numbers, no header"],
  ["png", "PNG picture (8-bit, 2D)"],
  ["bmp", "BMP picture (8-bit, 2D)"],
  ["mp4", "H.264 video (8-bit frames)"],
];

/** Getting things in and out: open files, save the result, keep a second image to compare with, undo. */
export function FilesPane({ info, busy, open, saveAs, post }: { info: Info | null; busy: boolean; open: () => void; saveAs: (format: string) => void; post: (path: string) => void }) {
  return (
    <div className="pane">
      <h3>Open</h3>
      <p className="muted">PNG, JPEG, BMP, NRRD, DICOM, NumPy, raw or video. Choose several files to stack them as slices, or drop them on the window.</p>
      <button className="btn accent" disabled={busy} onClick={open}>Open files…</button>
      <h3>Save</h3>
      <p className="muted">Saves what is on screen, in its own type, wherever you choose.</p>
      <ul className="plain">
        {SAVE_AS.map(([f, what]) => (
          <li key={f}><button className="btn" disabled={!info || busy} onClick={() => saveAs(f)}>.{f}</button> <span className="muted">{what}</span></li>
        ))}
      </ul>
      <h3>History</h3>
      <div className="row">
        <button className="btn" disabled={!info?.undo || busy} onClick={() => post("/api/volume/undo")}>Undo</button>
      </div>
      <ol className="history">{info?.history.map((h, i) => <li key={i}>{h}</li>)}</ol>
      <h3>Second image</h3>
      <p className="muted">Some functions compare two images (motion, matching, joint histograms). Keep this one, then open or make the other.</p>
      <div className="row">
        <button className="btn" disabled={!info || busy} onClick={() => post("/api/volume/reference")}>Keep this as the second image</button>
      </div>
      <p className="muted">{info?.reference ? `Kept: ${info.reference.join(" × ")}` : "None kept."}</p>
    </div>
  );
}

/** Everything ndl can do, searchable, each with a form of its settings. */
export function ProcessPane({ groups, info, run, script }: { groups: Group[]; info: Info | null; run: (name: string, values: Record<string, string>) => Promise<void>; script: () => void }) {
  const [query, setQuery] = useState("");
  const [chosen, setChosen] = useState<Operation | null>(null);
  const q = query.trim().toLowerCase();
  const matches = (o: Operation) => !q || `${o.name} ${o.doc} ${o.note}`.toLowerCase().includes(q);
  return (
    <div className="pane">
      <input type="search" aria-label="Search ndl's functions" placeholder="Search functions…" value={query} onChange={(e) => setQuery(e.target.value)} />
      {chosen && info && (
        <div className="chosen">
          <div className="row"><strong>{chosen.name}</strong><button className="link" onClick={() => setChosen(null)}>close</button></div>
          <OperationForm key={chosen.name} op={chosen} info={info} run={(values) => run(chosen.name, values)} done={() => {}} />
        </div>
      )}
      {groups.map((g) => {
        const shown = g.operations.filter(matches);
        return shown.length ? (
          <details key={g.title} open={!!q}>
            <summary>{g.title} <small>({shown.length})</small></summary>
            <ul className="plain">
              {shown.map((o) => (
                <li key={o.name}><button className={`link${chosen?.name === o.name ? " on" : ""}`} onClick={() => setChosen(o)}>{o.name}</button></li>
              ))}
            </ul>
          </details>
        ) : null;
      })}
      <h3>Your own code</h3>
      <p className="muted">Write Python with ndl and NumPy, or let the assistant draft it for you to check.</p>
      <button className="btn" disabled={!info?.python} onClick={script}>Python script…</button>
    </div>
  );
}

/** What has happened, and what the last program printed. */
export function LogPane({ info, error }: { info: Info | null; error: string }) {
  return (
    <div className="pane">
      {error && <p className="error" role="alert">{error}</p>}
      <h3>Printed by the last program</h3>
      <pre>{info?.output || "Nothing."}</pre>
      <h3>Steps so far</h3>
      <ol className="history">{info?.history.map((h, i) => <li key={i}>{h}</li>)}</ol>
    </div>
  );
}
