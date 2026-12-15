"""A guard on what an assistant writes into files: never a secret. Standard library only.

    kind = secret_in(edit_text("Edit", inp))     # "" or what it looks like ("an Anthropic key", "a private key", …)

The engine refuses an edit whose new text matches (`Assistant(guard_secrets=True)`, the default; `secret_patterns=`
adds the app's own), tells the person what kind of thing it was (never the secret itself) and tells the model.
"""

import re

PATTERNS = [
    ("an Anthropic key", r"sk-ant-[A-Za-z0-9_-]{20,}"),
    ("an OpenAI-style key", r"sk-[A-Za-z0-9]{32,}"),
    ("a Google API key", r"AIza[0-9A-Za-z_-]{30,}"),
    ("an AWS access key", r"AKIA[0-9A-Z]{16}"),
    ("a GitHub token", r"gh[pousr]_[A-Za-z0-9]{30,}"),
    ("a private key", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ("a password or token written in", r"(?i)\b(?:password|passwd|secret|api[_-]?key|token)\b\s*[:=]\s*[\"'][^\"'\s]{8,}[\"']"),
]
COMPILED = [(kind, re.compile(pattern)) for kind, pattern in PATTERNS]


def edit_text(tool, inp):
    """The new text an edit would write (Write's content, Edit's new_string, each of MultiEdit's)."""
    inp = inp or {}
    if tool == "Write":
        return inp.get("content") or ""
    if tool == "MultiEdit":
        return "\n".join(e.get("new_string") or "" for e in inp.get("edits") or [])
    return inp.get("new_string") or ""


def secret_in(text, extra=()):
    """What kind of secret `text` looks like ("" if none). `extra` is [(kind, regex)] from the app."""
    for kind, pattern in [*COMPILED, *((k, re.compile(p) if isinstance(p, str) else p) for k, p in extra)]:
        if pattern.search(text or ""):
            return kind
    return ""
