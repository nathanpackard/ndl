"""Ask the host for the signed-in person's OWN numbers in this app: what they have used of their allowance (`usage`), and what the app keeps for them (`keeps`).

    from server.toolkits.app_server import me

    me.usage()      # {"level": "member", "plan": {"id", "name", "trial", "trial_until"} or None, "resources": [{"resource", "label", "unit", "limit", "per", "used", "left", "period", "resets_at", "reset", "no_reset", "words"}]}
    me.keeps()      # {"rows": [{"key", "label", "kind", "items", "bytes", "complete", "note"}], "more": 0}

The host answers for the CURRENT caller only (this request's ticket, and `caller.set_user(...)` for someone signed in to the app): a request has no
field that names a person, and the answer holds nobody else's numbers, no path and no key. An anonymous visitor is refused ("Sign in ..."). A refusal
or an unreachable host raises `Unavailable` with plain words and the status to give a page (`status`: 403 refused, 429 slow down, 503 can't be reached).
`me_router` (me_router.py) turns both into typed routes for the app's Settings page. Standard library only; send nothing but the gateway's own address.
"""
import json
import os
import urllib.error
import urllib.request

from . import caller

MOST = 256 * 1024


class Unavailable(Exception):
    """The host said no, or couldn't be reached. `message` is a plain sentence for the person; `status` is the HTTP status to answer with."""

    def __init__(self, message, status=503):
        super().__init__(message)
        self.message, self.status = message, status


def _ask(op, base=None, timeout=15, opener=None, user=None):
    base = (base if base is not None else os.environ.get("BUGALUG_AI_URL", "")).rstrip("/")
    if not base:
        raise Unavailable("This app isn't connected to Bugalug, so it can't tell.")
    request = urllib.request.Request(f"{base}/host/me/{op}", data=b"{}", method="POST",
                                     headers={"Content-Type": "application/json", **caller.caller_headers(user)})
    try:
        with (opener or urllib.request.urlopen)(request, timeout=timeout) as response:
            out = json.loads(response.read(MOST))
    except urllib.error.HTTPError as e:
        try:
            said = json.loads(e.read(MOST)).get("error", {}).get("message")
        except (OSError, ValueError, AttributeError):
            said = None
        raise Unavailable(said if isinstance(said, str) and said else "Bugalug didn't answer that.", e.code if e.code in (403, 429) else 503) from None
    except (OSError, ValueError):
        raise Unavailable("Bugalug couldn't be reached just now.") from None
    if not isinstance(out, dict):
        raise Unavailable("Bugalug's answer wasn't understood.")
    return out


def usage(**kw):
    """This person's own allowance, used and left per resource, each with its period and when it resets (the host's words), and their plan. Raises `Unavailable`."""
    out = _ask("usage", **kw)
    if not isinstance(out.get("resources"), list):
        raise Unavailable("Bugalug's answer wasn't understood.")
    return out


def keeps(**kw):
    """What the app keeps for this person: counts and sizes of their own items (never paths, never anyone else's). Raises `Unavailable`."""
    out = _ask("keeps", **kw)
    if not isinstance(out.get("rows"), list):
        raise Unavailable("Bugalug's answer wasn't understood.")
    return out
