// The person's own running work in this app, from the host's one scheduler: the assistant's turns and helpers, and the app's own jobs.
// Compact (one line a job, helpers indented under their turn) and a 44px Cancel on a phone. Nothing is shown when nothing is running.
import { useCallback, useEffect, useRef, useState } from "react";
import type { assistantClient } from "./client";
import type { components } from "./schema";

type Item = components["schemas"]["WorkItem"];
type Api = ReturnType<typeof assistantClient>;

const QUICK = 5000;  // while something runs (or the assistant is working)
const SLOW = 20000;  // otherwise: only to notice work another page started

const clock = (s: number) => (s < 60 ? `${Math.round(s)}s` : `${Math.floor(s / 60)}m ${Math.round(s % 60)}s`);

/** Parents first, each followed by its own helpers. */
export function ordered(jobs: Item[]): { job: Item; child: boolean }[] {
  const ids = new Set(jobs.map((j) => j.id));
  const roots = jobs.filter((j) => !j.parent || !ids.has(j.parent));
  return roots.flatMap((r) => [{ job: r, child: false }, ...jobs.filter((c) => c.parent === r.id).map((c) => ({ job: c, child: true }))]);
}

export function WorkList({ api, busy }: { api: Api; busy?: boolean }) {
  const [jobs, setJobs] = useState<Item[]>([]);
  const [error, setError] = useState("");
  const client = useRef(api);          // (a page may make its client afresh each time it draws: that must not restart the polling)
  client.current = api;
  const load = useCallback(async () => {
    const { data } = await client.current.GET("/api/assistant/work");
    if (data) setJobs(Array.isArray(data.jobs) ? data.jobs : []);
  }, []);
  useEffect(() => {
    let stop = false, timer: ReturnType<typeof setTimeout>;
    const tick = async () => {
      if (!document.hidden) await load().catch(() => undefined);
      if (!stop) timer = setTimeout(tick, jobs.length || busy ? QUICK : SLOW);
    };
    void tick();
    return () => { stop = true; clearTimeout(timer); };
  }, [load, jobs.length, busy]);
  if (!jobs.length) return null;
  return (
    <section className="ai-work" aria-label="Work in progress">
      {ordered(jobs).map(({ job, child }) => (
        <div key={job.id} className={`ai-job${child ? " ai-job-child" : ""}`}>
          <span className="ai-job-what">
            {job.what || job.kind}
            <span className="ai-muted ai-small"> · {job.state === "waiting" ? "waiting its turn" : `working ${clock(job.seconds)}`}{job.progress != null ? ` · ${Math.round(job.progress)}%` : ""}</span>
            {job.status && <span className="ai-muted ai-small ai-job-status"> {job.status}</span>}
          </span>
          {!child && (
            <button className="ai-job-cancel" aria-label={`Cancel ${job.what || job.kind}`}
              onClick={async () => {
                const { data } = await client.current.POST("/api/assistant/work/{job}/cancel", { params: { path: { job: job.id } } });
                setError(data?.ok === false ? data.message : "");
                await load();
              }}>
              Cancel
            </button>
          )}
        </div>
      ))}
      {error && <p className="ai-error ai-small" role="alert">{error}</p>}
    </section>
  );
}
