"""Which AI models this person can use here, and the adapter that talks to each. Standard library only.

A model id is "<provider>:<model>": claude (the owner's own Claude Code login), anthropic, google, openai (their
own API keys) or ollama (a model on this computer). Keys and the login setting are read from ~/.bugalug
(settings.json), never from the app. An app holds no key at all: started by Bugalug it is given a gateway address
(BUGALUG_AI_URL), and the gateway adds the person's key.

The Claude login is the owner's alone: offered only when they're Bugalug's admin and have turned it on, because
Anthropic's terms don't let a product offer its users a Claude login.
"""

import json
import os
import shutil
import time
import urllib.request
from pathlib import Path

from . import loop, ollama

PROVIDERS = ("claude", "anthropic", "google", "openai", "ollama")
MAKERS = {"claude": "Anthropic", "anthropic": "Anthropic", "google": "Google", "openai": "OpenAI", "ollama": ""}
CLAUDE = {"opus": "Opus", "sonnet": "Sonnet", "haiku": "Haiku"}
ANTHROPIC = {"claude-opus-5-5": "Opus 5.5", "claude-sonnet-5-5": "Sonnet 5.5", "claude-haiku-4-5-20251001": "Haiku 4.5"}
OPENAI = {"gpt-4o": "GPT-4o", "gpt-4-turbo": "GPT-4 Turbo"}
ABOUT = {"claude:": "Claude Code's own choice, on your own Claude subscription",
         "claude:opus": "the most capable, for big or tricky work; uses your allowance fastest",
         "claude:sonnet": "capable and quicker; a good everyday choice that lasts longer",
         "claude:haiku": "the fastest and lightest, for small, clear requests; lasts longest",
         "anthropic:claude-opus-5-5": "most capable", "anthropic:claude-sonnet-5-5": "a good everyday choice",
         "anthropic:claude-haiku-4-5-20251001": "lightest and cheapest", "openai:gpt-4o": "OpenAI's most capable here",
         "openai:gpt-4-turbo": "OpenAI's fast turbo model", "google": "Google Gemini", "ollama": "runs on this computer"}
KEY_ENV = {"anthropic": ("ANTHROPIC_API_KEY",), "google": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
           "openai": ("OPENAI_API_KEY",)}
_google = {}  # key → (when, its models)


def home():
    return Path(os.environ.get("BUGALUG_HOME", Path.home() / ".bugalug"))


def _json(name):
    try:
        data = json.loads((home() / name).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def owner_login():
    if in_sandbox():   # in a sandbox: the gateway says whether this owner's login is theirs to use
        return "claude" in gateway_providers()
    s = _json("settings.json")
    return s.get("role") == "admin" and s.get("dev_claude_login") is True and bool(shutil.which("claude"))


_gateway_providers = {"at": 0.0, "from": "", "names": ()}


def gateway_providers():
    """The providers the gateway has a key for (it says which, never what the keys are), asked at most every 10 seconds."""
    base = loop.gateway()
    if _gateway_providers["from"] != base or time.time() - _gateway_providers["at"] > 10:
        try:
            with urllib.request.urlopen(urllib.request.Request(base + "/providers", headers=loop.gateway_headers(base)), timeout=3) as r:
                names = tuple(json.loads(r.read()).get("providers", ()))
        except Exception:  # the gateway isn't there: no providers, and a turn will say why
            names = ()
        _gateway_providers.update(at=time.time(), **{"from": base, "names": names})
    return _gateway_providers["names"]


def api_key(provider):
    """What stands for a provider's key. In an app that is "gateway" (a placeholder: the gateway adds the real key) for each
    provider the gateway has one for. Outside an app, only the operator's own environment: this module reads no key file."""
    if loop.gateway():
        return "gateway" if provider in gateway_providers() else ""
    return next((os.environ[n].strip() for n in KEY_ENV.get(provider, ()) if os.environ.get(n, "").strip()), "")


def _google_models(key):
    seen = _google.get(key)
    if not seen or time.time() - seen[0] > 3600:
        try:
            found = loop.google_models(key)[:4]
        except Exception:  # offline, or a refused key: a turn will say why
            found = [("gemini-3.8-flash", "Gemini 3.8 Flash")]
        seen = _google[key] = (time.time(), found)
    return seen[1]


def about(model):
    return ABOUT.get(model) or ABOUT.get(model.split(":", 1)[0], "")


def choices(providers=PROVIDERS, claude=False, key=None, allows=None, paid_by="API key", default_claude=False):
    """[{"id", "label", "provider", "sends_to", "about"}] in the order to show them: online first, then this computer.
    An app that pays for its people says how: `key(provider)` for the key to use (else the person's own),
    `allows(id)` for what their plan includes, `paid_by` for who the label says pays. `default_claude` adds
    "claude:", Claude Code's own choice."""
    out, key = [], key or api_key

    def add(provider, model, label):
        mid = f"{provider}:{model}"
        if allows and provider not in ("claude", "ollama") and not allows(mid):
            return
        out.append({"id": mid, "label": label, "provider": provider, "sends_to": MAKERS[provider], "about": about(mid)})

    if "claude" in providers and claude:
        if default_claude:
            add("claude", "", "Default (your Claude login)")
        for model, label in CLAUDE.items():
            add("claude", model, f"{label} (your Claude login)")
    for provider, models in (("anthropic", ANTHROPIC), ("openai", OPENAI)):
        if provider in providers and key(provider):
            for model, label in models.items():
                add(provider, model, f"{label} ({paid_by})")
    if "google" in providers and key("google"):
        for model, label in _google_models(key("google")):
            add("google", model, f"{label} ({paid_by})")
    if "ollama" in providers:
        for model in ollama.installed():
            add("ollama", model, ollama.short(f"ollama:{model}"))
    return out


def normalize(model):
    """A model id saved under an earlier name, as it's written now: "opus" → "claude:opus", "" → "claude:"
    (Claude Code's own choice), "local:x" → "ollama:x"."""
    if model in CLAUDE or not model:
        return f"claude:{model}"
    return f"ollama:{model[6:]}" if model.startswith("local:") else model


def name(model):
    """A model's name for the person, without asking any provider."""
    provider, _, mid = normalize(model).partition(":")
    if provider == "claude":
        return f"{CLAUDE.get(mid, 'Default')} (your Claude login)"
    if provider == "ollama":
        return ollama.short(f"ollama:{mid}")
    known = {**ANTHROPIC, **OPENAI, **{m: label for _, found in _google.values() for m, label in found}}
    return f"{known.get(mid) or mid.replace('-', ' ').title()} (API key)"


def pick(offered, chosen=None, preferred=()):
    """The model to use: the person's choice if it's still here; else the app's first preference that is (the start
    of an id: "ollama:qwen4", "claude:"); else one on this computer; else the first. "" when there are none."""
    ids = [c["id"] for c in offered]
    if chosen in ids:
        return chosen
    for start in preferred:
        found = next((i for i in ids if i.startswith(start)), None)
        if found:
            return found
    return next((i for i in ids if i.startswith("ollama:")), ids[0] if ids else "")


# What a model can do, by the words tasks ask for. The online models here all do the first four; speech (hearing audio) none of them is
# used for through this toolkit. A model on this computer says for itself (Ollama's own list).
CAN = ("tools", "vision", "schema", "long")


def can(model):
    """The set of things a model can do: `CAN` words. A model on this computer: what Ollama says of it (structured output, "schema", it
    always does). Anything else (a name nobody here knows) is assumed to do them all, so an app is not stopped by a name it can't judge."""
    provider, _, mid = normalize(model).partition(":")
    if provider == "ollama":
        found = ollama.abilities(mid)
        return frozenset(c for c in CAN if c in found or c == "schema") if found else frozenset()
    return frozenset(CAN)


def in_sandbox():
    """Whether this app runs in a sandbox VM (Bugalug says so: BUGALUG_SANDBOX). The owner's Claude login can't enter one: the host holds it
    and answers as a model through the gateway, and this app's own loop runs the tools, instead of Claude Code running here."""
    return os.environ.get("BUGALUG_SANDBOX") == "1" and bool(loop.gateway())


def provider(model, key=None):
    """The adapter for an id (for "claude:" only through the gateway; otherwise it runs through the Claude Agent SDK). `key(provider)` as
    in choices."""
    name, model_id = model.split(":", 1)
    if name == "claude":
        return loop.ClaudeLogin(model_id)
    if name == "ollama":
        return ollama.Ollama(model_id, think="low" if model_id.startswith("gpt-oss") else False)
    return {"anthropic": loop.Anthropic, "google": loop.Google, "openai": loop.OpenAI}[name](model_id, (key or api_key)(name))
