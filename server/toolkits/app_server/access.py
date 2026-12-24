"""Ask the host what the person in front of the app may use right now (`GET /host/can`), so the app can degrade gracefully.

    from server.toolkits.app_server import access

    answer = access.can()                        # {"level": "anonymous", "access": "public", "can": {"ai": {...}, "media": {...}, ...}}
    pics = access.may("media")                   # {"allowed": False, "why": "Sign in to make pictures.", "left": None, "unit": "seconds"}
    if not pics["allowed"]:
        show(pics["why"])                        # say it in the page's own place; do not offer the button, or offer it greyed with the reason

The answer is for the CURRENT caller (this request's ticket, and `caller.set_user(...)` for someone signed in to the app), per resource: ai,
media, text, email, storage. `allowed` is what the host itself would let through; `why` is words a visitor can read; `left` is what remains of
the smallest limit that applies (None: no limit) in `unit`. If the host can't be reached or doesn't answer, everything is reported as not
allowed (an app must not assume it may spend). Standard library only; the connection is closed. Send nothing but the gateway's own address.
"""
import json
import os
import urllib.error
import urllib.request

from . import caller

RESOURCES = ("ai", "media", "text", "email", "storage")


def _closed(why):
    return {"level": "anonymous", "access": "private",
            "can": {r: {"allowed": False, "why": why, "left": None, "unit": ""} for r in RESOURCES}}


def can(base=None, timeout=10, opener=None, user=None):
    """What the current caller may use: `{"level", "access", "can": {resource: {"allowed", "why", "left", "unit"}}}`. `base` is the gateway
    (BUGALUG_AI_URL); `opener` is `urlopen` unless a test gives another."""
    base = (base if base is not None else os.environ.get("BUGALUG_AI_URL", "")).rstrip("/")
    if not base:
        return _closed("This app isn't connected to Bugalug, so it can't tell what may be used.")
    request = urllib.request.Request(f"{base}/host/can", headers=caller.caller_headers(user), method="GET")
    try:
        with (opener or urllib.request.urlopen)(request, timeout=timeout) as response:
            out = json.loads(response.read(256 * 1024))
    except (OSError, ValueError):       # (urllib's errors are OSErrors)
        return _closed("Bugalug couldn't be reached just now.")
    can_ = out.get("can") if isinstance(out, dict) else None
    if not isinstance(can_, dict):
        return _closed("Bugalug's answer wasn't understood.")
    for r in RESOURCES:                  # (a resource the host didn't mention is not allowed)
        if not isinstance(can_.get(r), dict):
            can_[r] = {"allowed": False, "why": "Not available.", "left": None, "unit": ""}
    return out


def may(resource, **kw):
    """One resource's entry from `can()`."""
    return can(**kw)["can"][resource]
