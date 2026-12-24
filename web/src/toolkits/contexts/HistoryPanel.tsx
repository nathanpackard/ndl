import { Fragment, useCallback, useEffect, useState } from "react";
import { ago, type Change, contextsApi, problem, type Version } from "./client";
import { unsentText } from "./useSharing";
import "./contexts.css";

export interface HistoryPanelProps {
  /** Show the app's own records (logs, the backlog) too. */
  showBookkeeping?: boolean;
  /** Called after anything that changes the files (save, undo, restore, discard). */
  onChanged?: () => void;
}

// Save & History in plain words: what's unsaved, save it, the saved versions, what changed, undo, restore.
export function HistoryPanel({ showBookkeeping = false, onChanged }: HistoryPanelProps) {
  const [unsaved, setUnsaved] = useState<Change[]>([]);
  const [versions, setVersions] = useState<Version[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  const [shown, setShown] = useState<{ title: string; diff: string } | null>(null);
  const [confirm, setConfirm] = useState<string>("");
  const [unsent, setUnsent] = useState(0);

  const load = useCallback(async () => {
    const { data, error } = await contextsApi.GET("/api/history");
    if (error) return setError(problem(error));
    if (data) {
      setUnsaved(data.unsaved);
      setVersions(data.versions);
    }
    const share = await contextsApi.GET("/api/sharing", { params: { query: { id: "" } } }); // no network: what's already known
    setUnsent(share.data?.address ? share.data.unsent : 0);
  }, []);
  useEffect(() => {
    load();
  }, [load]);

  const act = async (fn: () => Promise<{ data?: { message?: string; ref?: string | null }; error?: unknown }>, said?: string) => {
    setBusy(true);
    setError("");
    setConfirm("");
    const { data, error } = await fn();
    setBusy(false);
    if (error) setError(problem(error));
    else setNotice(data?.message || said || "");
    await load();
    onChanged?.();
  };
  const show = async (title: string, ref?: string, file?: string) => {
    const { data, error } = await contextsApi.GET("/api/history/diff", { params: { query: { ref, file } } });
    if (error) setError(problem(error));
    else setShown({ title, diff: data?.diff ?? "" });
  };

  const changes = unsaved.filter((c) => showBookkeeping || !c.bookkeeping);
  const saved = versions.filter((v) => showBookkeeping || !v.bookkeeping);
  return (
    <div className="cx-history">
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
      {unsent > 0 && <p className="cx-unsent">{unsentText(unsent)}</p>}
      <section>
        <h3>Unsaved {changes.length > 0 && <span className="cx-muted">({changes.length})</span>}</h3>
        {changes.length === 0 ? (
          <p className="cx-muted">Everything is saved.</p>
        ) : (
          <>
            <ul className="cx-files">
              {changes.map((c) => (
                <li key={c.file}>
                  <button className="cx-link" onClick={() => show(c.file, undefined, c.file)}>
                    {c.file}
                  </button>{" "}
                  <span className="cx-muted">{c.change}</span>{" "}
                  {confirm === `discard:${c.file}` ? (
                    <>
                      <button className="cx-danger" disabled={busy} onClick={() => act(() => contextsApi.POST("/api/history/discard", { body: { file: c.file } }), `Discarded the changes to ${c.file}.`)}>
                        Discard for good
                      </button>
                      <button className="cx-link" onClick={() => setConfirm("")}>
                        Keep
                      </button>
                    </>
                  ) : (
                    <button className="cx-link" onClick={() => setConfirm(`discard:${c.file}`)}>
                      Discard…
                    </button>
                  )}
                </li>
              ))}
            </ul>
            <form
              className="cx-row"
              onSubmit={(e) => {
                e.preventDefault();
                act(() => contextsApi.POST("/api/history/save", { body: { message } }), "Saved.").then(() => setMessage(""));
              }}
            >
              <input aria-label="What changed" placeholder="What changed (optional)" value={message} onChange={(e) => setMessage(e.target.value)} />
              <button type="submit" className="cx-primary" disabled={busy}>
                Save
              </button>
              <button type="button" onClick={() => show("Everything unsaved")}>
                See all changes
              </button>
            </form>
          </>
        )}
      </section>
      <section>
        <h3>Saved versions</h3>
        <ol className="cx-versions">
          {saved.map((v) => (
            <li key={v.ref}>
              <button className="cx-link" onClick={() => show(v.subject, v.ref)}>
                {v.subject}
              </button>{" "}
              <span className="cx-muted">
                {ago(v.time)} · {v.author}
              </span>
              <span className="cx-row">
                <button disabled={busy} onClick={() => act(() => contextsApi.POST("/api/history/undo", { body: { ref: v.ref } }))}>
                  Undo this
                </button>
                {confirm === `restore:${v.ref}` ? (
                  <>
                    <button className="cx-danger" disabled={busy} onClick={() => act(() => contextsApi.POST("/api/history/restore", { body: { ref: v.ref } }))}>
                      Go back to this
                    </button>
                    <button className="cx-link" onClick={() => setConfirm("")}>
                      Cancel
                    </button>
                  </>
                ) : (
                  <button onClick={() => setConfirm(`restore:${v.ref}`)}>Go back to this…</button>
                )}
              </span>
            </li>
          ))}
        </ol>
      </section>
      {shown && (
        <section className="cx-diff-box">
          <header className="cx-row">
            <h3>{shown.title}</h3>
            <button className="cx-link" onClick={() => setShown(null)}>
              Close
            </button>
          </header>
          <WordDiff text={shown.diff} />
        </section>
      )}
    </div>
  );
}

// A git word diff ("[-removed-]{+added+}") as readable text with the changes marked.
export function WordDiff({ text }: { text: string }) {
  if (!text.trim()) return <p className="cx-muted">No changes.</p>;
  const out: { file: string; lines: string[] }[] = [];
  for (const line of text.split("\n")) {
    const m = line.match(/^diff --git a\/(.+?) b\//);
    if (m) out.push({ file: m[1], lines: [] });
    else if (out.length && !/^(index |--- |\+\+\+ |new file|deleted file|similarity|rename )/.test(line)) {
      out[out.length - 1].lines.push(line.startsWith("@@") ? "…" : line);
    }
  }
  return (
    <div className="cx-diff">
      {out.map((f, n) => (
        <Fragment key={n}>
          <h4>{f.file}</h4>
          <pre>
            {f.lines.map((l, i) => (
              <Fragment key={i}>
                {l.split(/(\[-[\s\S]*?-\]|\{\+[\s\S]*?\+\})/).map((part, j) =>
                  part.startsWith("[-") && part.endsWith("-]") ? (
                    <del key={j}>{part.slice(2, -2)}</del>
                  ) : part.startsWith("{+") && part.endsWith("+}") ? (
                    <ins key={j}>{part.slice(2, -2)}</ins>
                  ) : (
                    <span key={j}>{part}</span>
                  ),
                )}
                {"\n"}
              </Fragment>
            ))}
          </pre>
        </Fragment>
      ))}
    </div>
  );
}
