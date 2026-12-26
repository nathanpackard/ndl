// How the assistant proposes to do something: a block of JSON in its answer, which the user may apply.

export interface Action {
  name: string;
  /** What it does, for the model. */
  description: string;
  /** The values it needs: name -> what to put there. */
  fields: Record<string, string>;
  /** A sentence for the user saying what will happen, or an Error saying why the values are no good. */
  describe: (values: Record<string, unknown>) => string | Error;
  /** What exactly will run, when a sentence isn't enough (code, a command): shown in full above Apply. */
  preview?: (values: Record<string, unknown>) => string;
  run: (values: Record<string, unknown>) => Promise<void> | void;
  /** Proposals the framework checks: the problems with these values in plain words, or nothing when they are fine. May be async and
   *  may ask the app's server. While any remain the card shows them and Apply is switched off (see `allowApplyAnyway`). */
  validate?: (values: Record<string, unknown>) => Promise<string[] | null | undefined | void> | string[] | null | undefined | void;
  /** Let the person apply although `validate` found problems (a second button, "Apply anyway"). Default: they cannot. */
  allowApplyAnyway?: boolean;
  /** Run-time repair, off unless set: when Apply fails the card shows the plain error and the toolkit sends the error text (never data)
   *  back to the model for a corrected proposal, which arrives as a new card (never applied by itself). Bounded by the assistant's `apply_repair_rounds`. */
  onError?: "repair";
  /** Other things the card offers beside Apply, shown as links (for example "Edit first"). */
  secondary?: { label: string; run: (values: Record<string, unknown>) => Promise<void> | void }[];
}

export interface Proposal {
  action: Action;
  values: Record<string, unknown>;
  summary: string;
  preview?: string;
}

export function instructions(actions: Action[]): string {
  if (!actions.length) return "";
  const list = actions
    .map((a) => `- ${a.name}: ${a.description} Values: ${Object.entries(a.fields).map(([k, v]) => `"${k}" (${v})`).join(", ")}.`)
    .join("\n");
  return `\nYou can propose changes; the person decides whether to apply each one. To propose one, add a block exactly like
\`\`\`action
{"do": "NAME", "VALUE NAME": ...}
\`\`\`
Propose a change only when the person asks for something to be changed. A question gets an answer and no block.
Propose exactly what was asked, and never say it has been done. What you can propose:
${list}`;
}

const BLOCK = /```(?:action|json)?\s*(\{[\s\S]*?\})\s*```/g;

/** The words of an answer, the changes it proposes, and why any proposal couldn't be used. */
export function parseReply(text: string, actions: Action[]): { words: string; proposals: Proposal[]; problems: string[] } {
  const proposals: Proposal[] = [];
  const problems: string[] = [];
  const words = text.replace(BLOCK, (block, json: string) => {
    let found: Record<string, unknown>;
    try {
      found = JSON.parse(json);
    } catch {
      return block;
    }
    if (typeof found.do !== "string") return block; // some other JSON: leave it in the answer
    const { do: name, ...values } = found;
    const action = actions.find((a) => a.name === name);
    const summary = action ? action.describe(values) : new Error(`It can't do “${name}”.`);
    if (summary instanceof Error) problems.push(summary.message);
    else proposals.push({ action: action!, values, summary, preview: action!.preview?.(values) });
    return "";
  });
  return { words: words.trim(), proposals, problems };
}

const FENCED = /```(model|app-request)[ \t]*\n([\s\S]*?)```/g;

/** The assistant's suggestion of another model and its requests for a change to the app itself, taken out of an answer. */
export function parseBlocks(text: string): { words: string; models: { model: string; why: string }[]; requests: string[] } {
  const models: { model: string; why: string }[] = [], requests: string[] = [];
  const words = text.replace(FENCED, (_, kind: string, body: string) => {
    if (kind === "model") {
      const [first, ...why] = body.trim().split("\n");
      if (first?.trim()) models.push({ model: first.trim(), why: why.join(" ").trim() });
    } else if (body.trim()) requests.push(body.trim());
    return "";
  });
  return { words: words.trim(), models, requests };
}

const CHOICES = /```choices[ \t]*\n([\s\S]*?)```/;

/** An answer's words, and the options it offers the person as buttons. */
export function parseChoices(text: string): { words: string; choices: string[] } {
  const found = CHOICES.exec(text);
  if (!found) return { words: text, choices: [] };
  return { words: text.replace(CHOICES, "").trim(), choices: found[1].split("\n").map((l) => l.trim()).filter(Boolean) };
}
