"""One question to a model on this computer: no conversation, no tools. The answer can be made to fit a schema, and pictures can come with it.

    from .toolkits.ai_assistant import ask

    plan = ask.ask("Plan two shots about a kite.", system="You plan films.", schema={"type": "object", ...})     # a dict that fits the schema
    said = ask.ask("What is this?", images=[Path("photo.png")], vision=True)                                    # text

For work a program does in steps (a script, then a cast, then the shots), where each step needs an answer in a known shape. The model is on this
computer (Ollama), asked through Bugalug's gateway when the app has one (`BUGALUG_AI_URL`), so the app holds no key and the host's rules apply.
`keep_alive` defaults to 0: the model leaves the graphics card when it has answered, because the next step is usually a picture. Standard library only.
"""
import base64
import json
import time
from pathlib import Path

from . import ollama

MAX_IMAGE = 6 * 1024 * 1024         # the gateway takes 8 MB a request, and base64 grows a picture by a third


class Unanswered(Exception):
    """No model answered; the message is in plain words."""


_seeing = {"at": 0.0, "from": None, "models": []}


def models(vision=False):
    """The models here that can be asked: the likeliest first. With `vision`, only those that can look at a picture. [] when Ollama isn't running."""
    if not vision:
        return list(ollama.installed())
    if _seeing["from"] == ollama.server() and time.time() - _seeing["at"] < 60:
        return list(_seeing["models"])
    out = []
    try:
        names = [m["name"] for m in ollama.call("/api/tags", timeout=2)["models"]]
    except (OSError, ValueError, KeyError):
        names = []
    for name in names:
        if name.endswith("cloud"):
            continue
        try:
            if "vision" in ollama.call("/api/show", {"model": name}, timeout=5).get("capabilities", []):
                out.append(name)
        except (OSError, ValueError, AttributeError):
            continue
    out.sort(key=lambda n: next((i for i, p in enumerate(ollama.PREFERRED) if n.startswith(p)), len(ollama.PREFERRED)))
    _seeing.update({"at": time.time(), "from": ollama.server(), "models": out})
    return out


def _picture(item):
    data = item if isinstance(item, (bytes, bytearray)) else Path(item).read_bytes()
    if not data or len(data) > MAX_IMAGE:
        raise Unanswered("A picture is empty or too large to send (at most 6 MB).")
    return base64.b64encode(data).decode()


def pick(name=None, vision=False):
    """The model to ask: `name` if it is here (a plain refusal in words if not), else the likeliest one, or the likeliest that can see."""
    found = models(vision=vision)
    name = str(name or "")
    name = name[len(ollama.PROVIDER) + 1:] if name.startswith(ollama.PROVIDER + ":") else name
    if name:
        if name not in found and name not in models():
            raise Unanswered(f"There is no model called {name} here." + (f" Here: {', '.join(found)}." if found else ""))
        return name
    if not found:
        raise Unanswered("There is no model here that can " + ("look at a picture." if vision else "answer."))
    return found[0]


def ask(user, *, system="", schema=None, images=(), model=None, vision=False, timeout=900, keep_alive=0, attempts=2, say=None, options=None):
    """The model's answer: a dict (or list) that fits `schema` when one is given, else text. `images` are paths or bytes. `model` is a name, or
    "ollama:name", or None for the first suitable one (with `vision`, the first that can see). Tries `attempts` times; raises Unanswered after that.
    `say(text)` is told about a failed try. `options` are the model's own settings (`{"temperature": 0, "num_predict": 1500}`)."""
    name = pick(model, vision=vision or bool(images)) if not model else str(model).removeprefix(ollama.PROVIDER + ":")
    message = {"role": "user", "content": user}
    if images:
        message["images"] = [_picture(i) for i in images]
    body = {"model": name, "stream": False, "keep_alive": keep_alive, "think": "low" if name.startswith("gpt-oss") else False,
            "messages": ([{"role": "system", "content": system}] if system else []) + [message]}
    if schema is not None:
        body["format"] = schema
    if options:
        body["options"] = dict(options)
    last = ""
    for attempt in range(1, max(1, attempts) + 1):
        try:
            content = ollama.call("/api/chat", body, timeout=timeout)["message"]["content"]
            return json.loads(content) if schema is not None else content
        except (OSError, ValueError, KeyError, TypeError) as e:
            last = f"{type(e).__name__}: {e}"
            if say:
                say(f"The model {name} didn't answer (try {attempt}): {last}")
    raise Unanswered(f"The model {name} could not answer ({last}). Try another.")
