// The one compact line above the conversation: where the person is in the app (and the passage), and what they have listened to since
// their last message. The app gives the data (`contextBar`); the panel draws it, so every app's bar looks and works alike.
import { useId, useState } from "react";

export interface ContextBarData {
  /** Where they are (a section, a chapter, a shot): the collapsed line's first part. */
  section?: string;
  /** The passage they are responding to: shown two lines at a time, all of it on "more". */
  passage?: string;
  /** Given: the passage can be corrected in the panel (it is the app's to send). */
  onPassage?: (text: string) => void;
  /** Something new was heard (or seen, or done) since the last message. Without it there is no such part. */
  heard?: {
    sentences: number;
    /** How many separate stretches those were (shown when more than one). */
    stretches?: number;
    from?: string;
    to?: string;
    /** Whether it goes with the next message (default yes). */
    include?: boolean;
    /** A different noun than "sentences", e.g. "scenes". */
    unit?: string;
  };
  onInclude?: (include: boolean) => void;
  onClear?: () => void;
}

const plural = (n: number, unit: string) => `${n} ${n === 1 ? unit.replace(/s$/, "") : unit}`;

export function ContextBar({ bar }: { bar?: ContextBarData | null }) {
  const [open, setOpen] = useState(false);
  const [all, setAll] = useState(false);   // the whole passage, not two lines
  const id = useId();
  if (!bar) return null;
  const { section, passage = "", heard } = bar;
  if (!section && !passage.trim() && !heard) return null;
  const include = heard?.include !== false;
  const unit = heard?.unit ?? "sentences";
  const place = section ? `§ ${section}` : "Passage";
  const sum = heard ? `🎧 ${plural(heard.sentences, unit)} heard` : "";
  const range = heard?.from ? `§ ${heard.from}${heard.to && heard.to !== heard.from ? ` → § ${heard.to}` : ""}` : "";
  const detail = heard
    ? `Heard since your last message: ${range ? `${range} · ` : ""}${plural(heard.sentences, unit)}${heard.stretches && heard.stretches > 1 ? ` in ${heard.stretches} stretches` : ""}`
    : "";
  return (
    <div className="ai-ctx" data-open={open}>
      <button type="button" className="ai-ctx-line" aria-expanded={open} aria-controls={id}
        title="Where you are: sent with your message. Open it for the passage and what you listened to."
        onClick={() => setOpen((o) => !o)}>
        <span className="ai-ctx-place">{place}</span>
        {heard && <span className={`ai-ctx-heard${include ? "" : " ai-ctx-off"}`}> · {sum}{include ? "" : " (not sent)"}</span>}
        <span aria-hidden="true" className="ai-ctx-caret"> {open ? "▴" : "▾"}</span>
      </button>
      <div id={id} className="ai-ctx-detail" hidden={!open}>
        {passage.trim() !== "" || bar.onPassage ? (
          <div className="ai-ctx-passage">
            {all && bar.onPassage ? (
              <textarea aria-label="Passage you're responding to" value={passage} rows={4} onChange={(e) => bar.onPassage?.(e.target.value)} />
            ) : (
              <p className={all ? "" : "ai-ctx-clip"}>{passage}</p>
            )}
            <button type="button" className="ai-ctx-btn ai-link" aria-expanded={all} onClick={() => setAll((a) => !a)}>{all ? "less" : "more"}</button>
          </div>
        ) : null}
        {heard && (
          <div className="ai-ctx-listen">
            <span className="ai-ctx-text">{detail}</span>
            <button type="button" className="ai-ctx-btn ai-ctx-chip" aria-pressed={include} aria-label="Send what you heard with your next message"
              title="Send the text you listened to with your next message" onClick={() => bar.onInclude?.(!include)}>
              {include ? "✓ " : ""}include
            </button>
            <button type="button" className="ai-ctx-btn ai-ctx-x" aria-label="Forget what you heard so far" title="Forget what you've listened to so far" onClick={() => bar.onClear?.()}>✕</button>
          </div>
        )}
      </div>
    </div>
  );
}

/** The provider notice: whole the first time in a conversation and whenever the provider changes, then one tiny line (still naming where it goes). */
export function Notice({ sendsTo, whole }: { sendsTo: string; whole: boolean }) {
  const [asked, setAsked] = useState(false);
  if (!sendsTo) return null;
  const full = `What you discuss here is sent to ${sendsTo}.`;
  if (whole || asked) return <p className="ai-notice ai-muted" role="note">{full}</p>;
  return (
    <button type="button" className="ai-notice ai-notice-tiny ai-link" aria-label={full} title={full} onClick={() => setAsked(true)}>ⓘ Sent to {sendsTo}</button>
  );
}
