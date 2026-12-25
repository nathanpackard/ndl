"""The assistant's work in Bugalug's one scheduler (`/host/jobs` on the gateway): a conversation is a job while a turn is running, and each
helper (subagent) it starts is a child job of that turn, charged to the same person. The host keeps the list, the limits (how many helpers at once, how
deep), who may see or cancel what, and what is told to whom; this file only registers, reports, finishes and asks, as typed calls.

    job = await jobs.start("Answering")                   # a Job, or None when this app has no host (then nothing is tracked and nothing breaks)
    made = jobs.register("Render scene 3", kind="app")    # the same, for plain (sync) code: an app's own long work, run by a process of its own
    made.report_now(status="Frame 40 of 90", percent=44)  # "cancelled" back means stop; made.finish_now("done") ends it
    child = await jobs.start("Helper: reviewer", parent=job)
    state = await job.report(status="Working")            # "running" | "cancelled" | ... : a worker that hears "cancelled" must stop
    await child.finish("done")
    mine = await jobs.mine()                              # {"jobs": [this person's work in this app], "busy": ...}
    await jobs.cancel(job_id)                             # the host checks that the person may

Every call is best effort: a host that refuses or does not answer never stops a turn, it only leaves the turn out of the list. Call them where the request's
context is still there (they use `asyncio.to_thread`, which carries the person's ticket). Standard library only.
"""
import asyncio
import json
import urllib.error
import urllib.request
from typing import Optional

from . import loop as agent

TIMEOUT = 5
ENDED = ("done", "failed", "cancelled")


def _call(method, path, body=None):
    base = agent.gateway()
    if not base:
        return None
    url = f"{base}/host/jobs{path}"
    data = json.dumps(body).encode() if body is not None else None
    request = urllib.request.Request(url, data, {"Content-Type": "application/json", **agent.gateway_headers(url)}, method=method)
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT) as r:
            out = json.load(r)
    except (urllib.error.URLError, OSError, ValueError):
        return None
    return out if isinstance(out, dict) else None


class Job:
    """One registered piece of work: its id, and the token that proves it is the registrant's reports."""

    def __init__(self, id, token):
        self.id, self.token, self.ended = id, token, False

    def report_now(self, status=None, percent=None) -> Optional[str]:
        """Say how it is going. Returns the host's word for the job's state (`cancelled` means stop), or None when the host did not answer."""
        if self.ended:
            return None
        body = {"action": "report", "id": self.id, "token": self.token}
        if status is not None:
            body["status"] = status[:400]
        if percent is not None:
            body["percent"] = int(percent)
        out = _call("POST", "", body)
        return out.get("state") if out else None

    def finish_now(self, state="done", status=None):
        if self.ended:
            return
        self.ended = True
        body = {"action": "finish", "id": self.id, "token": self.token, "state": state}
        if status is not None:
            body["status"] = status[:400]
        _call("POST", "", body)

    async def report(self, status=None, percent=None) -> Optional[str]:
        return await asyncio.to_thread(self.report_now, status, percent)

    async def finish(self, state="done", status=None):
        await asyncio.to_thread(self.finish_now, state, status)


def register(what, parent: Optional[Job] = None, kind="agent", running=True) -> Optional[Job]:
    """Register work: kind `agent` (an assistant's turn or helper, a child of `parent` when given: the host gives it the parent's person and payer, and
    refuses more helpers than it allows) or `app` (the app's own long work). It is for the person whose request this is (call it where the request's
    context is still there). None when there is no host or it said no."""
    body = {"action": "register", "kind": kind, "what": what[:80], "running": running}
    if parent:
        body["parent"] = parent.id
    out = _call("POST", "", body)
    if not out or not out.get("token") or not isinstance(out.get("job"), dict):
        return None
    return Job(out["job"]["id"], out["token"])


def resume(id, token) -> Job:
    """A job registered earlier (its id and token kept by the app), to report on and finish after a restart, from any thread."""
    return Job(id, token)


async def start(what, parent: Optional[Job] = None, kind="agent") -> Optional[Job]:
    """`register`, for async code: work that is running now."""
    return await asyncio.to_thread(register, what, parent, kind, True)


async def mine():
    """This person's work in this app, as the host tells it; {} when there is no host."""
    return await asyncio.to_thread(_call, "GET", "") or {}


async def cancel(job_id):
    """Ask the host to cancel a job (and its helpers); it checks that this person may. The ids it cancelled, or [] ."""
    if not isinstance(job_id, str) or not job_id.replace("-", "").replace("_", "").isalnum():
        return []
    out = await asyncio.to_thread(_call, "POST", f"/{job_id}/cancel", {})
    return (out or {}).get("cancelled", [])
