import { useCallback, useEffect, useState } from "react";
import { ago, capital, type ContextItem, type ContextList, contextsApi, plural, problem } from "./client";
import "./contexts.css";

export interface ContextLibraryProps {
  /** Called after the app switched to another context on its own (not under Bugalug). */
  onSwitched?: () => void;
}

// "My <noun>s": every one of the person's contexts in this app, and everything they do with them.
export function ContextLibrary({ onSwitched }: ContextLibraryProps) {
  const [view, setView] = useState<ContextList | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [showArchived, setShowArchived] = useState(false);
  const [form, setForm] = useState<"new" | "add" | "shared" | null>(null);

  const load = useCallback(async () => {
    const { data, error } = await contextsApi.GET("/api/contexts");
    if (error) setError(problem(error));
    else if (data) setView(data);
  }, []);
  useEffect(() => {
    load();
  }, [load]);

  const run = async <T,>(fn: () => Promise<{ data?: T; error?: unknown }>, ok?: (d: T) => void) => {
    setBusy(true);
    setError("");
    const { data, error } = await fn();
    setBusy(false);
    if (error) setError(problem(error));
    else if (data !== undefined && ok) ok(data);
    await load();
  };

  const open = (path: string) =>
    run(
      () => contextsApi.POST("/api/contexts/open", { body: { path } }),
      (r) => {
        if (r.redirect) window.location.href = r.redirect;
        else if (r.switched) (onSwitched ?? (() => window.location.reload()))();
      },
    );

  if (!view) return <div className="cx-page">{error ? <p className="cx-error">{error}</p> : <p className="cx-muted">Loading…</p>}</div>;
  const noun = view.noun;
  const items = view.items.filter((i) => showArchived || !i.archived);
  const archivedCount = view.items.filter((i) => i.archived).length;

  return (
    <div className="cx-page">
      <header className="cx-head">
        <h1>My {plural(noun)}</h1>
        <div className="cx-row">
          <button className="cx-primary" onClick={() => setForm(form === "new" ? null : "new")}>
            New {noun}
          </button>
          <button onClick={() => setForm(form === "add" ? null : "add")}>Add an existing folder</button>
          <button onClick={() => setForm(form === "shared" ? null : "shared")}>Get a shared one</button>
        </div>
      </header>
      {error && (
        <p className="cx-error" role="alert">
          {error}
        </p>
      )}
      {notice && (
        <p className="cx-notice" role="status">
          {notice}
        </p>
      )}
      {form === "new" && (
        <NewForm
          noun={noun}
          parent={view.parent}
          busy={busy}
          onCancel={() => setForm(null)}
          onCreate={(body) =>
            run(
              () => contextsApi.POST("/api/contexts", { body }),
              (made) => {
                setForm(null);
                setNotice(`Made “${made.title}” in ${made.path}.`);
              },
            )
          }
        />
      )}
      {form === "add" && <AddForm noun={noun} busy={busy} onCancel={() => setForm(null)} run={run} onDone={(t) => { setForm(null); setNotice(t); }} />}
      {form === "shared" && <SharedForm noun={noun} busy={busy} onCancel={() => setForm(null)} run={run} onDone={(t) => { setForm(null); setNotice(t); }} />}
      {items.length === 0 ? (
        <div className="cx-empty">
          <p>
            No {plural(noun)} yet. Start a new one, or add a folder you already have.
          </p>
        </div>
      ) : (
        <ul className="cx-grid">
          {items.map((i) => (
            <Card key={i.path} item={i} noun={noun} busy={busy} onOpen={() => open(i.path)} run={run} setNotice={setNotice} />
          ))}
        </ul>
      )}
      {archivedCount > 0 && (
        <button className="cx-link" onClick={() => setShowArchived(!showArchived)}>
          {showArchived ? "Hide" : "Show"} archived ({archivedCount})
        </button>
      )}
    </div>
  );
}

type Run = <T>(fn: () => Promise<{ data?: T; error?: unknown }>, ok?: (d: T) => void) => Promise<void>;

function NewForm({ noun, parent, busy, onCreate, onCancel }: { noun: string; parent: string; busy: boolean; onCreate: (b: { title: string; subtitle: string; author: string; parent: string }) => void; onCancel: () => void }) {
  const [title, setTitle] = useState("");
  const [subtitle, setSubtitle] = useState("");
  const [author, setAuthor] = useState("");
  const [where, setWhere] = useState(parent);
  return (
    <form
      className="cx-form"
      onSubmit={(e) => {
        e.preventDefault();
        onCreate({ title, subtitle, author, parent: where });
      }}
    >
      <h2>New {noun}</h2>
      <label>
        Title <input value={title} onChange={(e) => setTitle(e.target.value)} autoFocus required />
      </label>
      <label>
        Subtitle <span className="cx-muted">(optional)</span> <input value={subtitle} onChange={(e) => setSubtitle(e.target.value)} />
      </label>
      <label>
        Author <span className="cx-muted">(optional)</span> <input value={author} onChange={(e) => setAuthor(e.target.value)} />
      </label>
      <label>
        Where it's kept <input value={where} onChange={(e) => setWhere(e.target.value)} />
        <span className="cx-hint">A folder on this computer; the {noun} gets its own folder inside it, with its own history.</span>
      </label>
      <div className="cx-row">
        <button type="submit" className="cx-primary" disabled={busy || !title.trim()}>
          Make it
        </button>
        <button type="button" className="cx-link" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function SharedForm({ noun, busy, run, onDone, onCancel }: { noun: string; busy: boolean; run: Run; onDone: (t: string) => void; onCancel: () => void }) {
  const [address, setAddress] = useState("");
  return (
    <form
      className="cx-form"
      onSubmit={(e) => {
        e.preventDefault();
        run(
          () => contextsApi.POST("/api/contexts/import", { body: { address } }),
          (made) => onDone(`Got “${made.title}”, in ${made.path}.`),
        );
      }}
    >
      <h2>Get a shared {noun}</h2>
      <label>
        Its address <input value={address} onChange={(e) => setAddress(e.target.value)} placeholder="git@github.com:you/name.git" autoFocus required />
      </label>
      <div className="cx-row">
        <button type="submit" className="cx-primary" disabled={busy || !address.trim()}>
          {busy ? "Getting it…" : "Get it"}
        </button>
        <button type="button" className="cx-link" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function AddForm({ noun, busy, run, onDone, onCancel }: { noun: string; busy: boolean; run: Run; onDone: (t: string) => void; onCancel: () => void }) {
  const [path, setPath] = useState("");
  const [setup, setSetup] = useState<{ title: string } | null>(null);
  const [title, setTitle] = useState("");
  const add = (doSetup: boolean) =>
    run(
      () => contextsApi.POST("/api/contexts/add", { body: { path, setup: doSetup, title: doSetup ? title : undefined } }),
      (r) => {
        if (r.needs_setup) {
          setSetup({ title: r.title });
          setTitle(r.title);
        } else onDone(`Added “${r.title}”.`);
      },
    );
  return (
    <form
      className="cx-form"
      onSubmit={(e) => {
        e.preventDefault();
        add(!!setup);
      }}
    >
      <h2>Add an existing folder</h2>
      <label>
        Folder <input value={path} onChange={(e) => { setPath(e.target.value); setSetup(null); }} placeholder="/home/you/my-folder" autoFocus required />
      </label>
      {setup && (
        <>
          <p className="cx-notice">
            That folder isn't a {noun} yet. Set it up as one? Nothing in it is changed except a small settings folder, and (if it isn't already) it starts its own history.
          </p>
          <label>
            Title <input value={title} onChange={(e) => setTitle(e.target.value)} />
          </label>
        </>
      )}
      <div className="cx-row">
        <button type="submit" className="cx-primary" disabled={busy || !path.trim()}>
          {setup ? `Set it up as a ${noun}` : "Add it"}
        </button>
        <button type="button" className="cx-link" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function Card({ item, noun, busy, onOpen, run, setNotice }: { item: ContextItem; noun: string; busy: boolean; onOpen: () => void; run: Run; setNotice: (t: string) => void }) {
  const [mode, setMode] = useState<"" | "rename" | "version" | "trash">("");
  const [text, setText] = useState("");
  const body = { path: item.path };
  return (
    <li className={`cx-card${item.current ? " cx-current" : ""}${item.archived ? " cx-archived" : ""}${item.version_of ? " cx-version" : ""}`}>
      <div className="cx-card-main">
        <h3>{item.title}</h3>
        {item.subtitle && <p className="cx-sub">{item.subtitle}</p>}
        <p className="cx-meta">
          {item.author && <span>{item.author}</span>}
          {item.version_of && (
            <span title={`A version: ${item.ahead} saves of its own, ${item.behind} new in the original`}>
              version · {item.branch}
              {item.ahead || item.behind ? ` · +${item.ahead}/−${item.behind}` : ""}
            </span>
          )}
          {item.opened ? <span>opened {ago(item.opened)}</span> : <span>added {ago(item.added)}</span>}
          {!item.exists && <span className="cx-error">its folder is missing</span>}
        </p>
      </div>
      {mode === "rename" || mode === "version" ? (
        <form
          className="cx-inline"
          onSubmit={(e) => {
            e.preventDefault();
            if (mode === "rename") run(() => contextsApi.POST("/api/contexts/rename", { body: { ...body, title: text } }));
            else run(() => contextsApi.POST("/api/contexts/version", { body: { ...body, name: text } }), (v) => setNotice(`Made the version “${v.title}”.`));
            setMode("");
          }}
        >
          <input aria-label={mode === "rename" ? "New title" : "Version name"} placeholder={mode === "version" ? "e.g. short edition" : ""} value={text} onChange={(e) => setText(e.target.value)} autoFocus />
          <button type="submit" className="cx-primary" disabled={busy || !text.trim()}>
            {mode === "rename" ? "Rename" : "Make version"}
          </button>
          <button type="button" className="cx-link" onClick={() => setMode("")}>
            Cancel
          </button>
        </form>
      ) : mode === "trash" ? (
        <div className="cx-row">
          <span>Move “{item.title}” to the trash? Its folder is kept, not erased.</span>
          <button className="cx-danger" disabled={busy} onClick={() => run(() => contextsApi.POST("/api/contexts/trash", { body }), (r) => setNotice(r.message))}>
            Move to trash
          </button>
          <button className="cx-link" onClick={() => setMode("")}>
            Keep it
          </button>
        </div>
      ) : (
        <div className="cx-row">
          {item.current ? (
            <span className="cx-badge">Open now</span>
          ) : (
            <button className="cx-primary" disabled={busy || !item.exists} onClick={onOpen}>
              Open
            </button>
          )}
          <button disabled={!item.exists} onClick={() => { setText(item.title); setMode("rename"); }}>
            Rename
          </button>
          <button disabled={!item.exists || !item.branch} title={item.branch ? "A branch of it, in its own folder beside it" : `This ${noun} isn't kept in git`} onClick={() => { setText(""); setMode("version"); }}>
            New version
          </button>
          <button disabled={busy || !item.exists} onClick={() => run(() => contextsApi.POST("/api/contexts/duplicate", { body }), (d) => setNotice(`Made a separate copy: “${d.title}”.`))}>
            Duplicate
          </button>
          <button disabled={busy} onClick={() => run(() => contextsApi.POST("/api/contexts/archive", { body: { ...body, archived: !item.archived } }))}>
            {item.archived ? "Unarchive" : "Archive"}
          </button>
          {!item.current && (
            <button className="cx-link" onClick={() => setMode("trash")}>
              {capital("trash")}…
            </button>
          )}
        </div>
      )}
    </li>
  );
}
