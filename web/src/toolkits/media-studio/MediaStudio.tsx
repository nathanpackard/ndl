// Make pictures, video and sound with the host computer's models, watch the jobs, and keep what they made.
// Shows nothing when this app has no media service; shows only what the creator left open.
import { useCallback, useEffect, useMemo, useState } from "react";
import { fileUrl, type Job, type MediaFile, type Model, type Overview, type SavedVoice, mediaApi } from "./client";
import "./media.css";

const KIND_NAMES: Record<string, string> = {
  image: "A picture", "image-edit": "Change a picture", "image-depth": "A depth map of a picture", "image-volume": "A 3D volume from a picture (relief)", "image-3d": "A real 3D volume from a picture", video: "A video from words", animate: "Bring a picture to life",
  continue: "Carry on a clip", assemble: "Put clips together", music: "Music", speech: "Speech", transcribe: "Words from speech", foley: "Sound for a clip",
};
const SETTING_NAMES: Record<string, string> = {
  seconds: "Seconds", seed: "Seed", width: "Width", height: "Height", overlap: "Overlap (seconds)", start: "Starts at (seconds)", at: "At (seconds)",
  volume: "Volume", fade_in: "Fade in (seconds)", fade_out: "Fade out (seconds)", loop: "Repeat to fill", language: "Language", format: "As", voice: "Voice", bpm: "Tempo (beats a minute)", key: "Key",
};
const said = (error: unknown): string => {
  const d = (error as { detail?: unknown } | undefined)?.detail;
  return typeof d === "string" ? d : "That didn't work.";
};

/** A file shown the way it plays: a picture, a video or a sound. Streams from the app's own files route. */
export function Preview({ id, kind, label }: { id: string; kind: string; label?: string }) {
  if (kind === "video") return <video className="ms-preview" src={fileUrl(id)} controls preload="metadata" aria-label={label ?? "video"} />;
  if (kind === "text" || kind === "data" || kind === "volume") return <a className="ms-preview" href={fileUrl(id)} target="_blank" rel="noreferrer">{label ?? "Read it"}</a>;
  if (kind === "audio") return <audio className="ms-preview" src={fileUrl(id)} controls preload="metadata" aria-label={label ?? "sound"} />;
  return <img className="ms-preview" src={fileUrl(id)} alt={label ?? "picture"} loading="lazy" />;
}

const range = (limit: (number | string)[]) => (typeof limit[0] === "number" ? ([limit[0], limit[1]] as [number, number]) : null);
const fewest = (n: number | number[]) => (Array.isArray(n) ? n[0] : n);
const most = (n: number | number[]) => (Array.isArray(n) ? n[1] : n);

export function MediaStudio() {
  const [offer, setOffer] = useState<Overview | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [files, setFiles] = useState<MediaFile[]>([]);
  const [voices, setVoices] = useState<SavedVoice[]>([]);
  const [voiceName, setVoiceName] = useState("");
  const [voiceFrom, setVoiceFrom] = useState("");
  const [agreed, setAgreed] = useState(false);
  const [kind, setKind] = useState("");
  const [model, setModel] = useState("");
  const [prompt, setPrompt] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const [chosen, setChosen] = useState<string[]>([]); // file ids, in the order picked
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const refreshFiles = useCallback(async () => {
    const { data } = await mediaApi.GET("/api/media/files");
    if (data) setFiles(data.files);
  }, []);
  const refreshVoices = useCallback(async () => {
    const { data } = await mediaApi.GET("/api/media/voices");
    if (data) setVoices(data.voices);
  }, []);
  const refreshJobs = useCallback(async () => {
    const { data } = await mediaApi.GET("/api/media/jobs");
    if (data) setJobs(data.jobs);
    return data?.jobs ?? [];
  }, []);

  useEffect(() => {
    mediaApi.GET("/api/media").then(({ data }) => {
      if (!data) return;
      setOffer(data);
      const first = data.models[0];
      if (first) {
        setKind(first.kinds[0]);
        setModel(first.model);
        refreshFiles();
        refreshJobs();
        if (data.can.includes("voices")) refreshVoices();
      }
    });
  }, [refreshFiles, refreshJobs, refreshVoices]);

  const working = jobs.some((j) => j.state === "queued" || j.state === "running");
  useEffect(() => {
    if (!working) return;
    const timer = setInterval(async () => {
      const now = await refreshJobs();
      if (!now.some((j) => j.state === "queued" || j.state === "running")) refreshFiles();
    }, 2000);
    return () => clearInterval(timer);
  }, [working, refreshJobs, refreshFiles]);

  const kinds = useMemo(() => [...new Set((offer?.models ?? []).flatMap((m) => m.kinds))], [offer]);
  const models = (offer?.models ?? []).filter((m) => m.kinds.includes(kind));
  const current: Model | undefined = models.find((m) => m.model === model) ?? models[0];
  if (!offer || !offer.models.length || !current) return null;

  const can = (what: string) => offer.can.includes(what);
  const types = Object.keys(current.inputs).flatMap((t) => t.split("|"));
  const takes = (f: MediaFile) => types.includes(f.kind);
  const named = voices.map((v): MediaFile => ({ id: v.id, kind: "audio", bytes: 0, source: "voice", made: v.made })); // (a saved voice is a sound a job may take)
  const picked = chosen
    .map((id) => files.find((f) => f.id === id) ?? named.find((f) => f.id === id))
    .filter((f): f is MediaFile => !!f && takes(f))
    .sort((a, b) => types.indexOf(a.kind) - types.indexOf(b.kind)); // (the kinds in the order the model lists them: its video first)
  const voiceOf = (id: string) => voices.find((v) => v.id === id);
  const needed = Object.values(current.inputs).reduce<number>((n, v) => n + fewest(v), 0);
  const ready = picked.length >= needed && picked.length <= Object.values(current.inputs).reduce<number>((n, v) => n + most(v), 0);

  const setting = (name: string, value: string) => setValues((v) => ({ ...v, [name]: value }));
  const listed = (name: string, i: number) => (values[`${name}#${i}`] ?? "");

  const submit = async () => {
    setError("");
    setBusy(true);
    const settings: Record<string, number | string | number[]> = {};
    for (const [name, limit] of Object.entries(current.limits)) {
      if (current.lists.includes(name)) {
        const row = picked.map((_, i) => listed(name, i));
        if (row.some((x) => x !== "")) settings[name] = row.map((x) => (x === "" ? defaults[name] ?? 0 : Number(x)));
      } else if (values[name] !== undefined && values[name] !== "") {
        settings[name] = range(limit) ? Number(values[name]) : values[name];
      }
    }
    const { error } = await mediaApi.POST("/api/media/jobs", {
      body: { kind, model: current.model, prompt: current.prompt_needed ? prompt : "", settings, inputs: picked.map((f) => f.id) },
    });
    setBusy(false);
    if (error) return setError(said(error));
    refreshJobs();
  };

  const upload = async (file: File | undefined) => {
    if (!file) return;
    setError("");
    const { data, error } = await mediaApi.POST("/api/media/files", {
      body: file as unknown as undefined,
      bodySerializer: (b) => b as unknown as BodyInit,
      headers: { "Content-Type": file.type || "application/octet-stream" },
    });
    if (error) return setError(said(error));
    await refreshFiles();
    if (data) setChosen((c) => [...c, data.id]);
  };

  const remove = async (id: string) => {
    const { error } = await mediaApi.POST("/api/media/files/{file_id}/delete", { params: { path: { file_id: id } } });
    if (error) return setError(said(error));
    setChosen((c) => c.filter((x) => x !== id));
    refreshFiles();
  };
  const stop = async (id: string) => {
    const { error } = await mediaApi.POST("/api/media/jobs/{job_id}/cancel", { params: { path: { job_id: id } } });
    if (error) setError(said(error));
    refreshJobs();
  };
  const saveVoice = async () => {
    setError("");
    const { error } = await mediaApi.POST("/api/media/voices", { body: { name: voiceName, source: voiceFrom, agreed } });
    if (error) return setError(said(error));
    setVoiceName("");
    setVoiceFrom("");
    setAgreed(false);
    refreshVoices();
  };
  const dropVoice = async (id: string) => {
    const { error } = await mediaApi.POST("/api/media/voices/{voice_id}/delete", { params: { path: { voice_id: id } } });
    if (error) return setError(said(error));
    setChosen((c) => c.filter((x) => x !== id));
    refreshVoices();
  };
  const toggle = (id: string) => setChosen((c) => (c.includes(id) ? c.filter((x) => x !== id) : [...c, id]));

  return (
    <section className="ms-panel" aria-label="Media studio">
      <div className="ms-card">
        <div className="ms-row">
          <label>
            Make{" "}
            <select value={kind} onChange={(e) => { setKind(e.target.value); setModel(""); setChosen([]); }}>
              {kinds.map((k) => <option key={k} value={k}>{KIND_NAMES[k] ?? k}</option>)}
            </select>
          </label>
          {models.length > 1 && (
            <label>
              with{" "}
              <select value={current.model} onChange={(e) => setModel(e.target.value)}>
                {models.map((m) => <option key={m.model}>{m.model}</option>)}
              </select>
            </label>
          )}
        </div>
        {current.terms && <p className="ms-muted">{current.terms}</p>}
        {current.prompt_needed && (
          <textarea rows={3} placeholder="Describe it" value={prompt} maxLength={current.prompt_max} onChange={(e) => setPrompt(e.target.value)} aria-label="Description" />
        )}
        {types.length > 0 && (
          <div className="ms-inputs">
            <span className="ms-muted">
              Needs {types.map((t) => `${fewest(current.inputs[t]) === most(current.inputs[t]) ? fewest(current.inputs[t]) : `${fewest(current.inputs[t])} to ${most(current.inputs[t])}`} ${t}`).join(" and ")}: tick them below
              {can("upload") ? " or bring your own." : "."}
            </span>
            {can("upload") && (
              <label className="ms-button">
                Bring a file
                <input type="file" accept="image/png,image/jpeg,audio/wav" hidden onChange={(e) => upload(e.target.files?.[0])} />
              </label>
            )}
            <ol className="ms-picked">{picked.map((f, i) => <li key={f.id}>{voiceOf(f.id)?.name ?? `${f.kind} ${i + 1}`}</li>)}</ol>
          </div>
        )}
        <div className="ms-settings">
          {Object.entries(current.limits).map(([name, limit]) => {
            const label = SETTING_NAMES[name] ?? name;
            const r = range(limit);
            if (current.lists.includes(name)) {
              return picked.length ? (
                <fieldset key={name}>
                  <legend>{label}</legend>
                  {picked.map((f, i) => (
                    <input key={f.id} type="number" aria-label={`${label}, ${f.kind} ${i + 1}`} min={r?.[0]} max={r?.[1]} step="any" placeholder={String(defaults[name] ?? 0)}
                      value={listed(name, i)} onChange={(e) => setting(`${name}#${i}`, e.target.value)} />
                  ))}
                </fieldset>
              ) : null;
            }
            return (
              <label key={name}>
                {label}{" "}
                {r ? (
                  <input type="number" min={r[0]} max={r[1]} step="any" value={values[name] ?? ""} placeholder={`${r[0]} to ${r[1]}`} onChange={(e) => setting(name, e.target.value)} />
                ) : (
                  <select value={values[name] ?? ""} onChange={(e) => setting(name, e.target.value)}>
                    <option value="">(default)</option>
                    {limit.map((c) => <option key={String(c)}>{String(c)}</option>)}
                  </select>
                )}
              </label>
            );
          })}
        </div>
        <div className="ms-row">
          <button type="button" onClick={submit} disabled={busy || !ready || (current.prompt_needed && !prompt.trim())}>Make it</button>
          {error && <span className="ms-error" role="alert">{error}</span>}
        </div>
      </div>

      {jobs.length > 0 && (
        <div className="ms-card">
          <h4>Jobs</h4>
          <ul className="ms-list">
            {jobs.map((j) => (
              <li key={j.id}>
                <div className="ms-row">
                  <span>{KIND_NAMES[j.kind] ?? j.kind} ({j.model})</span>
                  <span className={`ms-state ms-${j.state}`}>{j.state}</span>
                  {(j.state === "queued" || j.state === "running") && (
                    <>
                      <progress value={j.progress} max={1} aria-label="progress" />
                      {can("stop") && <button type="button" onClick={() => stop(j.id)}>Stop</button>}
                    </>
                  )}
                </div>
                {j.message && <div className={j.state === "failed" ? "ms-error" : "ms-muted"}>{j.message}</div>}
                {j.state === "done" && j.has_result && (
                  <button type="button" onClick={() => toggle(j.id)} aria-pressed={chosen.includes(j.id)}>{chosen.includes(j.id) ? "Using it" : "Use as an input"}</button>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {offer.can.includes("voices") && (
        <div className="ms-card">
          <h4>Voices <span className="ms-muted">(copied from a recording)</span></h4>
          {voices.length > 0 && (
            <ul className="ms-list">
              {voices.map((v) => (
                <li key={v.id} className="ms-row">
                  <span>{v.name}</span>
                  <span className="ms-muted">{Math.round(v.seconds)} seconds</span>
                  {types.includes("audio") && <label><input type="checkbox" checked={chosen.includes(v.id)} onChange={() => toggle(v.id)} aria-label={`Use the voice ${v.name}`} /> use</label>}
                  <button type="button" onClick={() => dropVoice(v.id)} aria-label={`Delete the voice ${v.name}`}>Delete</button>
                </li>
              ))}
            </ul>
          )}
          <div className="ms-row">
            <select value={voiceFrom} onChange={(e) => setVoiceFrom(e.target.value)} aria-label="Recording">
              <option value="">Pick a recording of 6 to 60 seconds</option>
              {files.filter((f) => f.kind === "audio").map((f, i) => <option key={f.id} value={f.id}>Sound {i + 1} ({f.source === "upload" ? "brought in" : "made"})</option>)}
            </select>
            <input value={voiceName} onChange={(e) => setVoiceName(e.target.value)} placeholder="Name this voice" maxLength={60} aria-label="Voice name" />
          </div>
          <label>
            <input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} /> The person this voice belongs to agreed to it being copied
          </label>
          <div className="ms-row">
            <button type="button" onClick={saveVoice} disabled={!agreed || !voiceFrom || !voiceName.trim()}>Save the voice</button>
          </div>
        </div>
      )}

      {files.length > 0 && (
        <div className="ms-card">
          <h4>Kept <span className="ms-muted">({Math.round(offer.used / 1048576)} of {Math.round(offer.most / 1048576)} MB)</span></h4>
          <ul className="ms-gallery">
            {files.map((f) => (
              <li key={f.id}>
                <Preview id={f.id} kind={f.kind} />
                <div className="ms-row">
                  <span className="ms-muted">{f.source === "upload" ? "brought in" : "made"}, {f.kind}</span>
                  {types.includes(f.kind) && (
                    <label><input type="checkbox" checked={chosen.includes(f.id)} onChange={() => toggle(f.id)} /> use</label>
                  )}
                  {can("delete") && <button type="button" onClick={() => remove(f.id)} aria-label={`Delete this ${f.kind}`}>Delete</button>}
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

const defaults: Record<string, number> = { volume: 1, start: 0, fade_in: 0, fade_out: 0, loop: 0 };
