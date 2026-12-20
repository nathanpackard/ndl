"""A way for the assistant to tell Bugalug (and the toolkit's makers) what got in its way. Standard library only.

    Assistant(..., feedback=True)

Adds one tool, `send_feedback`: a short note about a toolkit or about Bugalug itself (something missing, confusing or
broken that the assistant ran into). It is only written to a file on this computer, ~/.bugalug/feedback.jsonl, which
Bugalug reads (`bugalug feedback`); nothing is sent anywhere. The note is the assistant's own words, capped in size, and
carries the app's id and the toolkit's version, never the conversation.
"""

import json
import time
from pathlib import Path

from .hooks import ExtraTool
from .rotate import rotate

NAME = "send_feedback"
MAX_CHARS = 1000
RULE = """If a toolkit or Bugalug itself got in your way (something missing, confusing or broken that you ran into), you may \\
call send_feedback once with a short, specific note: what you needed, what happened, and what would have helped. It is \\
logged on this computer for Bugalug's maker to read. Leave out anything personal about the person or their work."""


def file():
    from .engine import bugalug_home
    return bugalug_home() / "feedback.jsonl"


def tool(app, version):
    """The send_feedback tool for an app's assistant."""
    def send(conv, inp):
        about = inp.get("about") if inp.get("about") in ("toolkit", "bugalug") else "toolkit"
        text = " ".join(str(inp.get("what", "")).split())[:MAX_CHARS]
        if not text:
            return "Nothing to send: say what you needed or what got in your way."
        line = {"time": time.time(), "app": app, "toolkit": "ai-assistant", "version": version, "about": about, "what": text}
        f = file()
        f.parent.mkdir(parents=True, exist_ok=True)
        rotate(f)
        with f.open("a", encoding="utf-8") as out:
            out.write(json.dumps(line) + "\n")
        return "Thanks: your note was logged where Bugalug's maker can read it."
    return ExtraTool(NAME, "Tell Bugalug's maker about something missing, confusing or broken in a toolkit or in Bugalug.",
                     {"type": "object", "properties": {"about": {"type": "string", "enum": ["toolkit", "bugalug"]},
                                                       "what": {"type": "string", "maxLength": MAX_CHARS}},
                      "required": ["what"]}, send)
