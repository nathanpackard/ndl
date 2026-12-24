"""Embeddings through Bugalug's gateway: text (and pictures, when the host has a model for them) turned into vectors. An app never calls an engine
(Ollama, CLIP) itself: it asks the host by capability, and the host picks the model that is installed, lets the call wait its fair turn, and counts it.

    from .toolkits.ai_assistant import embed

    got = embed.embed(["a kite on a beach", "a ship at night"])        # Embedded(vectors=[[…], […]], engine="nomic-embed-text", dimensions=768, tokens=9)
    got.vectors[0]                                                       # one vector for each text, in order
    pics = embed.embed_images([Path("a.jpg"), photo_bytes])             # the same for pictures (the host refuses plainly when it has no picture model)
    query = embed.embed_images(texts=["a red kite"])                    # words made into the pictures' own space, to find pictures by what they show

Keep `engine` beside what you store: vectors of two different models are not comparable, so a changed `engine` means embedding again. Long lists
are sent in groups the host accepts. A refusal or failure raises `Unembedded` with words a person can read and a closed `code`: `no_gateway`,
`invalid`, `too_large`, `no_model` (nothing installed here can do it), `busy` (the computer's model is busy: try later), `limit` (what this
person may use is used up, or they have none), `failed`. Call it where the request's context is still there (`asyncio.to_thread`, not
`run_in_executor`: the ticket of the person behind the request goes with it). Standard library only.
"""
import base64
import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import loop as agent

GROUP_ITEMS = 64            # what the host takes in one call (bugalug/embeddings.py)
GROUP_BYTES = 400 * 1024
GROUP_PICTURES = 16
GROUP_PICTURE_BYTES = 6 * 1024 * 1024
CODES = {400: "invalid", 413: "too_large", 429: "limit", 503: "no_model", 403: "limit", 404: "no_model"}


class Unembedded(Exception):
    """The host did not make the vectors; the message is in plain words and `code` is one of the words in this file's docstring."""

    def __init__(self, message, code="failed"):
        super().__init__(message)
        self.message, self.code = message, code


@dataclass
class Embedded:
    vectors: list            # one list of floats for each input, in order
    engine: str              # the model that made them (keep it beside what you store)
    dimensions: int
    tokens: int = 0


def _post(path, body, timeout):
    base = agent.gateway()
    if not base:
        raise Unembedded("This app isn't connected to Bugalug, so it can't make embeddings.", "no_gateway")
    url = f"{base}/embeddings/{path}"
    request = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", **agent.gateway_headers(url)}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as r:
            out = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            said = json.load(e)["error"]
        except (ValueError, KeyError, TypeError):
            said = {}
        code = said.get("code") or CODES.get(e.code, "failed")
        raise Unembedded(said.get("message") or "Bugalug couldn't make the embeddings.", code) from None
    except (OSError, ValueError):
        raise Unembedded("Bugalug couldn't be reached just now.", "failed") from None
    vectors = out.get("embeddings") if isinstance(out, dict) else None
    if not isinstance(vectors, list):
        raise Unembedded("Bugalug's answer wasn't understood.", "failed")
    return out


def _groups(items, size, per_group, cost=len):
    group, total = [], 0
    for item in items:
        n = cost(item)
        if group and (len(group) >= per_group or total + n > size):
            yield group
            group, total = [], 0
        group.append(item)
        total += n
    if group:
        yield group


def _gather(parts, timeout):
    vectors, engine, tokens = [], "", 0
    for path, body in parts:
        out = _post(path, body, timeout)
        if engine and out.get("engine") != engine:
            raise Unembedded("The embedding model changed while this was being made. Try again.", "failed")
        engine = out.get("engine") or ""
        vectors += out["embeddings"]
        tokens += int((out.get("usage") or {}).get("input_tokens") or 0)
    return Embedded(vectors, engine, len(vectors[0]) if vectors else 0, tokens)


def embed(texts, *, timeout=120) -> Embedded:
    """Vectors for texts (a list, or one text), asked of the capability `embed-text`."""
    items = [texts] if isinstance(texts, str) else list(texts) if isinstance(texts, (list, tuple)) else []
    if not items or not all(isinstance(t, str) for t in items):
        raise Unembedded("Give a text, or a list of texts.", "invalid")
    return _gather((("text", {"model": "embed-text", "input": g}) for g in _groups(items, GROUP_BYTES, GROUP_ITEMS, lambda t: len(t.encode("utf-8")))), timeout)


def embed_images(images=(), texts=(), *, timeout=120) -> Embedded:
    """Vectors for pictures (paths or bytes), or for words (`texts`) made into the pictures' own space (to search pictures by what they show).
    Give one or the other. The host says plainly (`no_model`) when it has no picture model."""
    if bool(images) == bool(texts):
        raise Unembedded("Give pictures or texts, not both and not neither.", "invalid")
    if texts:
        items = [texts] if isinstance(texts, str) else list(texts)
        return _gather((("image", {"model": "embed-image", "texts": g}) for g in _groups(items, GROUP_BYTES, GROUP_ITEMS, lambda t: len(t.encode("utf-8")))), timeout)
    data = [bytes(i) if isinstance(i, (bytes, bytearray)) else Path(i).read_bytes() for i in images]
    return _gather((("image", {"model": "embed-image", "images": [base64.b64encode(d).decode() for d in g]})
                    for g in _groups(data, GROUP_PICTURE_BYTES, GROUP_PICTURES)), timeout)
