# ai-assistant toolkit: notes for the coding assistant

An AI inside the app, for the person using it. It never changes the app's code. A pinned copy: never edit it;
Bugalug upgrades it. To AI-enable an app, wire both sides:

## Server

```python
from .toolkits.ai_assistant import Assistant, FilesPolicy, Records, router

def assistant_for(key):                      # one per film, book, … (or make a single Assistant)
    folder = find(key)                       # raise LookupError if there's no such one
    return Assistant(
        "my-app", workdir=lambda: folder, name="Assistant",
        records=Records(lambda: folder / ".assistant"),
        policy=FilesPolicy(root=lambda: folder, editable=lambda rel, mode: False),
        prompt=lambda conv: "You help with … Say what only you know about this app.",
        preferred=("ollama:", "claude:"),    # which model to start with, best first (the person can change it)
    )

app.include_router(router(assistant_for))
```

**In a sandbox** the project may be a `Folder` (the contexts toolkit's client for the person's data space), which file tools cannot open. Use
`place = on_folder(folder, key, app="my-app")` and pass `place.work` as `workdir` and `FilesPolicy(root=...)`, `Records(place.records)`,
`Settings(place.settings)`. On this computer it changes nothing.

## Page

```tsx
import { AssistantPanel } from "@toolkits/ai-assistant";
import { Dock } from "@toolkits/app-shell";  // or AppShell's `panes`
<Dock panes={[{ id: "assistant", label: "Assistant", icon: "🤖", content:
  <AssistantPanel contextId={key} context={() => words} actions={actions} suggestions={["…"]} /> }]} />
```

## The creator's choices

`bugalug.json` → `toolkits.ai-assistant.answers` (and `wishes`, in their words). Wire it to match:
models → `providers` ("on this computer" = `ollama`, "Claude login" = `claude`, "API keys" =
`anthropic`, `google`, `openai`); start → `preferred`; files → `features` without `"files"`, or `editable`
refusing everything, or `editable` for their files; team, choices → `features`; dock → `Dock` or not;
logs → `Records(logs=…)`.

- **Show cost** (`show_cost`, no unless asked): each answer's estimated cost under it. Record the answer; no code needed.

## What an app customizes

- **`prompt`, `name`, `preferred`, `providers`** (leave out a kind of model: `("ollama",)` keeps everything local).
- **`features`** (`"files"`, `"team"`, `"choices"`; all by default). Leave one out and it's neither offered to the
  AI nor shown. Actions, context, suggestions and `Dock` are opt-in by using them.
- **Look and layout** are the app's: set `--ai-fg`, `--ai-muted`, `--ai-line`, `--ai-accent`, `--ai-card`, and put
  the panel where it fits. How approving, undoing and choosing a model work stays the same in every app.
- **`policy`** decides everything it may do with files: reads only inside `workdir`; edits only where `editable`
  says; each edit's category (`classify`) and setting (`do` / `ask` / `never`). `before_edit` adds a rule.
  Its `allowed_tools` include the web by default: take them out when the material is private.
- **`context`** (page): what the person is looking at, in words. **`news`** (server): what happened since the
  last message.
- **`actions`** (page): what it may propose doing in the app. Each has `name`, `description`, `fields`,
  `describe(values)` (a sentence for the person, or an Error) and `run(values)`; `preview(values)` when they must see
  exactly what will run (code, a command). Nothing runs until Apply. Check
  every value in `describe`: it comes from a model.
- **The team**, in the context's own files: `CLAUDE.md`, `.claude/rules/`, `.claude/agents/`, `.claude/skills/`.

## Extension points (2.5)

Plug your own steps in with `Assistant(...)` arguments; never fork the engine (`server/hooks.py` has the details):

- `extra_tools=[ExtraTool(name, description, input_schema, handler)]`: tools of your own. List the name in the
  policy's `allowed_tools`, or the policy refuses it like any tool.
- `on_edit(conv, tool, file, input)`: runs once an edit is allowed, before it happens; return a reason to stop it.
- `after_turn(conv, turn)`: runs when a turn finishes, before "done"; return `Verdict(notes=[…], again="…")` to add
  notes for the next message or to ask for one more round (once).
- `memory=Memory(load, save)`, `trace=sink(record)`, `before_request()` / `on_usage(usage)` (other models only).
- `FilesPolicy(readable=lambda: [folders])`: more folders it may read (never change).

Every hook may be async, and a failing one never breaks the conversation (except `on_edit`, which stops that edit).

## Proposals the framework checks (2.61)

A smaller model proposes things that do not work. The framework, not the person, catches that:

- A proposal that fails its check is sent back to the model, in the same turn, with the exact problem
  (`repair_rounds`, default 2, 0 is off), before any card is shown. Each round is the audit event
  `assistant.repair` (action, round; no content) and its cost is in the turn's.
- If it is still wrong, the card shows the problem and Apply is off (`allowApplyAnyway: true` lets the person override).
- Write the check once, on the app's server, and use it twice: as `proposal_checks` (the repair loop) and from the
  action's `validate` (the card):

```python
def check_resize(values):                      # server: (values) -> list of problems, or nothing
    problems = []
    if values.get("shape") not in ("square", "wide"): problems.append("shape must be square or wide.")
    if not 16 <= int(values.get("size", 0)) <= 4096: problems.append("size must be between 16 and 4096.")
    return problems
assistant = Assistant(..., proposal_checks={"resize": check_resize}, repair_rounds=2)
```

```ts
const resize: Action = { name: "resize", description: "Resize the picture.", fields: { shape: "square or wide", size: "pixels" },
  describe: (v) => `Make it ${v.shape}, ${v.size} px`, run: (v) => api.resize(v),
  validate: async (v) => (await api.check("resize", v)).problems,       // asks the same server check
  secondary: [{ label: "Edit first", run: (v) => openEditor(v) }] };
```

- **When Apply fails at run time** (opt in with `onError: "repair"` on the action): the card shows the plain error, and the
  toolkit sends the error text (never data) back: "Applying that failed: <error>. Propose a corrected version, or tell the
  person plainly why it cannot work." The corrected proposal is a new card; the person still presses Apply. The server
  counts the rounds (`Assistant(apply_repair_rounds=1)`, 0 is off; the person's next message starts the count again) and
  records `assistant.repair` with `kind: "apply"`:

```ts
const convolve: Action = { name: "convolve", description: "Convolve two arrays.", fields: { code: "Python" },
  describe: () => "Run the convolution", run: (v) => api.runProgram(v.code),   // throws the program's error text
  validate: async (v) => (await api.check("convolve", v)).problems, onError: "repair" };
```

- **Prefer typed operations with named choices to free code**: a model can get "shape: square or wide" right far more
  often than a program. Offer free code only when nothing typed fits, and check it with `validate`.

## Grown from Bugalug's own assistant (2.6)

- Refused commands come with the way that works (`shell.command_hint`; `FilesPolicy(hints=[((names,), text)])` adds yours).
- `guard_secrets=True` (default) refuses edits that write a key, token or private key; `secret_patterns=[(label, regex)]` adds yours (`server/guard.py`).
- `report_style=True` (or your own text) asks for the What changed / Try it / Not checked report.
- Changing the model between turns says "Switched to X (from Y)" once.
- `Assistant.note(text)` tells the assistant something at its next message, even with no conversation open.
- `Assistant.page(cid, limit, before)` reads a long conversation a part at a time; `Records.list` is cached.

## Grown from the apps (2.7)

- `carry_on=True` resumes by itself after a limit resets. `allowance=Allowance(file, daily_usd, who=lambda conv: person)`
  caps a person's day (it counts what turns cost; turns on API or local models report tokens, not dollars).
- Plan steps arrive as `steps` events. `place=` names places in plain words. `watch=Watch(folder)` tells it what changed
  outside. `validate=fn(conv, files)` returns problems (a string or list) for one more round to fix.
- `await assistant.ask_readonly(question, root=…)` for one-shot jobs (a summary, a suggestion): looks, never changes.

## One look in every app (2.8)

Every app's assistant looks and works the same, so a person who knows one knows them all. Don't restyle it: set the
`--ai-*` colors and place the panel. The shared words and behaviour:

- Progress lines "↳ …" in plain words (`place=` names places; never paths or commands unless asked); refusals "↻ …".
- An edit is a card: "Change to <place>", the word diff, Approve edit / Decline, an optional note; settled as
  ✓ Approved / ✓ Applied (your settings) / ⏸ Held for your review / ✗ Declined, with Undo while it can be undone.
- Options come as buttons under the answer; the chosen one stays highlighted; messages sent while it works wait above the box.
- A usage limit shows a banner (when it resets, paused until then); `carry_on=True` resumes by itself.
- `suggest_models=True`, `app_requests=True`, `name_note=True` turn on the shared house rules (model suggestion, hand-off of
  app changes, one name); `FilesPolicy(fixed=…)` protects the app's own rules file.

## The person's AI settings (2.9)

`Assistant(settings=Settings(lambda: folder / "ai-settings.json", categories={...}, uses={...}))`: the panel then shows ⚙.
`categories` are the kinds of change the person decides about (your `FilesPolicy(classify=…)` returns one of these names);
`uses` are the kinds of work a model can be chosen for (your modes). The settings decide `policy.setting`, the model per
mode, `carry_on`, model suggestions and the cost cap for modes in `unattended_modes`; the file is read each time.

## Feedback (2.10)

`feedback=True` lets the assistant log a short note about a toolkit or Bugalug (`send_feedback`); it stays on this computer
(`~/.bugalug/feedback.jsonl`, read with `bugalug feedback`). Turn it on in every app so the standard improves from all of them.

## Questions as cards (2.11)

When the assistant asks with AskUserQuestion, the engine records a `question` event (cards of 2 to 6 options, never more than
4 questions) and tells the turn to stop and wait; the panel's `QuestionCard` answers with one click (or Send for several).
Nothing for an app to set up.

## Documents the app names (2.12)

`documents={"style": ("Style guide", "docs/style-guide.md")}` (or `{"style": "docs/style-guide.md"}`) lists files the assistant
works from. They show under Guidance, the person edits them there, and the assistant is told they exist. The toolkit never
decides what they say: a book's philosophy, a film's story bible, an app's rules are the app's own.

## The team view (2.13)

Helpers and skills are files in the context (`.claude/agents`, `.claude/skills`); the panel's Team view draws how they connect,
lists what looks wrong with advice and a one-click request for the assistant, takes a pasted skill (checked before saved) and
edits a helper from a form. Checks that are about one app's content (a book's comments, say) belong in that app, not here.

## Embeddings (2.50)

`from .toolkits.ai_assistant import embed`: `embed.embed(["text", …])` gives `.vectors` (one per text), `.engine` and `.dimensions`;
`embed.embed_images([path_or_bytes])` the same for pictures, and `embed.embed_images(texts=["a red kite"])` makes words into the pictures'
space (to find pictures by what they show). Always through this: never call Ollama, CLIP or a model library for embeddings in the app. The host
chooses the model, so store `engine` beside the vectors and embed again if it changes. Catch `embed.Unembedded` and show its message (its `code`
is `no_model` when this computer has no such model: pictures have none yet, so say that and carry on without them). Send the call from a thread
with the request's context (`asyncio.to_thread`). The host limits one call to 64 texts / 512 KB (16 pictures / 8 MB); the client already groups.

## The context bar (2.51)

Where the person is, the passage and what they listened to since their last message are one line above the conversation, drawn by the
toolkit: pass `contextBar` (see `ContextBarData`) and update it as things change. Don't put your own "Responding to…" blocks in
`slots.belowHeader` or write the provider notice yourself (it is the footer under the message box: whole the first time in a
conversation and when the provider changes, then tiny, always naming where the text goes).

## Work in the scheduler (2.52)

Nothing to wire. A turn is registered with Bugalug's one scheduler as a running `agent` job and each helper as a child of it (`server/jobs.py`:
`start`, `report`, `finish`, `mine`, `cancel`, over `/host/jobs`); the host keeps the list, the limits and who may see or cancel what. Never keep
a list of running work of your own, and never call the host's job routes by hand: use `jobs`. The panel shows the person's own running work with Cancel
(`WorkList`, 2.53); an app's own long work registers with `jobs.register(what, kind="app")` (2.55), reports with `report_now(status, percent)` (a `cancelled` answer means stop the work) and ends with `finish_now(state)`, and appears there; so an app needs no job list or cancel button of its own. Keep the job's `id` and `token` with the work (`jobs.resume` after a restart).

## Models and privacy

The person picks: their Claude login (the owner only, when they've turned it on), Anthropic, Google or OpenAI
keys (an app holds none: Bugalug's AI gateway adds them, `BUGALUG_AI_URL`), or Ollama. The panel says who receives what is said. Never give it the app's
code, other contexts or secrets. It answers only a page on this computer; a hosted app needs another arrangement.

## What the creator decides (not you, in the app's code)

The options on Bugalug's Toolkits page (name, look, models, features, what a message carries, what the people using the app may
change) are the creator's answers in `bugalug.json`; the toolkit reads them and only narrows what your code asked for. When a
creator asks for one of these, change the answer (`kit.configure`), don't hard-code it. Never show a creator option in the
app's own page. How and why: `docs/toolkit-configuration.md`.
