import { useCallback, useEffect, useState } from "react";
import { contextsApi as collabApi, problem, type CollabStatus } from "./client";
import "./collab.css";

export interface CollabBarProps {
  /** Called after catching up or publishing (the work changed). */
  onChanged?: () => void;
  /** What to call published work, e.g. "the book". */
  published?: string;
}

// Where this person stands: their own branch, what they haven't published, what others published since.
export function CollabBar({ onChanged, published = "the main version" }: CollabBarProps) {
  const [s, setS] = useState<CollabStatus | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const load = useCallback(async () => {
    const { data, error } = await collabApi.GET("/api/collab");
    if (error) setMessage(problem(error));
    else if (data) setS(data);
  }, []);
  useEffect(() => {
    load();
  }, [load]);
  const act = async (path: "/api/collab/join" | "/api/collab/catch-up" | "/api/collab/publish") => {
    setBusy(true);
    const { data, error } = await collabApi.POST(path);
    setBusy(false);
    if (error) setMessage(problem(error));
    else if (data && "message" in data) setMessage(data.message);
    await load();
    onChanged?.();
  };
  if (!s) return message ? <div className="gc-bar">{message}</div> : null;
  if (!s.mine)
    return (
      <div className="gc-bar">
        <span>Work on your own copy, and publish into {published} when it's ready.</span>
        <button disabled={busy} onClick={() => act("/api/collab/join")}>
          Start my copy
        </button>
      </div>
    );
  return (
    <div className="gc-bar" role="status">
      <span className="gc-where">
        Your copy <code>{s.mine}</code>
        {s.unpublished > 0 && <> · {s.unpublished} not published yet</>}
        {s.behind > 0 && <> · {s.behind} new from others</>}
      </span>
      {s.behind > 0 && (
        <button disabled={busy} onClick={() => act("/api/collab/catch-up")}>
          Catch up
        </button>
      )}
      {s.unpublished > 0 && (
        <button className="gc-primary" disabled={busy} onClick={() => act("/api/collab/publish")}>
          Publish into {published}
        </button>
      )}
      {message && <span className="gc-message">{message}</span>}
    </div>
  );
}
