"""Who is behind this request (accounts-design.md section 2), standard library only so Bugalug itself can load it.

Bugalug's front gives an app the header `X-Bugalug-Caller: <ticket>` on each request from a paired person. `Guard` keeps
it here for the length of that request, and every call the app makes to Bugalug's gateway (BUGALUG_AI_URL) sends it back
with `**caller_headers()`, so the gateway knows whose call it is. No ticket means the owner. Send it only to the gateway,
never to another address.

It lives in a `contextvars.ContextVar`, so it follows the request through `await`. Work handed to a thread keeps it only
if the context is copied: `asyncio.to_thread(...)` does that; `loop.run_in_executor(...)` and a plain `threading.Thread`
do NOT (they start with an empty context). For those, use `run_in_context(fn, *args)`, or
`ctx = contextvars.copy_context()` then `ctx.run(fn, *args)` in the thread.
"""

import contextvars

HEADER = "X-Bugalug-Caller"
USER_HEADER = "X-Bugalug-User"

_ticket = contextvars.ContextVar("bugalug_caller", default="")
_user = contextvars.ContextVar("bugalug_user", default="")


def set_ticket(value):
    """Keep this request's ticket (or none); returns a token for `reset_ticket`."""
    return _ticket.set((value or "").strip())


def reset_ticket(token):
    _ticket.reset(token)


def ticket():
    return _ticket.get()


def set_user(value):
    """Say that this request's visitor is signed in to this app as `value` (the id the app knows them by, `l_…` from the sign-in toolkit);
    returns a token for `reset_user`. The host believes it only for a visitor, only as someone with no Bugalug account, and counts what they
    use as theirs: the fixed amount the owner gave signed-in people, never more."""
    return _user.set((value or "").strip())


def reset_user(token):
    _user.reset(token)


def caller_headers(user=None):
    """{"X-Bugalug-Caller": ticket} for a call to the gateway, or {} when this request has none (the owner). `user` (or the one `set_user`
    kept) adds `X-Bugalug-User`: the app's own signed-in person, so what they use is counted as theirs and not as an anonymous visitor's."""
    out = {}
    value = _ticket.get()
    if value:
        out[HEADER] = value
        who = (user or _user.get() or "").strip()
        if who:
            out[USER_HEADER] = who
    return out


def run_in_context(fn, *args, **kwargs):
    """A callable that runs fn(*args, **kwargs) in a copy of the context as it is now: hand it to `run_in_executor` or a
    thread, which would otherwise lose the ticket."""
    ctx = contextvars.copy_context()
    return lambda: ctx.run(fn, *args, **kwargs)
