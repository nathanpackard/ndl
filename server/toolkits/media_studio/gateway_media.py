"""The host's media service, asked through Bugalug's gateway (for an app in a sandbox, which can't run the models itself).

    from .toolkits.media_studio import router
    from .toolkits.media_studio.gateway_media import GatewayMedia

    app.include_router(router(engine=GatewayMedia()))     # the gateway the app was started with (BUGALUG_AI_URL)

Only a job's words, numbers and the ids of files go out; what is made stays on the host and is read back a piece at a time. Every
method raises `Refused` with the host's plain words when it says no, and `Unavailable` when there is no gateway or the host has no media.
"""
import json
import os
import time
import urllib.error
import urllib.request

try:
    from ..app_server import caller                  # (the person behind this request: accounts-design.md section 2)
    caller_headers = caller.caller_headers
except ImportError:                                  # (this file used on its own)
    def caller_headers():
        return {}
from pathlib import Path


class Refused(Exception):
    """The host said no, in words meant to be shown."""


class Unavailable(Exception):
    """There is no media service here."""


class Failed(Exception):
    """The job ran and did not make anything; the message is the host's, in plain words."""


class Cancelled(Exception):
    """The caller stopped the job (or the host did) before it finished."""


def _in_folder(x):
    """A path in a folder the host granted the app (contexts toolkit's `Folder`), as opposed to a file of this program's own."""
    return hasattr(x, "folder") and hasattr(x, "path") and not isinstance(x, (str, bytes, bytearray)) and not hasattr(x, "__fspath__")


class GatewayMedia:
    last = None            # the id of the result of the last `make(keep=True)`

    def __init__(self, base=None, timeout=60):
        self.base, self.timeout = (base if base is not None else os.environ.get("BUGALUG_AI_URL", "")).rstrip("/"), timeout

    def _open(self, method, path, body=None, headers=None, timeout=None):
        if not self.base:
            raise Unavailable("There is no media service here.")
        req = urllib.request.Request(f"{self.base}/media{path}", body, {**(headers or {}), **caller_headers()}, method=method)
        try:
            return urllib.request.urlopen(req, timeout=timeout or self.timeout)
        except urllib.error.HTTPError as e:
            said = ""
            try:
                said = json.loads(e.read()).get("error", "")
                said = said.get("message", "") if isinstance(said, dict) else said
            except (ValueError, AttributeError, OSError):
                pass
            finally:
                e.close()
            if e.code == 404:                      # (the host answers 404 for a route it doesn't offer this app: no media here; a missing job is a 400)
                raise Unavailable("There is no media service here.") from None
            if e.code == 416:
                raise Refused("That part of the file isn't there.") from None
            raise Refused(said or f"The media service said {e.code}.") from None
        except OSError:
            raise Unavailable("The media service couldn't be reached.") from None

    def _json(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        with self._open(method, path, data, {"Content-Type": "application/json"} if data is not None else None) as r:
            return json.loads(r.read())

    def models(self):
        try:
            return self._json("GET", "/models").get("models", [])
        except (Unavailable, ValueError):
            return []

    def unavailable(self):
        """Models the host has registered but can't run yet, each with `reason` (what is missing and how to add it)."""
        try:
            return self._json("GET", "/models").get("unavailable", [])
        except (Unavailable, ValueError):
            return []

    def submit(self, request):
        return self._json("POST", "/jobs", request)

    def jobs(self):
        return self._json("GET", "/jobs").get("jobs", [])

    def job(self, job_id):
        return self._json("GET", f"/jobs/{job_id}")

    def cancel(self, job_id):
        return self._json("POST", f"/jobs/{job_id}/cancel", {})

    def files(self):
        return self._json("GET", "/artifacts")

    def delete(self, file_id):
        return self._json("POST", f"/artifacts/{file_id}/delete", {})

    def voices(self):
        return self._json("GET", "/voices")

    def make_voice(self, name, source, agreed):
        return self._json("POST", "/voices", {"name": name, "from": source, "agreed": agreed})

    def delete_voice(self, voice_id):
        return self._json("POST", f"/voices/{voice_id}/delete", {})

    def upload(self, data, content_type):
        with self._open("POST", "/inputs", data, {"Content-Type": content_type}) as r:
            return json.loads(r.read())

    def make(self, request, inputs=(), *, to=None, progress=None, cancelled=None, poll=1.0, timeout=7200, keep=False, fetch=True):
        """Make one thing and wait for it: for a program that works in steps (a film) and wants the file, not a job to watch.

        `request` is the job ({"kind", "model", "prompt", "settings"}); `inputs` are the pictures and sounds it takes, in order: a Path or bytes
        (sent in), or the id of a file the host already holds (a result of an earlier `make` with `keep=True`). The result goes to the file `to`
        (written whole, in pieces, and only once it is all there) and its Path is returned, or is returned as bytes when `to` is not given.
        `progress(fraction, message)` is told as the job goes (and while it waits its turn, with why); `cancelled()` returning true stops the job.
        Unless `keep`, what was sent in and what was made are deleted from the host afterwards, so a long film does not fill the app's room;
        with `keep` the result's id is on `self.last` for the next step. With `fetch=False` nothing is downloaded: the result stays on the host
        and its id is returned, to be an input of the next job (a long film's parts never pass through the app); delete it with `delete(id)`. Raises Refused (the host said no), Failed (the job did not make it),
        Cancelled, or Unavailable."""
        sent, made = [], None
        try:
            ids = []
            for item in inputs:
                if isinstance(item, str):
                    ids.append(item)
                    continue
                if _in_folder(item):      # a file in the app's granted folder: the host reads it itself
                    ids.append(self._json("POST", "/inputs/folder", {"folder": item.folder, "path": item.path})["id"])
                    sent.append(ids[-1])
                    continue
                ids.append(self.upload(bytes(item), "application/octet-stream")["id"] if isinstance(item, (bytes, bytearray))
                           else self.upload_file(item)["id"])
                sent.append(ids[-1])
            job = self.submit({**request, "inputs": ids})
            made = job["id"]
            end = time.time() + timeout
            while job["state"] in ("queued", "running"):
                if cancelled and cancelled():
                    self.cancel(job["id"])
                    raise Cancelled("Stopped.")
                if time.time() > end:
                    self.cancel(job["id"])
                    raise Failed("It took too long.")
                if progress:
                    progress(job.get("progress", 0), job.get("message", ""))
                time.sleep(poll)
                job = self.job(job["id"])
            if job["state"] == "cancelled":
                raise Cancelled("Stopped.")
            if job["state"] != "done" or not job.get("has_result"):
                raise Failed(job.get("message") or "Nothing was made.")
            keep = keep or not fetch
            self.last = job["id"] if keep else None
            if not fetch:
                return job["id"]
            if _in_folder(to):      # into the app's granted folder, written by the host: a finished film never passes through here
                self._json("POST", f"/jobs/{job['id']}/put", {"folder": to.folder, "path": to.path})
                return to
            status, _, chunks = self.open_file(job["id"])
            if to is None:
                return b"".join(chunks)
            to = Path(to)
            part = to.with_name(to.name + ".part")
            with part.open("wb") as f:
                for piece in chunks:
                    f.write(piece)
            part.replace(to)
            return to
        finally:
            for file_id in sent + ([made] if made and not (keep and self.last == made) else []):
                try:
                    self.delete(file_id)
                except (Refused, Unavailable, ValueError, OSError):
                    pass

    def upload_file(self, path):
        """Send a file in without reading it into memory (a clip of a film): it is streamed, and the host writes it to disk as it arrives."""
        path = Path(path)
        size = path.stat().st_size
        with path.open("rb") as f, self._open("POST", "/inputs", f, {"Content-Type": "application/octet-stream", "Content-Length": str(size)},
                                              timeout=max(self.timeout, 600)) as r:
            return json.loads(r.read())

    def open_file(self, file_id, byte_range="", part=None):
        """(status, headers, chunks) of a file, whole or the one range asked for ("bytes=0-99"), read a megabyte at a time. With `part`, the nth
        finished piece (from 1) of a job's result (a job's id is its file's id) instead."""
        where = f"/jobs/{file_id}/parts/{int(part)}" if part else f"/artifacts/{file_id}"
        r = self._open("GET", where, None, {"Range": byte_range} if byte_range else None, timeout=300)

        def chunks():
            with r:
                while piece := r.read(1 << 20):
                    yield piece
        keep = {k: v for k, v in r.headers.items() if k.lower() in ("content-type", "content-length", "content-range", "accept-ranges")}
        return r.status, keep, chunks()
