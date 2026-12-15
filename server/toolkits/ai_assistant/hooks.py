"""The assistant's extension points: how an app (or Bugalug itself) plugs its own steps into a conversation
without the toolkit knowing anything about it. Standard library only.

    Assistant(..., extra_tools=[ExtraTool(...)], memory=Memory(...), trace=sink,
              on_edit=hook, after_turn=hook, before_request=check, on_usage=count)

  - **extra_tools**: tools of the app's own (a search, a service). The model sees them; every call still goes
    through the policy (`allowed_tools` or the policy's own decision), so a refused one never runs.
  - **memory**: `load(conv)` returns text told at the start of a conversation; `save(conv, summary)` runs when
    it ends.
  - **trace**: `sink(record)` is called with each step: `{"time", "conversation", "kind", ...}` where kind is
    "event" (everything the person sees) or "turn" (model, tokens, cost, seconds).
  - **on_edit(conv, tool, file, input)**: called once the policy has allowed an edit, before it happens. Return
    a reason (a string) to stop it; return nothing to let it through.
  - **after_turn(conv, turn)**: called when a turn has finished, before the person is told it's done. Returns
    a `Verdict`, or nothing. A verdict may add notes (told with the next message) and may ask for one more
    round right away (once).
  - **before_request()** / **on_usage(usage)**: around each request of a model that isn't Claude Code
    (a plan's limit: `before_request` may raise to stop; `on_usage` counts what was used).

Each hook may be a plain function or `async`. A hook that fails never breaks the conversation (except
`on_edit`, whose failure stops that one edit and says why).
"""

import inspect
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

ROUND_LIMIT = 1  # an after_turn hook can ask for this many more rounds in a turn


@dataclass
class Verdict:
    notes: list = field(default_factory=list)  # told to the assistant with its next message
    again: Optional[str] = None                # one more round, now, with this message
    shown: Optional[str] = None                # how that round appears in the conversation (default: the message)


@dataclass
class ExtraTool:
    name: str
    description: str
    input_schema: dict
    handler: Callable[[Any, dict], Any]        # (conversation, input) -> text for the model; sync or async

    def spec(self):
        return {"name": self.name, "description": self.description, "input_schema": self.input_schema}


@dataclass
class Memory:
    load: Callable[[Any], str] = lambda conv: ""
    save: Callable[[Any, str], Any] = lambda conv, summary: None


async def call(hook, *args):
    """Run a hook that may be a function or a coroutine function."""
    result = hook(*args)
    return await result if inspect.isawaitable(result) else result
