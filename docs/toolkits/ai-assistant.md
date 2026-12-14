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

## Models and privacy

The person picks: their Claude login (the owner only, when they've turned it on), Anthropic, Google or OpenAI
keys from `~/.bugalug/secrets.json`, or Ollama. The panel says who receives what is said. Never give it the app's
code, other contexts or secrets. It answers only a page on this computer; a hosted app needs another arrangement.
