// The panels in the rail at the window's side, as in FilmBuddy: the middle is for looking, the side for getting files
// in and out, asking ndl to do things, and reading what happened. (The assistant is the panel above these.)
import { useState } from "react";
import type { components } from "./api/schema";
import { OperationForm } from "./Dialogs";

type Info = components["schemas"]["VolumeInfo"];
type Group = components["schemas"]["OperationGroup"];
type Operation = Group["operations"][number];

/** Undo and history, and a second image to compare with. (Opening, saving and exporting are in the File menu.) */
export function FilesPane({ info, busy, post }: { info: Info | null; busy: boolean; post: (path: string) => void }) {
  return (
    <div className="pane">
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
