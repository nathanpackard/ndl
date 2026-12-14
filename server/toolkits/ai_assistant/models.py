"""Which AI models this person can use here, and the adapter that talks to each. Standard library only.

A model id is "<provider>:<model>": claude (the owner's own Claude Code login), anthropic, google, openai (their
own API keys) or ollama (a model on this computer). Keys and the login setting are read from ~/.bugalug
(secrets.json, settings.json), never from the app.

The Claude login is the owner's alone: offered only when they're Bugalug's admin and have turned it on, because
Anthropic's terms don't let a product offer its users a Claude login.
"""

import json
import os
import shutil
import time
from pathlib import Path

from . import loop, ollama

PROVIDERS = ("claude", "anthropic", "google", "openai", "ollama")
MAKERS = {"claude": "Anthropic", "anthropic": "Anthropic", "google": "Google", "openai": "OpenAI", "ollama": ""}
CLAUDE = {"opus": "Opus", "sonnet": "Sonnet", "haiku": "Haiku"}
ANTHROPIC = {"claude-opus-5-5": "Opus 5.5", "claude-sonnet-5-5": "Sonnet 5.5", "claude-haiku-4-5-20251001": "Haiku 4.5"}
OPENAI = {"gpt-4o": "GPT-4o", "gpt-4-turbo": "GPT-4 Turbo"}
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
    s = _json("settings.json")
    return s.get("role") == "admin" and s.get("dev_claude_login") is True and bool(shutil.which("claude"))


def api_key(provider):
    key = _json("secrets.json").get(provider, "")
    if isinstance(key, str) and key.strip():
        return key.strip()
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


def choices(providers=PROVIDERS, claude=False):
    """[{"id", "label", "provider", "sends_to"}] in the order to show them: online first, then this computer."""
    out = []

    def add(provider, model, label):
        out.append({"id": f"{provider}:{model}", "label": label, "provider": provider, "sends_to": MAKERS[provider]})

    if "claude" in providers and claude:
        for model, label in CLAUDE.items():
            add("claude", model, f"{label} (your Claude login)")
    for provider, models in (("anthropic", ANTHROPIC), ("openai", OPENAI)):
        if provider in providers and api_key(provider):
            for model, label in models.items():
                add(provider, model, f"{label} (API key)")
    if "google" in providers and api_key("google"):
        for model, label in _google_models(api_key("google")):
            add("google", model, f"{label} (API key)")
    if "ollama" in providers:
        for model in ollama.installed():
            add("ollama", model, ollama.short(f"ollama:{model}"))
    return out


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


def provider(model):
    """The adapter for an id (not for "claude:", which runs through the Claude Agent SDK)."""
    name, model_id = model.split(":", 1)
    if name == "ollama":
        return ollama.Ollama(model_id, think="low" if model_id.startswith("gpt-oss") else False)
    return {"anthropic": loop.Anthropic, "google": loop.Google, "openai": loop.OpenAI}[name](model_id, api_key(name))
