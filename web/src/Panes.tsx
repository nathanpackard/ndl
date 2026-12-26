// The panels in the rail at the window's side, as in FilmBuddy: the middle is for looking, the side for getting files
// in and out, asking ndl to do things, and reading what happened. (The assistant is the panel above these.)
import { useState } from "react";
import type { components } from "./api/schema";
import { OperationForm } from "./Dialogs";
import { kindOf, sizeOf, type ImageEntry } from "./images";

type Info = components["schemas"]["VolumeInfo"];
type Group = components["schemas"]["OperationGroup"];
type Operation = Group["operations"][number];

/** The open images (one is current: the menus, Save and Export act on it), and the current image's history. (Opening, saving and exporting are in the File menu.) */
export function ImagesPane({ info, images, current, busy, act, rename, post }: { info: Info | null; images: ImageEntry[]; current: string; busy: boolean; act: (id: string, what: "current" | "duplicate" | "close") => void; rename: (id: string, name: string) => void; post: (path: string) => void }) {
  const [editing, setEditing] = useState<string | null>(null);
  const [name, setName] = useState("");
  return (
    <div className="pane">
      <h3>Images</h3>
      {!images.length && <p className="muted">No image is open.</p>}
      <ul className="images" aria-label="Open images">
        {images.map((i) => (
          <li key={i.id} className={i.id === current ? "current" : ""} aria-current={i.id === current ? "true" : undefined}>
            <div className="row">
              <span className="marker" title={i.id === current ? "The current image" : ""}>{i.id === current ? "●" : "○"}</span>
              {editing === i.id ? (
                <input autoFocus aria-label="New name" value={name} maxLength={100} onChange={(e) => setName(e.target.value)}
                  onKeyDown={(e) => { if (e.key === "Enter" && name.trim()) { rename(i.id, name); setEditing(null); } else if (e.key === "Escape") setEditing(null); }}
                  onBlur={() => setEditing(null)} />
              ) : (
                <strong className="name" title={i.name}>{i.name}</strong>
              )}
            </div>
            <div className="muted">{kindOf(i)} · {sizeOf(i.bytes)}</div>
            <div className="row actions">
              <button className="link" disabled={busy || i.id === current} onClick={() => act(i.id, "current")}>make current</button>
              <button className="link" disabled={busy} onClick={() => { setName(i.name); setEditing(i.id); }}>rename</button>
              <button className="link" disabled={busy} onClick={() => act(i.id, "duplicate")}>duplicate</button>
              <button className="link" disabled={busy || images.length < 2} title={images.length < 2 ? "The only open image stays open" : "Close this image"} onClick={() => act(i.id, "close")}>close</button>
            </div>
          </li>
        ))}
      </ul>
      <h3>History</h3>
      <div className="row">
        <button className="btn" disabled={!info?.undo || busy} onClick={() => post("/api/volume/undo")}>Undo</button>
        <span className="muted">{info?.name ?? ""}</span>
      </div>
      <ol className="history">{info?.history.map((h, i) => <li key={i}>{h}</li>)}</ol>
    </div>
  );
}

/** Everything ndl can do, searchable, each with a form of its settings. */
export function ProcessPane({ groups, info, run, ask, script }: { groups: Group[]; info: Info | null; run: (name: string, values: Record<string, string>) => Promise<void>; ask: (op: Operation) => void; script: () => void }) {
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
          <OperationForm key={chosen.name} op={chosen} run={(values) => run(chosen.name, values)} done={() => {}} />
        </div>
      )}
      {groups.map((g) => {
        const shown = g.operations.filter(matches);
        return shown.length ? (
          <details key={g.title} open={!!q}>
            <summary>{g.title} <small>({shown.length})</small></summary>
            <ul className="plain">
              {shown.map((o) => (
                <li key={o.name}><button className={`link${chosen?.name === o.name ? " on" : ""}`} onClick={() => (o.reference ? (setChosen(null), ask(o)) : setChosen(o))} title={o.reference ? "Compares two images: asks which is the second" : undefined}>{o.name}{o.reference ? "…" : ""}</button></li>
              ))}
            </ul>
          </details>
        ) : null;
      })}
      <h3>Your own code</h3>
      <p className="muted">Write Python with ndl and NumPy, or let the assistant propose it: you read the code, and Apply runs it.</p>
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
