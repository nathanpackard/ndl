"""Coding models on the computer Bugalug runs on (Ollama): free, private, no account.

They run in the agent loop beside this file (loop.py; Bugalug's bugalug/agent.py loads it) like any other provider, so they have the same tools,
the same instructions and the same gate, and every change is checked and undoable as usual. Standard library only;
Ollama is optional.
"""
import asyncio
import contextlib
import json
import os
import re
import socket
import threading
import time
import urllib.request
from pathlib import Path

from . import loop as agent

try:
    import fcntl
except ImportError:  # no shared queue for the graphics card where there's no flock
    fcntl = None

PROVIDER = "ollama"
# How long a call may be silent before it is given up as stuck: before the first piece comes (a large prompt, and a model that
# must first be loaded, take long) and between pieces (a thinking model sends pieces all the while).
FIRST_SECONDS = float(os.environ.get("BUGALUG_OLLAMA_FIRST", 300))
IDLE_SECONDS = float(os.environ.get("BUGALUG_OLLAMA_IDLE", 120))
# How much a model holds at once. Ollama's own default is far too small for instructions, tools and files (it
# silently drops the start); more needs more memory.
CONTEXT = 65536
# Best first, for when no model has been chosen. Small models make poor coders.
PREFERRED = ("qwen4", "qwen3.8", "gemma4", "gpt-oss")


def server():
    if agent.gateway():  # an app asks the models on this computer through Bugalug's gateway too
        return agent.gateway() + "/local"
    return os.environ.get("BUGALUG_OLLAMA") or "http://127.0.0.1:11434"


def call(path, body=None, timeout=5):
    request = urllib.request.Request(server() + path, None if body is None else json.dumps(body).encode(),
                                     {"Content-Type": "application/json", **agent.gateway_headers(server())})
    with urllib.request.urlopen(request, timeout=timeout) as r:
        return json.load(r)


def unload_all(base=None):
    """Ask this computer's model server to let go of every model it has loaded (they load again when next asked for), so a media job has the card to
    itself. Not a model call: no text is generated. Returns the names it asked about; best effort ([] when the server isn't there). The one place
    the core reaches the server's unload; media asks here while it is running a job the scheduler has admitted."""
    base = (base or server()).rstrip("/")
    headers = {"Content-Type": "application/json", **agent.gateway_headers(base)}
    try:
        with urllib.request.urlopen(urllib.request.Request(base + "/api/ps", None, headers), timeout=5) as r:
            loaded = [m["name"] for m in json.loads(r.read()).get("models", [])]
        for name in loaded:
            urllib.request.urlopen(urllib.request.Request(base + "/api/generate", json.dumps({"model": name, "keep_alive": 0}).encode(), headers), timeout=30).read()
        return loaded
    except (OSError, ValueError, KeyError, TypeError):
        return []


_listed = {"at": 0.0, "from": None, "models": []}
_tools = {}  # name → can it call tools (a coding assistant is nothing without them)
_abilities = {}  # name → what /api/show says it can do: {"tools", "vision", "long", ...}
LONG = 32768     # a context at least this many tokens is "long" (a whole chapter, or a film's script, at once)


def abilities(name):
    """What a model here can do, from what Ollama says of it: "tools", "vision", "embedding" (as it names them), and "long" for a context
    of at least `LONG` tokens. Empty when Ollama can't say."""
    if name not in _abilities:
        try:
            shown = call("/api/show", {"model": name})
        except (OSError, ValueError):
            return frozenset()
        found = set(shown.get("capabilities", []))
        if any(k.endswith(".context_length") and isinstance(v, int) and v >= LONG for k, v in (shown.get("model_info") or {}).items()):
            found.add("long")
        _abilities[name] = frozenset(found)
        _tools[name] = "tools" in found
    return _abilities[name]


def installed():
    """The models here that can use tools, the likeliest coders first. [] when Ollama isn't running."""
    if _listed["from"] == server() and time.time() - _listed["at"] < 15:
        return _listed["models"]
    try:
        names = [m["name"] for m in call("/api/tags", timeout=2)["models"]]
    except (OSError, ValueError, KeyError):
        names = []
    models = []
    for name in names:
        if name.endswith("cloud"):
            continue  # runs on Ollama's servers, not here
        if "/" in name and name.split("/", 1)[1] in names:
            continue  # a program's own copy ("its-name/model") of a model that's listed already
        if name not in _tools and not abilities(name):
            continue
        if _tools.get(name):
            models.append(name)
    models.sort(key=lambda n: next((i for i, p in enumerate(PREFERRED) if n.startswith(p)), len(PREFERRED)))
    _listed.update({"at": time.time(), "from": server(), "models": models})
    return models


def is_local(model):
    return str(model or "").startswith(PROVIDER + ":") and len(str(model)) > len(PROVIDER) + 1


def short(model):
    """'ollama:qwen4:35b-a3b-q4_K_M' → 'qwen4 35b'"""
    name = model.removeprefix(PROVIDER + ":").split("/")[-1]
    return re.sub(r"-(a\d+b|it|q\d).*$", "", name).replace(":latest", "").replace(":", " ")


def choices():
    """For the model menu: id → (name, what it means)."""
    return {f"{PROVIDER}:{m}": (f"{short(m)} (this computer)", "Free and private, on this computer; slower, and "
                                "less able than the large online models") for m in installed()}


class Ollama:
    """A model served by Ollama, as a provider of Bugalug's agent loop (its own API, which lets the context size
    be asked for)."""

    def __init__(self, model, think=None):
        self.model, self.think = model, think  # think: None leaves it to the model
        self.on_text = None  # set to hear the answer as it's written
        self.on_thinking = None  # set to know the model is thinking (its thinking isn't shown, only that it goes on)

    def body(self, system, messages, tools):
        out, names = [{"role": "system", "content": system}], {}
        for msg in messages:
            content = msg.get("content", "")
            if not isinstance(content, list):
                out.append({"role": msg["role"], "content": content})
            elif msg["role"] == "assistant":
                calls = [b for b in content if b.get("type") == "tool_use"]
                names.update({b["id"]: b["name"] for b in calls})
                text = "\n".join(b["text"] for b in content if b.get("type") == "text" and b.get("text"))
                out.append({"role": "assistant", "content": text, **({"tool_calls": [
                    {"function": {"name": b["name"], "arguments": b.get("input") or {}}} for b in calls]} if calls else {})})
            else:
                for b in content:
                    if b.get("type") == "tool_result":
                        out.append({"role": "tool", "tool_name": names.get(b["tool_use_id"], ""),
                                    "content": b.get("content") or ""})
                    elif b.get("type") == "text":
                        out.append({"role": "user", "content": b["text"]})
        return {"model": self.model, "messages": out, "stream": False, "options": {"num_ctx": CONTEXT},
                **({} if self.think is None else {"think": self.think}),
                **({"tools": [{"type": "function", "function": {
                    "name": t["name"], "description": t["description"], "parameters": t["input_schema"]}}
                    for t in tools]} if tools else {})}

    async def complete(self, system, messages, tools):
        body = self.body(system, messages, tools)
        url = f"{server()}/api/chat"
        running = asyncio.get_running_loop()
        if self.on_text:
            stop, link = threading.Event(), {"response": None, "alive": time.monotonic(), "lines": 0}
            work = asyncio.ensure_future(asyncio.to_thread(self._stream, url, body, running, stop, link))
            try:
                while True:
                    done, _ = await asyncio.wait({work}, timeout=min(1.0, IDLE_SECONDS))
                    if done:
                        break
                    limit = IDLE_SECONDS if link["lines"] else FIRST_SECONDS
                    if time.monotonic() - link["alive"] > limit:
                        raise agent.StalledError(f"The model on this computer stopped answering (nothing for {int(limit)} seconds)")
                data = work.result()
            finally:
                stop.set()  # also when the turn is stopped, or the call is given up: closing the connection stops the model
                self._close(link)
                work.add_done_callback(lambda w: w.cancelled() or w.exception())   # (what the dropped read says is not news)
        else:
            data = await asyncio.to_thread(agent._post, url, body, {}, timeout=3600)  # a slow computer takes a long time
        return self.reply(data)

    @staticmethod
    def _close(link):
        answer = link.get("response")
        if answer is not None:
            try:   # (shut down first: a read another thread is blocked in then ends at once)
                answer.fp.raw._sock.shutdown(socket.SHUT_RDWR)
            except Exception:
                pass
            try:
                answer.close()   # Ollama sees the connection go, and stops generating
            except Exception:
                pass

    def _stream(self, url, body, running, stop, link=None):
        """The same answer, piece by piece: each piece of text goes to on_text, the whole comes back."""
        link = link if link is not None else {}
        request = urllib.request.Request(url, json.dumps({**body, "stream": True}).encode(),
                                         {"Content-Type": "application/json", **agent.gateway_headers(url)})
        words, calls, last = [], [], {}
        try:
            with urllib.request.urlopen(request, timeout=3600) as answer:
                link["response"] = answer
                if stop.is_set():
                    return {"message": {"content": "", "tool_calls": []}}
                for raw in answer:
                    link["alive"], link["lines"] = time.monotonic(), link.get("lines", 0) + 1
                    if stop.is_set():
                        break
                    last = json.loads(raw)
                    if last.get("error"):
                        raise agent.ProviderError(last["error"])
                    message = last.get("message") or {}
                    calls += message.get("tool_calls") or []
                    if message.get("thinking") and self.on_thinking:
                        running.call_soon_threadsafe(self.on_thinking)
                    if message.get("content"):
                        words.append(message["content"])
                        running.call_soon_threadsafe(self.on_text, message["content"])
        except (OSError, ValueError) as e:
            if stop.is_set():   # closed on purpose (stopped, or given up): nothing to report
                return {**last, "message": {"content": "".join(words), "tool_calls": calls}}
            raise agent.ProviderError(f"The model couldn't answer: {e}") from None
        return {**last, "message": {"content": "".join(words), "tool_calls": calls}}

    @staticmethod
    def reply(data):
        msg = data.get("message")
        if not msg:
            raise agent.ProviderError(data.get("error") or "Ollama gave no answer.")
        content = [{"type": "text", "text": msg["content"]}] if msg.get("content") else []
        for i, call_ in enumerate(msg.get("tool_calls") or []):
            f = call_.get("function") or {}
            args = f.get("arguments")
            content.append({"type": "tool_use", "id": call_.get("id") or f"local_{time.monotonic_ns()}_{i}",
                            "name": f.get("name", ""), "input": args if isinstance(args, dict) else {}})
        usage = {"input_tokens": data.get("prompt_eval_count", 0), "output_tokens": data.get("eval_count", 0)}
        return agent.Reply(content, "tool_use" if msg.get("tool_calls") else "end_turn", usage)


_card = {"holders": 0, "lock": None}
_card_mutex = threading.Lock()


@contextlib.contextmanager
def turn(model):
    """Hold the graphics card while a local model works, sharing the queue with other local AI programs that use
    the same lock file. Bugalug's own turns share the hold. Does nothing for an online model."""
    if not is_local(model) or fcntl is None:
        yield
        return
    with _card_mutex:
        if not _card["holders"]:
            path = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "llm/gpu.lock"
            path.parent.mkdir(parents=True, exist_ok=True)
            lock = path.open("w")
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                lock.close()
                raise RuntimeError("This computer is busy with another AI job. Send your message again when it "
                                   "finishes.") from None
            _card["lock"] = lock
        _card["holders"] += 1
    try:
        yield
    finally:
        with _card_mutex:
            _card["holders"] -= 1
            if not _card["holders"]:
                _card.pop("lock").close()
