"""Bugalug's own agent loop: a conversation with any AI provider that can call tools, with every tool call
decided by the caller's gate. (Claude's Agent SDK runs its own loop, and only for Claude; this one is
provider-agnostic, so the coding assistant can run on Gemini, OpenAI or others with the same rules.)

    reply = await run(provider, system, messages, gate=can_use_tool, root=app_folder, on_event=show)

- **The tools** have the same names and inputs as Claude Code's (Read, Glob, Grep, Edit, Write, Bash, TodoWrite,
  AskUserQuestion), so the gate that decides them doesn't care which provider is asking. Paths are made absolute
  (inside `root`) before the gate sees them, so it judges where a call really reaches.
- **The gate** is `async gate(name, input, context)`, returning an allow (with `updated_input`) or a deny (with a
  `message`): exactly Claude's Agent SDK's `can_use_tool`. A denied call becomes an error the AI reads and works
  around; nothing runs that the gate didn't allow.
- **A provider** is an adapter with `async complete(system, messages, tools) -> Reply`. Messages use one neutral
  shape (a role and content blocks: text, tool_use, tool_result); each adapter turns them into its API's. Keys come
  from the caller (`key_for`), never from or into the conversation, and never into a command's environment.

Standard library only (adapters call their providers' HTTP APIs directly).
"""

import asyncio
import json
import os
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path

try:
    from ..app_server import caller                  # (the person behind this request: accounts-design.md section 2)
    caller_headers = caller.caller_headers
except ImportError:                                  # (this file used on its own)
    def caller_headers():
        return {}

SKIP = {".git", "node_modules", ".venv", "__pycache__", ".pytest_cache", "dist"}
MAX_OUT = 15000          # characters of a tool's result the AI sees (it can read on with offset/limit)
KEY_VARS = ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY")

TOOLS = [
    {"name": "Read", "description": "Read a file (with line numbers). Use offset/limit for long files.",
     "input_schema": {"type": "object", "properties": {"file_path": {"type": "string"}, "offset": {"type": "integer"},
                                                        "limit": {"type": "integer"}}, "required": ["file_path"]}},
    {"name": "Glob", "description": "Find files by name pattern, e.g. '**/*.py'.",
     "input_schema": {"type": "object", "properties": {"pattern": {"type": "string"}, "path": {"type": "string"}},
                      "required": ["pattern"]}},
    {"name": "Grep", "description": "Search file contents for a regular expression; returns file:line: text.",
     "input_schema": {"type": "object", "properties": {"pattern": {"type": "string"}, "path": {"type": "string"},
                                                        "glob": {"type": "string"}}, "required": ["pattern"]}},
    {"name": "Edit", "description": "Replace an exact piece of text in a file (unique unless replace_all).",
     "input_schema": {"type": "object", "properties": {"file_path": {"type": "string"}, "old_string": {"type": "string"},
                                                        "new_string": {"type": "string"}, "replace_all": {"type": "boolean"}},
                      "required": ["file_path", "old_string", "new_string"]}},
    {"name": "Write", "description": "Write a whole file (new, or replacing one you've read).",
     "input_schema": {"type": "object", "properties": {"file_path": {"type": "string"}, "content": {"type": "string"}},
                      "required": ["file_path", "content"]}},
    {"name": "Bash", "description": "Run an allowed command (the gate decides which). Say what it's for.",
     "input_schema": {"type": "object", "properties": {"command": {"type": "string"}, "description": {"type": "string"}},
                      "required": ["command"]}},
    {"name": "TodoWrite", "description": "Show your plan as steps: each {content, status: pending|in_progress|completed, activeForm}.",
     "input_schema": {"type": "object", "properties": {"todos": {"type": "array", "items": {"type": "object"}}},
                      "required": ["todos"]}},
    {"name": "AskUserQuestion", "description": "Ask the person a question with options (shown as a card they click).",
     "input_schema": {"type": "object", "properties": {"questions": {"type": "array", "items": {"type": "object"}}},
                      "required": ["questions"]}},
]

SYSTEM = """You are a careful software engineer working in the app's folder, which is your working directory: every tool and
command already runs there, so use paths relative to it and never cd. You have tools to read, search,
edit and write its files and to run the commands you're allowed. Work in small, checked steps: read before you
change, change only what's needed, and say plainly what you did."""


@dataclass
class Reply:
    content: list                      # neutral blocks: {"type": "text", "text"} or {"type": "tool_use", "id", "name", "input"}
    stop: str = "end_turn"
    usage: dict = field(default_factory=dict)


class ProviderError(Exception):
    """The provider refused or failed (a bad key, a limit, the network): said plainly."""


class RateLimitError(ProviderError):
    """The provider's rate limit was hit: `wait` seconds until it allows more (None: not said), or `daily` (the
    day's allowance, or the account's credit, is used up: waiting minutes won't help)."""

    def __init__(self, message, wait=None, daily=False):
        super().__init__(message)
        self.wait, self.daily = wait, daily


def google_limit(err):
    """Google's 429 as a RateLimitError: how long it says to wait (RetryInfo), and whether it's the daily limit."""
    delay = re.search(r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"', err)
    daily = bool(re.search(r"PerDay", err))
    return RateLimitError("Google's free daily limit is used up (it resets at midnight, Pacific time)" if daily
                          else "Google's limit per minute was reached", wait=float(delay.group(1)) if delay else None,
                          daily=daily)


def provider_limit(name, err):
    """The same things for every provider: a 429 as a RateLimitError (waiting the seconds it asks, from Retry-After),
    no credit left as a `daily` one (waiting won't help), a refused key as a plain ProviderError; or None."""
    after = re.search(r"retry-after:\s*(\d+(?:\.\d+)?)", err)
    wait = float(after.group(1)) if after else None
    if re.search(r"insufficient_quota|credit balance is too low", err):
        return RateLimitError(f"{name} says the account has no credit left (add some in its billing page)", daily=True)
    if err.startswith("429") or re.search(r"rate_limit|RESOURCE_EXHAUSTED", err):
        return RateLimitError(f"{name}'s rate limit was reached", wait=wait)
    if err.startswith(("401", "403")) or re.search(r"invalid_api_key|API_KEY_INVALID|authentication_error", err):
        return ProviderError(f"{name} didn't accept the API key: check it under AI account in Bugalug.")
    return None


# A rate limit per minute is waited out inside the turn (so it carries on, instead of starting again), as long as
# the provider asks; up to this long in all, in one turn.
RATE_WAIT_TOTAL = 300
RATE_WAIT_DEFAULT = 30


class StalledError(ProviderError):
    """The model stopped answering mid-call (nothing arrived for too long): the call was dropped, and a connection
    left open would only have kept the computer busy."""


class BusyError(ProviderError):
    """The provider stayed overloaded (5xx) through every retry: on its side, not the key's or the app's."""


# A provider's temporary trouble (overloaded, unavailable): waited out and tried again, these many seconds apart.
TRANSIENT = re.compile(r"^(500|502|503|504|529)\b|UNAVAILABLE|overloaded", re.I)
RETRY_WAITS = (3, 10, 30)


async def _complete(provider, system, messages, on_event, should_stop, waited, tools=None):
    """One call to the provider, waiting out its temporary trouble. `waited` (a one-item list) is how long this
    turn has already waited for rate limits."""
    waits = list(RETRY_WAITS)
    while True:
        try:
            return await provider.complete(system, messages, TOOLS if tools is None else tools)
        except RateLimitError as e:
            wait = e.wait if e.wait is not None else RATE_WAIT_DEFAULT
            if e.daily or should_stop() or waited[0] + wait > RATE_WAIT_TOTAL:
                raise
            waited[0] += wait
            on_event("notice", f"{e}: waiting {wait:.0f} seconds, then carrying on…")
            await _pause(wait, should_stop)
            continue
        except BusyError:
            raise
        except ProviderError as e:
            wait = waits.pop(0) if waits else None
            if not TRANSIENT.search(str(e)) or should_stop():
                raise
            if wait is None:
                raise BusyError(f"its service is overloaded right now (on its side, not your key or your app); "
                                f"tried {len(RETRY_WAITS) + 1} times over {sum(RETRY_WAITS)} seconds") from None
            on_event("notice", f"The AI service is busy; trying again in {wait} seconds…")
            await _pause(wait, should_stop)


async def _pause(seconds, should_stop):
    """Wait, but no longer than it takes the person to press Stop."""
    end = asyncio.get_running_loop().time() + seconds
    while not should_stop() and (left := end - asyncio.get_running_loop().time()) > 0:
        await asyncio.sleep(min(1.0, left))


OLD_RESULT = 1500   # characters kept of a tool's result once the AI has moved on from it
RECENT = 6          # the latest messages are sent whole


def shrink(messages, recent=RECENT, limit=OLD_RESULT):
    """Old tool results cut short, in place. Every step re-sends the whole conversation, so a file read many steps
    ago is paid for again and again (and a free allowance runs out); the AI can read it again if it needs it."""
    for m in messages[:max(0, len(messages) - recent)]:
        if isinstance(m["content"], str):
            continue
        for b in m["content"]:
            c = b.get("content")
            if b.get("type") == "tool_result" and isinstance(c, str) and len(c) > limit:
                b["content"] = c[:limit] + "\n[…the rest of this older result was dropped to save tokens; read it again if needed]"


def trim(messages, keep=60):
    """The conversation's recent part, starting at one of the person's own messages (never at a tool result
    whose call was cut off, which every provider refuses)."""
    if len(messages) <= keep:
        return
    start = len(messages) - keep
    while start < len(messages) and not isinstance(messages[start]["content"], str):
        start += 1
    del messages[:start]


# ---------------------------------------------------------------- the loop

class Usage(dict):
    """The tokens used ({"input_tokens", "output_tokens"}); `capped` says the loop stopped at its step limit while the
    model was still asking for tools (so the turn isn't finished: it is carried on, never ended silently)."""
    capped = False


async def run(provider, system, messages, gate, root, on_event=lambda kind, data: None, should_stop=lambda: False,
              max_steps=80, on_usage=lambda usage: None, before_request=lambda: None, tools=None, handlers=None,
              mounts=None):
    """Talk with the provider until it stops asking for tools (or the person stops it). `messages` is extended in
    place (so the conversation carries on next turn), and stays valid if a call fails partway (it always ends with
    the person's message or tool results). `mounts` is {alias: real folder} outside the root that may be named by its
    alias (the model never sees where on this computer anything is). on_event("text", str), on_event("tool", (name, input)) and
    on_event("notice", str) report what happens. before_request() runs before each request and may raise to stop
    (a plan's limit: the messages stay valid). Returns the total usage {"input_tokens", "output_tokens"}."""
    usage, waited = Usage(input_tokens=0, output_tokens=0), [0.0]
    for step in range(max_steps):
        if should_stop():
            break
        shrink(messages)
        before_request()
        on_event("state", "model")
        reply = await _complete(provider, system, messages, on_event, should_stop, waited, tools)
        on_usage(reply.usage)  # (one request made: counted for the page's meter)
        for k in usage:
            usage[k] += int(reply.usage.get(k, 0) or 0)
        messages.append({"role": "assistant", "content": reply.content})
        calls = [b for b in reply.content if b.get("type") == "tool_use"]
        for b in reply.content:
            if b.get("type") == "text" and b.get("text", "").strip():
                on_event("text", b["text"])
        if not calls:
            break
        results = []
        for c in calls:
            name, inp = c["name"], absolute(c.get("input") or {}, root, mounts)
            inp = _unquote_cd(name, inp, root)
            on_event("tool", (name, inp))
            on_event("state", "tool")
            if should_stop():
                out, error = "Stopped by the person before this ran.", True
            else:
                decision = await gate(name, inp, None)
                if getattr(decision, "behavior", "") != "allow":  # refused: the AI reads why, and works around it
                    out, error = getattr(decision, "message", "") or "Not allowed.", True
                else:
                    allowed = getattr(decision, "updated_input", None) or inp
                    if handlers and name in handlers:  # a tool of the caller's own
                        out, error = await handlers[name](name, allowed), False
                    else:
                        out, error = await asyncio.to_thread(execute, name, allowed, root)
            results.append({"type": "tool_result", "tool_use_id": c["id"], "content": scrub(out, root, mounts)[:MAX_OUT],
                            "is_error": error})
        messages.append({"role": "user", "content": results})
        usage.capped = step == max_steps - 1 and not should_stop()
    return usage


def absolute(inp, root, mounts=None):
    """Paths in a tool call made absolute inside the app's folder (so the gate judges where it really reaches). A path
    that starts with a mount's alias is that folder's."""
    inp = dict(inp)
    for key in ("file_path", "path"):
        if inp.get(key) and not os.path.isabs(str(inp[key])):
            value = str(inp[key])
            alias = next((a for a in (mounts or {}) if value == a or value.startswith(a.rstrip("/") + "/")), None)
            base = Path(mounts[alias]) / value[len(alias):].lstrip("/") if alias else Path(root) / value
            inp[key] = str(base.resolve())
    return inp


def scrub(text, root, mounts=None):
    """What the model reads, without where on this computer anything is: a mount's folder is its alias, the app's
    folder is "." (a path inside it is relative)."""
    text = str(text)
    for alias, real in sorted((mounts or {}).items(), key=lambda m: -len(str(m[1]))):
        for form in {str(real), str(Path(real).resolve())}:
            text = text.replace(form, alias.rstrip("/"))
    for form in sorted({str(root), str(Path(root).resolve())}, key=len, reverse=True):
        text = text.replace(form + "/", "").replace(form, ".")
    return text


def _unquote_cd(name, inp, root):
    """A command that begins `cd <the app's folder> &&` is the same command: commands already run there."""
    cmd = inp.get("command")
    if name == "Bash" and isinstance(cmd, str):
        m = re.match(r"\s*cd\s+(\S+)\s*(?:&&|;)\s*(.+)$", cmd, re.S)
        if m and m.group(1).strip("\"'") in {str(root), str(Path(root).resolve()), ".", "./"}:
            return {**inp, "command": m.group(2)}
    return inp


# ---------------------------------------------------------------- the tools (run only once the gate allowed them)

def execute(name, inp, root):
    """Run one allowed tool call. Returns (text for the AI, is_error)."""
    try:
        return TOOL_RUN[name](inp, Path(root)), False
    except KeyError:
        return f"There's no tool called {name}.", True
    except Exception as e:  # a tool's failure is the AI's to read and work around
        return scrub(f"{type(e).__name__}: {e}", root), True


def _read(inp, root):
    lines = Path(inp["file_path"]).read_text(encoding="utf-8", errors="replace").splitlines()
    start = max(1, int(inp.get("offset") or 1))
    limit = max(1, min(int(inp.get("limit") or 2000), 4000))
    shown = lines[start - 1:start - 1 + limit]
    out = "\n".join(f"{n:6d}\t{l[:2000]}" for n, l in enumerate(shown, start))
    more = len(lines) - (start - 1 + len(shown))
    return out + (f"\n… ({more} more lines: read on with offset {start + len(shown)})" if more > 0 else "")


def _within(p, base):
    """Whether a path really is inside a folder (a ../ in a pattern, or a link leading out, is not)."""
    return Path(p).resolve().is_relative_to(Path(base).resolve())


def _files(base):
    for p in sorted(Path(base).rglob("*")):
        if p.is_file() and not SKIP & set(p.relative_to(base).parts) and _within(p, base):
            yield p


def _rel(p, root):
    """A path relative to the app's folder when it is inside it (else as it is: a mount's, scrubbed to its alias)."""
    try:
        return str(Path(p).relative_to(root))
    except ValueError:
        return str(p)


def _glob(inp, root):
    base = Path(inp.get("path") or root)
    found = [_rel(p, root) for p in sorted(base.glob(inp["pattern"]))
             if p.is_file() and _within(p, base) and not SKIP & set(p.relative_to(base).parts)][:300]
    return "\n".join(found) or "No files match."


def _grep(inp, root):
    rx = re.compile(inp["pattern"])
    base = Path(inp.get("path") or root)
    targets = [base] if base.is_file() else [p for p in _files(base) if not inp.get("glob") or p.match(inp["glob"])]
    out = []
    for p in targets:
        try:
            for n, line in enumerate(p.read_text(encoding="utf-8", errors="strict").splitlines(), 1):
                if rx.search(line):
                    out.append(f"{_rel(p, root)}:{n}: {line[:300]}")
                    if len(out) >= 200:
                        return "\n".join(out) + "\n… (more matches: narrow the search)"
        except (UnicodeDecodeError, OSError):
            continue
    return "\n".join(out) or "No matches."


def _edit(inp, root):
    p = Path(inp["file_path"])
    text = p.read_text(encoding="utf-8")
    old, new = inp["old_string"], inp["new_string"]
    count = text.count(old)
    if not old or count == 0:
        raise ValueError("The text to replace isn't in the file (read it again: it must match exactly).")
    if count > 1 and not inp.get("replace_all"):
        raise ValueError(f"The text to replace appears {count} times: include more around it, or use replace_all.")
    p.write_text(text.replace(old, new) if inp.get("replace_all") else text.replace(old, new, 1), encoding="utf-8")
    return f"Edited {p.name}."


def _write(inp, root):
    p = Path(inp["file_path"])
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(inp["content"], encoding="utf-8")
    return f"Wrote {p.name}."


def _bash(inp, root):
    env = {k: v for k, v in os.environ.items() if k not in KEY_VARS}  # no provider key reaches a command
    r = subprocess.run(inp["command"], shell=True, cwd=root, capture_output=True, text=True, timeout=600, env=env)
    out = (r.stdout + (("\n" + r.stderr) if r.stderr else "")).strip()
    return (out or "(no output)") + ("" if r.returncode == 0 else f"\n(exit {r.returncode})")


TOOL_RUN = {"Read": _read, "Glob": _glob, "Grep": _grep, "Edit": _edit, "Write": _write, "Bash": _bash,
            "TodoWrite": lambda inp, root: "Plan updated.", "AskUserQuestion": lambda inp, root: "Asked."}


# ---------------------------------------------------------------- providers

HOSTS = {"anthropic": "api.anthropic.com", "google": "generativelanguage.googleapis.com", "openai": "api.openai.com"}


def gateway():
    """The base address of Bugalug's AI gateway, when this app was started with one (BUGALUG_AI_URL). An app never
    holds a key: it asks models through the gateway, which adds the key, checks the person's plan and counts usage."""
    return os.environ.get("BUGALUG_AI_URL", "").rstrip("/")


def gateway_headers(url):
    """The ticket of the person behind this request, for a call to the gateway and to nothing else (never to a provider's own address).
    Call it where the request's context is still there: `asyncio.to_thread` copies it into a thread, `run_in_executor` does not."""
    base = gateway()
    return caller_headers() if base and (url == base or url.startswith(base + "/")) else {}


def endpoint(provider, url):
    """A provider's address: its own, or the same call through the gateway when there is one."""
    base = gateway()
    parts = urllib.parse.urlsplit(url)
    if not base or parts.hostname != HOSTS.get(provider):
        return url
    return f"{base}/{provider}{parts.path}" + (f"?{parts.query}" if parts.query else "")


def _post(url, body, headers, timeout=600):
    req = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json", **headers, **gateway_headers(url)})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:3000]  # (Google's retryDelay and quota come late in it)
        after = e.headers.get("retry-after") if e.headers else None  # (how long Anthropic and OpenAI ask to wait)
        raise ProviderError(f"{e.code}: {detail}" + (f"\nretry-after: {after}" if after else "")) from None
    except urllib.error.URLError as e:
        raise ProviderError(f"couldn't reach the provider: {e.reason}") from None


def _tool_names(messages):
    """Each tool call's id → its tool's name (Gemini answers a call by name, not id)."""
    return {b["id"]: b["name"] for m in messages if m["role"] == "assistant" and isinstance(m["content"], list)
            for b in m["content"] if b.get("type") == "tool_use"}


def _neutral_only(messages):
    """The messages with only the neutral fields (a provider's own extras, e.g. Gemini's signatures, left out), so a
    conversation can switch provider halfway."""
    keep = {"text": ("type", "text"), "tool_use": ("type", "id", "name", "input"),
            "tool_result": ("type", "tool_use_id", "content", "is_error")}
    return [{**m, "content": [{k: b[k] for k in keep.get(b.get("type"), ()) if k in b} for b in m["content"]]}
            if isinstance(m["content"], list) else m for m in messages]


class Anthropic:
    """Claude through the Messages API (an Anthropic API key)."""

    def __init__(self, model, key, max_tokens=8192):
        self.model, self.key, self.max_tokens = model, key, max_tokens

    async def complete(self, system, messages, tools):
        body = {"model": self.model, "max_tokens": self.max_tokens, "system": system, "messages": _neutral_only(messages),
                "tools": [{"name": t["name"], "description": t["description"], "input_schema": t["input_schema"]}
                          for t in tools]}
        try:
            data = await asyncio.to_thread(_post,
                endpoint("anthropic", "https://api.anthropic.com/v1/messages"), body,
                {"x-api-key": self.key, "anthropic-version": "2023-06-01"})
        except ProviderError as e:
            raise provider_limit("Anthropic", str(e)) or e from None
        content = [b if b.get("type") != "tool_use" else {"type": "tool_use", "id": b["id"], "name": b["name"],
                                                           "input": b.get("input") or {}}
                   for b in data.get("content", []) if b.get("type") in ("text", "tool_use")]
        return Reply(content, data.get("stop_reason", "end_turn"), data.get("usage") or {})


class ClaudeLogin:
    """The owner's own Claude login, in an app whose models are asked through Bugalug's gateway: the host (never the app) holds the login and
    returns the model's reply to this conversation and these tools, as text and calls. The loop here runs the tools, behind its own gate."""

    def __init__(self, model, max_tokens=8192):
        self.model, self.max_tokens = model, max_tokens

    async def complete(self, system, messages, tools):
        body = {"model": f"claude:{self.model}", "system": system, "messages": _neutral_only(messages),
                "tools": [{"name": t["name"], "description": t["description"], "input_schema": t["input_schema"]} for t in tools]}
        data = await asyncio.to_thread(_post, f"{gateway()}/claude/complete", body, {})
        content = [b if b.get("type") != "tool_use" else {"type": "tool_use", "id": b["id"], "name": b["name"], "input": b.get("input") or {}}
                   for b in data.get("content", []) if b.get("type") in ("text", "tool_use")]
        return Reply(content, data.get("stop", "end_turn"), data.get("usage") or {})


class Google:
    """Gemini through Google's generative AI API (a Google API key)."""

    def __init__(self, model, key, max_tokens=8192):
        self.model, self.key, self.max_tokens = model, key, max_tokens

    BASE = "https://generativelanguage.googleapis.com/v1beta"

    def body(self, system, messages, tools):
        """The request: the conversation as Gemini's contents. A call's thoughtSignature (Gemini's, kept on the
        neutral block as "signature") goes back exactly as it came; tool results are functionResponse parts."""
        names = _tool_names(messages)
        contents = []
        for msg in messages:
            parts = []
            if not isinstance(msg.get("content"), list):
                parts.append({"text": msg.get("content") or ""})
            else:
                for b in msg["content"]:
                    if b.get("type") == "text" and b.get("text"):
                        parts.append({"text": b["text"], **({"thoughtSignature": b["signature"]} if b.get("signature") else {})})
                    elif b.get("type") == "tool_use":
                        parts.append({"functionCall": {"name": b["name"], "args": b.get("input") or {}},
                                      **({"thoughtSignature": b["signature"]} if b.get("signature") else {})})
                    elif b.get("type") == "tool_result":
                        key = "error" if b.get("is_error") else "output"
                        parts.append({"functionResponse": {"name": names.get(b["tool_use_id"], "unknown"),
                                                           "response": {key: b.get("content") or ""}}})
            if parts:
                contents.append({"role": "model" if msg["role"] == "assistant" else "user", "parts": parts})
        body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents,
                "generationConfig": {"maxOutputTokens": self.max_tokens}}
        if tools:
            body["tools"] = [{"functionDeclarations": [{"name": t["name"], "description": t["description"],
                                                        "parameters": t["input_schema"]} for t in tools]}]
        return body

    @staticmethod
    def reply(data):
        """Gemini's answer as neutral blocks: each call gets its own id; signatures are kept; thoughts left out."""
        if not data.get("candidates"):
            why = (data.get("promptFeedback") or {}).get("blockReason") or "no answer"
            raise ProviderError(f"Gemini gave no answer ({why}).")
        content = []
        for part in (data["candidates"][0].get("content") or {}).get("parts") or []:
            if part.get("thought"):
                continue
            sig = {"signature": part["thoughtSignature"]} if part.get("thoughtSignature") else {}
            if "functionCall" in part:
                fc = part["functionCall"]
                content.append({"type": "tool_use", "id": fc.get("id") or f"call-{uuid.uuid4().hex[:12]}",
                                "name": fc["name"], "input": fc.get("args") or {}, **sig})
            elif part.get("text"):
                content.append({"type": "text", "text": part["text"], **sig})
        meta = data.get("usageMetadata") or {}
        usage = {"input_tokens": meta.get("promptTokenCount", 0), "output_tokens": meta.get("candidatesTokenCount", 0)}
        stop = "tool_use" if any(b["type"] == "tool_use" for b in content) else "end_turn"
        return Reply(content, stop, usage)

    async def complete(self, system, messages, tools):
        body = self.body(system, messages, tools)
        try:
            data = await asyncio.to_thread(_post,
                f"{endpoint('google', self.BASE)}/models/{self.model}:generateContent", body, {"x-goog-api-key": self.key})
        except ProviderError as e:
            err = str(e)
            if err.startswith("429") or "RESOURCE_EXHAUSTED" in err:  # (a 503 is "busy": retried as such by run)
                raise google_limit(err) from None
            raise provider_limit("Google", err) or e from None
        return self.reply(data)


MODEL_LISTS = {"anthropic": ("https://api.anthropic.com/v1/models", "x-api-key", "{}"),
               "google": ("https://generativelanguage.googleapis.com/v1beta/models?pageSize=200", "x-goog-api-key", "{}"),
               "openai": ("https://api.openai.com/v1/models", "Authorization", "Bearer {}")}


def list_models(provider, key, timeout=8):
    """The provider's list of models for this key (also how a key is tested: it costs nothing)."""
    url, header, value = MODEL_LISTS[provider]
    req = urllib.request.Request(endpoint(provider, url), headers={header: value.format(key), **gateway_headers(endpoint(provider, url)),
                                               **({"anthropic-version": "2023-06-01"} if provider == "anthropic" else {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise ProviderError(f"{e.code}: {e.read().decode('utf-8', 'replace')[:300]}") from None
    except urllib.error.URLError as e:
        raise ProviderError(f"couldn't reach the provider: {e.reason}") from None


def google_models(key):
    """The Gemini models this key can chat and call tools with, newest first: [(id, display name)]. Stable names
    only (gemini-<version>-pro|flash|flash-lite), no previews or dated snapshots."""
    data = list_models("google", key)
    found = []
    for m in data.get("models", []):
        mid = m.get("name", "").removeprefix("models/")
        v = re.fullmatch(r"gemini-(\d+(?:\.\d+)?)-(pro|flash|flash-lite)", mid)
        if v and "generateContent" in m.get("supportedGenerationMethods", []):
            found.append((float(v.group(1)), ["flash-lite", "flash", "pro"].index(v.group(2)), mid,
                          m.get("displayName") or mid))
    return [(mid, name) for _, _, mid, name in sorted(found, reverse=True)]


class OpenAI:
    """OpenAI's GPT models (or OpenAI-compatible services) through the Chat Completions API."""

    def __init__(self, model, key, max_tokens=8192, base_url="https://api.openai.com/v1"):
        self.model, self.key, self.max_tokens = model, key, max_tokens
        self.base_url = base_url

    def body(self, system, messages, tools):
        """The request: an assistant's calls as tool_calls, and each tool result as its own "tool" message."""
        out = [{"role": "system", "content": system}]
        for msg in messages:
            content = msg.get("content", "")
            if not isinstance(content, list):
                out.append({"role": msg["role"], "content": content})
            elif msg["role"] == "assistant":
                text = "\n".join(b["text"] for b in content if b.get("type") == "text" and b.get("text"))
                calls = [{"id": b["id"], "type": "function",
                          "function": {"name": b["name"], "arguments": json.dumps(b.get("input") or {})}}
                         for b in content if b.get("type") == "tool_use"]
                out.append({"role": "assistant", "content": text or None, **({"tool_calls": calls} if calls else {})})
            else:
                for b in content:
                    if b.get("type") == "tool_result":
                        out.append({"role": "tool", "tool_call_id": b["tool_use_id"], "content": b.get("content") or ""})
                    elif b.get("type") == "text":
                        out.append({"role": "user", "content": b["text"]})
        tokens = "max_completion_tokens" if "api.openai.com" in self.base_url else "max_tokens"
        body = {"model": self.model, "messages": out, tokens: self.max_tokens}
        if tools:
            body["tools"] = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                               "parameters": t["input_schema"]}} for t in tools]
        return body

    async def complete(self, system, messages, tools):
        body = self.body(system, messages, tools)
        try:
            data = await asyncio.to_thread(_post,
                f"{endpoint('openai', self.base_url)}/chat/completions", body,
                {"Authorization": f"Bearer {self.key}"})
        except ProviderError as e:
            raise provider_limit("OpenAI", str(e)) or e from None
        return self.reply(data)

    @staticmethod
    def reply(data):
        if not data.get("choices"):
            raise ProviderError("OpenAI gave no answer.")
        msg = data["choices"][0].get("message") or {}
        content = [{"type": "text", "text": msg["content"]}] if msg.get("content") else []
        for tc in msg.get("tool_calls") or []:
            try:
                args = json.loads(tc["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                args = {}  # (the gate and the tool then say what's missing, for the AI to try again)
            content.append({"type": "tool_use", "id": tc["id"], "name": tc["function"]["name"], "input": args})
        u = data.get("usage") or {}
        usage = {"input_tokens": u.get("prompt_tokens", 0), "output_tokens": u.get("completion_tokens", 0)}
        return Reply(content, "tool_use" if msg.get("tool_calls") else "end_turn", usage)
