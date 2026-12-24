// Sharing what's open: send my work, get others' changes, and when two people changed the same thing, choose.
import { GitHubSignIn } from "./GitHubSignIn";
import { useEffect, useState } from "react";
import { contextsApi, problem } from "./client";
import type { components } from "./schema";
import { nextStep, shareBadge, type Sharing, unsentText, useSharing } from "./useSharing";
import "./contexts.css";

type Result = components["schemas"]["ShareResult"];
type Clash = components["schemas"]["Clash"];
type Choice = components["schemas"]["Choice"];

export interface SharePanelProps {
  /** what's open, for an app that has several at once; leave out for the app's one context */
  id?: string;
  /** what people call it ("film", "book") */
  noun?: string;
  /** after others' changes arrived: load them */
  onChanged?: () => void;
  /** pass one when something else (a badge) watches the same sharing; else the panel watches by itself */
  sharing?: Sharing;
}

export function SharePanel(props: SharePanelProps) {
  return props.sharing ? <Panel {...props} sharing={props.sharing} /> : <Watching {...props} />;
}

function Watching(props: SharePanelProps) {
  return <Panel {...props} sharing={useSharing(props.id)} />;
}

/** The share panel as a side panel with its own news on the icon: drop it into app-shell's `panes`. */
export function useSharingPane(props: SharePanelProps & { intro?: string }) {
  const sharing = useSharing(props.id);
  return {
    id: "share",
    label: "Share",
    icon: "👥",
    badge: shareBadge(sharing.status),
    content: (
      <>
        <h2>Share</h2>
        {props.intro && <p className="cx-muted">{props.intro}</p>}
        <SharePanel {...props} sharing={sharing} />
      </>
    ),
  };
}

function Panel({ id = "", noun = "project", onChanged, sharing }: SharePanelProps & { sharing: Sharing }) {
  const { status, setStatus, look } = sharing;
  const [address, setAddress] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [clashes, setClashes] = useState<Clash[]>([]);
  const [theirs, setTheirs] = useState("");
  const [sending, setSending] = useState(false);
  const [choices, setChoices] = useState<Record<string, Choice>>({});
  const [moving, setMoving] = useState(false);

  useEffect(() => {
    setClashes([]);
    setMessage("");
    setMoving(false);
  }, [id]);
  useEffect(() => setAddress(status?.address ?? ""), [status?.address]);

  async function run(wanted: boolean, request: () => Promise<{ data?: Result; error?: unknown }>, doing: string) {
    setBusy(true);
    setSending(wanted);
    setMessage(doing);
    const { data, error } = await request();
    setBusy(false);
    if (!data) return setMessage(problem(error));
    setStatus(data.status);
    setMoving(false);
    setClashes(data.clashes);
    setTheirs(data.theirs);
    setChoices({});
    if (data.clashes.length) return setMessage(`You and someone else changed the same thing. Choose what to keep; nothing has changed yet.`);
    setMessage(data.sent ? "Sent." : data.changed ? "You have everyone's changes now." : "You already have everything.");
    if (data.changed) onChanged?.();
  }

  const send = () => run(true, () => contextsApi.POST("/api/sharing/send", { params: { query: { id } }, body: { address: address === status?.address ? "" : address } }), "Sending…");
  const get = () => run(false, () => contextsApi.POST("/api/sharing/get", { params: { query: { id } } }), "Getting changes…");
  const finish = () => run(sending, () => contextsApi.POST("/api/sharing/resolve", { params: { query: { id } }, body: { theirs, choices, send: sending } }), "Putting it together…");
  const choose = (file: string, choice: Choice) => setChoices((c) => ({ ...c, [file]: choice }));
  const ready = clashes.every((c) => choices[c.file]);
  async function setAuto(on: boolean) {
    const { data, error } = await contextsApi.POST("/api/sharing/settings", { params: { query: { id } }, body: { send_after_saving: on } });
    if (data) setStatus(data);
    else setMessage(problem(error));
  }

  if (!status) return <p className="cx-muted">{sharing.error || "Looking…"}</p>;
  const step = nextStep(status, noun);
  const act = step.act === "get" ? get : send;
  const editing = !status.address || moving;
  return (
    <div className="cx-share">
      {clashes.length === 0 && <p className="cx-next">{step.say}</p>}
      {status.address && status.unsent > 0 && <p className="cx-unsent">{unsentText(status.unsent)}</p>}
      {(editing || status.address.startsWith("https://github.com/")) && <GitHubSignIn onChange={look} />}
      {editing && (
        <label className="cx-field">
          Shared at
          <input value={address} placeholder="git@github.com:you/name.git" onChange={(e) => setAddress(e.target.value)} />
        </label>
      )}
      {clashes.length === 0 && (
        <div className="cx-row">
          {moving ? (
            <button className="cx-primary btn accent" disabled={busy || !address.trim()} onClick={send}>
              Share there
            </button>
          ) : (
            step.act && (
              <button className="cx-primary btn accent" disabled={busy || (step.act === "share" && !address.trim())} onClick={act}>
                {step.label}
              </button>
            )
          )}
          {!status.reachable && (
            <button className="btn" disabled={busy} onClick={look}>
              Try again
            </button>
          )}
        </div>
      )}
      {message && <p role="status">{message}</p>}
      {clashes.map((c) => (
        <Clashing key={c.file} clash={c} choice={choices[c.file]} onChoose={(x) => choose(c.file, x)} />
      ))}
      {clashes.length > 0 && (
        <button className="cx-primary btn accent" disabled={busy || !ready} onClick={finish}>
          Keep what I chose
        </button>
      )}
      {status.address && (
        <label className="cx-switch">
          <input type="checkbox" role="switch" checked={status.send_after_saving} onChange={(e) => setAuto(e.target.checked)} /> Send after saving
          <span className="cx-muted"> Saving also sends your work to the shared copy, so others see it; if it can't be sent, the save still happens.</span>
        </label>
      )}
      {status.address && (
        <p className="cx-muted cx-where">
          Shared at {status.address}{" "}
          <button className="cx-link link" onClick={() => setMoving(!moving)}>
            {moving ? "Keep it there" : "Change"}
          </button>
        </p>
      )}
    </div>
  );
}

function Clashing({ clash, choice, onChoose }: { clash: Clash; choice?: Choice; onChoose: (c: Choice) => void }) {
  const options: [Choice["keep"], string][] = [
    ["mine", clash.mine_deleted ? "Keep it deleted (mine)" : "Keep mine"],
    ["theirs", clash.theirs_deleted ? "Delete it (theirs)" : "Keep theirs"],
  ];
  if (!clash.mine_deleted && !clash.theirs_deleted) options.push(["both", "Keep both (theirs as a copy)"]);
  if (!clash.binary) options.push(["text", "Write it myself"]);
  const side = (label: string, text: string | null | undefined, deleted: boolean) => (
    <div>
      <b>{label}</b>
      <pre>{deleted ? "(deleted)" : clash.binary ? "(not text: it can't be shown here)" : text}</pre>
    </div>
  );
  return (
    <fieldset className="cx-clash">
      <legend>{clash.file}</legend>
      <div className="cx-sides">
        {side("Mine", clash.mine, clash.mine_deleted)}
        {side("Theirs", clash.theirs, clash.theirs_deleted)}
      </div>
      {options.map(([keep, label]) => (
        <label key={keep}>
          <input type="radio" name={clash.file} checked={choice?.keep === keep} onChange={() => onChoose(keep === "text" ? { keep, text: clash.mine ?? clash.theirs ?? "" } : { keep })} /> {label}
        </label>
      ))}
      {choice?.keep === "text" && <textarea aria-label={`What ${clash.file} should say`} rows={10} value={choice.text ?? ""} onChange={(e) => onChoose({ keep: "text", text: e.target.value })} />}
    </fieldset>
  );
}
