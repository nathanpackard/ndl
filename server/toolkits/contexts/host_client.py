"""What an app in a sandbox asks Bugalug to do with its context, through the gateway it was started with (BUGALUG_AI_URL).

    from .toolkits.contexts.host_client import host_version, in_sandbox

    if in_sandbox():
        made = host_version("short edition")      # {"path": the new context's folder on the host, "title": …}

An app in a sandbox works on one copy of its context and can't make a folder beside it, so Bugalug makes the version (a git branch in its
own folder, like `Library.version`) on the context the app was started on, and the app is told where it is. Opening it is Bugalug's.
"""

import json
import os
import urllib.error
import urllib.request

try:
    from ..app_server import caller                  # (the person behind this request: accounts-design.md section 2)
    caller_headers = caller.caller_headers
except ImportError:                                  # (this file used on its own)
    def caller_headers():
        return {}



def in_sandbox():
    """Whether this app runs in Bugalug's sandbox: its context is a working copy there (BUGALUG_CONTEXT) and it has a gateway."""
    return bool(os.environ.get("BUGALUG_CONTEXT") and os.environ.get("BUGALUG_AI_URL"))


def in_vm():
    """Whether this app runs in its own VM (it has a data disk of its own and a gateway): it can't make a folder on this computer, so a new context
    is made by Bugalug, even when no context is open."""
    return bool(os.environ.get("BUGALUG_SANDBOX") and os.environ.get("BUGALUG_AI_URL"))


def _ask(path, body, base, timeout, what):
    base = (base if base is not None else os.environ.get("BUGALUG_AI_URL", "")).rstrip("/")
    if not base:
        raise ValueError(f"There's no Bugalug to make {what} here.")
    req = urllib.request.Request(f"{base}/contexts/{path}", json.dumps(body).encode(), {"Content-Type": "application/json", **caller_headers()})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise ValueError(f"Bugalug wouldn't make {what} for this." if e.code in (403, 404) else f"Bugalug couldn't make it ({e.code}).") from None
    except (OSError, ValueError):
        raise ValueError(f"Couldn't reach Bugalug to make {what}.") from None
    if data.get("error"):
        raise ValueError(str(data["error"]))
    return {"path": data["path"], "title": data.get("title", "")} if "path" in data else {}     # (trashing a book has nothing to return)


def host_list(base=None, timeout=30):
    """The contexts Bugalug knows for this app, most recent first: [{"path", "title", "current"}] (an app in a VM sees only the one it was
    started on, so its own list of them comes from here). Raises ValueError with something to show."""
    base = (base if base is not None else os.environ.get("BUGALUG_AI_URL", "")).rstrip("/")
    if not base:
        raise ValueError("There's no Bugalug to list them here.")
    req = urllib.request.Request(f"{base}/contexts/list", b"{}", {"Content-Type": "application/json", **caller_headers()})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read())
    except (OSError, ValueError):
        raise ValueError("Couldn't reach Bugalug for the list.") from None
    return [{"path": str(i["path"]), "title": str(i.get("title") or ""), "current": bool(i.get("current"))} for i in data.get("items", [])]


def host_manage(action, path, title=""):
    """Rename, copy ("duplicate") or trash one of this app's contexts, done by Bugalug: `path` is one from `host_list()`. Returns {"path",
    "title"} (the copy's, for a duplicate); raises ValueError with something to show."""
    if action not in ("rename", "duplicate", "trash"):
        raise ValueError("That isn't something Bugalug does for a book.")
    return _ask(action, {"path": path, "title": title}, None, 120, "that change")


def host_create(title, subtitle="", author="", base=None, timeout=60):
    """A new context for this app, made by Bugalug from the app's starter: its own folder and git repository in the app's own space on this
    computer (local only; the app names no folder). Returns {"path", "title"}; raises ValueError with something to show."""
    return _ask("create", {"title": title, "subtitle": subtitle, "author": author}, base, timeout, "a new one")


def host_version(name, base=None, timeout=60):
    """A new version of this app's context, made by Bugalug. Returns {"path", "title"}; raises ValueError with something to show."""
    return _ask("version", {"name": name}, base, timeout, "a version")
