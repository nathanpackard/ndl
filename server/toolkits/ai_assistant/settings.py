"""The person's AI settings, kept in a file of the app's choosing and shown in the panel (⚙). Standard library only.

    Assistant(..., settings=Settings(lambda: folder / "ai-settings.json",
                                     categories={"small": "Small fixes", "rewrite": "Rewriting"},
                                     interactive={"small": "do"}, unattended={"rewrite": "ask"},
                                     uses={"chat": "Conversations", "unattended": "Working through the backlog alone"}))

It is WritingBuddy's way, for every app: for each kind of change, whether the assistant applies it without a card ("do"),
asks first ("ask") or, working alone, never does it ("never"); which model does each kind of work; whether it may suggest
another model; whether it carries on by itself after a usage limit; and a cost cap per task for work done alone.
The assistant follows them as they change (nothing to restart).
"""

import json
from pathlib import Path
from typing import Callable

INTERACTIVE = ("do", "ask")
UNATTENDED = ("do", "ask", "never")
TOLD = ("context", "news", "actions")  # what the person can switch off in what each message carries (the rest is the assistant's own)
LIMITS = {"max_per_run": (1, 50, int), "budget_per_task": (0.25, 50.0, float)}


def as_path(p):
    """A file of this computer, or one in a granted folder (an app in a sandbox: the contexts toolkit's `Folder`, which acts as a `Path` does)."""
    return p if hasattr(p, "with_name") and hasattr(p, "read_text") and not isinstance(p, (str, Path)) else Path(p)


class Settings:
    def __init__(self, file: Callable[[], Path], categories: dict = None, interactive: dict = None, unattended: dict = None,
                 uses: dict = None, suggest_models=True, auto_continue=True, ask_first=True, max_per_run=5, budget_per_task=3.0):
        self.file = file
        self.categories = dict(categories or {})
        self.uses = dict(uses or {})
        self.defaults = {
            "interactive": {k: (interactive or {}).get(k, "ask") for k in self.categories},
            "unattended": {k: (unattended or {}).get(k, "ask") for k in self.categories},
            "models": {},   # use -> a model id; unset means the app's own preference
            "suggest_models": bool(suggest_models), "auto_continue": bool(auto_continue), "ask_first": bool(ask_first),
            "max_per_run": int(max_per_run), "budget_per_task": float(budget_per_task),
            "told": {k: True for k in TOLD},
        }

    def load(self):
        try:
            saved = json.loads(as_path(self.file()).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            saved = {}
        if not isinstance(saved, dict):
            saved = {}
        out = json.loads(json.dumps(self.defaults))
        for group, allowed in (("interactive", INTERACTIVE), ("unattended", UNATTENDED)):
            for k, v in (saved.get(group) or {}).items():
                if k in self.categories and v in allowed:
                    out[group][k] = v
        out["models"] = {k: v for k, v in (saved.get("models") or {}).items() if k in self.uses and isinstance(v, str) and v}
        for k in ("suggest_models", "auto_continue", "ask_first"):
            if isinstance(saved.get(k), bool):
                out[k] = saved[k]
        for k, (low, high, kind) in LIMITS.items():
            if isinstance(saved.get(k), (int, float)) and not isinstance(saved.get(k), bool):
                out[k] = max(low, min(high, kind(saved[k])))
        out["told"].update({k: v for k, v in (saved.get("told") or {}).items() if k in TOLD and isinstance(v, bool)})
        return out

    def save(self, new, known_models=None):
        """Keep what's valid in `new` (a partial change is fine); `known_models` are the ids a model may be set to."""
        s = self.load()
        for group, allowed in (("interactive", INTERACTIVE), ("unattended", UNATTENDED)):
            for k, v in ((new or {}).get(group) or {}).items():
                if k in self.categories and v in allowed:
                    s[group][k] = v
        for k, v in ((new or {}).get("models") or {}).items():
            if k in self.uses and (v == "" or known_models is None or v in known_models):
                if v:
                    s["models"][k] = v
                else:
                    s["models"].pop(k, None)
        for k in ("suggest_models", "auto_continue", "ask_first"):
            if k in (new or {}):
                s[k] = bool(new[k])
        for k, (low, high, kind) in LIMITS.items():
            if k in (new or {}):
                s[k] = max(low, min(high, kind(new[k])))
        s["told"].update({k: bool(v) for k, v in ((new or {}).get("told") or {}).items() if k in TOLD})
        f = as_path(self.file())
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(s, indent=1) + "\n", encoding="utf-8")
        return s

    def explicit_told(self):
        """The parts of what a message carries that the person has set themselves (the rest is the creator's or the default)."""
        try:
            saved = json.loads(as_path(self.file()).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}
        told = saved.get("told") if isinstance(saved, dict) else None
        return {k: v for k, v in (told or {}).items() if k in TOLD and isinstance(v, bool)} if isinstance(told, dict) else {}

    # what the assistant asks while it works
    def setting(self, category, mode, unattended=False):
        s = self.load()
        return s["unattended" if unattended else "interactive"].get(category, "ask")

    def label(self, category):
        return self.categories.get(category, category)

    def model_for(self, mode):
        return self.load()["models"].get(mode, "")
