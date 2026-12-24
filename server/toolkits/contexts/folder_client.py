"""A granted folder of this computer, for an app in a sandbox, shaped like `pathlib.Path`.

    from .toolkits.contexts.folder_client import Folder, granted

    films = Folder("films")                       # the name the owner gave this app's folder (`bugalug folder grant APP films PATH`)
    project = films / "mr-grimes"
    (project / "project.toml").read_text()
    (project / "scenes" / "01").mkdir(parents=True, exist_ok=True)
    (project / "notes.md").write_text("…")
    for scene in (project / "scenes").iterdir(): …
    (project / "old.mp4").unlink()                # goes to the trash (if the owner allowed deletes); `.restore(id)` brings it back

Every call goes to Bugalug through the app's gateway (BUGALUG_AI_URL) and is checked there: nothing outside the folder, no links,
nothing hidden, only what the grant allows, and every change is audited. Big files (finished video) are not moved through here:
the media service writes them into the folder itself (see the media-studio toolkit's `into`).
"""
import base64
import contextlib
import json
import os
import shutil
import tempfile
import urllib.error
import urllib.request

try:
    from ..app_server import caller                  # (the person behind this request: accounts-design.md section 2)
    caller_headers = caller.caller_headers
except ImportError:                                  # (this file used on its own)
    def caller_headers():
        return {}


SCRATCH_MB = 2048     # the most one `local()` may bring into this program's scratch space at once
CHUNK = 24 * 1024      # a read or write piece (the control frame is 64 KiB, and base64 grows what it carries by a third)


class FolderError(OSError):
    """Something the host would not do or could not find, in words to show."""


def granted():
    """Whether this app was started with a gateway that may offer folders (the host decides which names exist)."""
    return bool(os.environ.get("BUGALUG_AI_URL"))


def _post(base, op, body, timeout=60):
    req = urllib.request.Request(f"{base.rstrip('/')}/folder/{op}", json.dumps(body).encode(), {"Content-Type": "application/json", **caller_headers()})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise FolderError("This app has no folder here." if e.code in (403, 404) else f"Bugalug couldn't answer ({e.code}).") from None
    except (OSError, ValueError):
        raise FolderError("Couldn't reach Bugalug for the folder.") from None
    if data.get("error"):
        raise FolderError(str(data["error"]))
    return data


class Stat:
    def __init__(self, info):
        self.st_size, self.st_mtime, self.kind = info.get("size", 0), info.get("mtime", 0), info["type"]
        self.st_mtime_ns = int(self.st_mtime * 1_000_000_000)    # (what a program that keeps a copy of a file checks for changes)


class Folder:
    """A path inside a granted folder. `call` is replaced in tests; by default it asks the gateway."""

    def __init__(self, name, *parts, call=None):
        self.folder, self.parts = name, tuple(p for p in "/".join(parts).split("/") if p)
        self._call = call or (lambda op, body: _post(os.environ.get("BUGALUG_AI_URL", ""), op, body))

    # -- naming ------------------------------------------------------------------------------------------

    def _make(self, parts):
        return Folder(self.folder, *parts, call=self._call)

    def __truediv__(self, other):
        return self._make([*self.parts, *str(other).split("/")])

    joinpath = lambda self, *names: self._make([*self.parts, *[p for n in names for p in str(n).split("/")]])
    path = property(lambda self: "/".join(self.parts))
    name = property(lambda self: self.parts[-1] if self.parts else "")
    parent = property(lambda self: self._make(self.parts[:-1]))
    suffix = property(lambda self: os.path.splitext(self.name)[1])
    stem = property(lambda self: os.path.splitext(self.name)[0])
    __str__ = lambda self: f"{self.folder}:/" + "/".join(self.parts)
    __repr__ = lambda self: f"Folder({str(self)!r})"
    __eq__ = lambda self, other: isinstance(other, Folder) and (self.folder, self.parts) == (other.folder, other.parts)
    __hash__ = lambda self: hash((self.folder, self.parts))

    parents = property(lambda self: [self._make(self.parts[:i]) for i in range(len(self.parts) - 1, -1, -1)])
    as_posix = lambda self: "/".join(self.parts)
    resolve = lambda self, strict=False: self
    expanduser = lambda self: self
    is_absolute = lambda self: True
    __lt__ = lambda self, other: (self.folder, self.parts) < (other.folder, other.parts)

    def with_suffix(self, suffix):
        return self._make([*self.parts[:-1], self.stem + suffix])

    def is_relative_to(self, other):
        return self.parts[:len(other.parts)] == other.parts

    def with_name(self, name):
        return self._make([*self.parts[:-1], name])

    def relative_to(self, other):
        if self.parts[:len(other.parts)] != other.parts:
            raise ValueError(f"{self} is not under {other}")
        from pathlib import PurePosixPath
        return PurePosixPath("/".join(self.parts[len(other.parts):]))

    def _ask(self, op, **body):
        return self._call(op, {"folder": self.folder, "path": self.path, **body})

    # -- looking -----------------------------------------------------------------------------------------

    def stat(self):
        return Stat(self._ask("stat"))

    def exists(self):
        try:
            self.stat()
            return True
        except FolderError:
            return False

    def is_file(self):
        try:
            return self.stat().kind == "file"
        except FolderError:
            return False

    def is_dir(self):
        try:
            return self.stat().kind == "dir"
        except FolderError:
            return False

    def iterdir(self):
        for e in sorted(self._ask("list")["entries"], key=lambda e: e["name"]):
            yield self / e["name"]

    def glob(self, pattern):
        """Entries under this folder matching a pattern like `pathlib`'s: `*.png`, `*/project.toml`, `**/scene.json` (`**` is any depth)."""
        import fnmatch
        if not self.is_dir():       # (a folder that isn't there has nothing in it, as with `pathlib`)
            return
        first, _, rest = pattern.partition("/")
        if first == "**":
            if rest:
                yield from self.glob(rest)
            for child in self.iterdir():
                if child.is_dir():
                    yield from child.glob(pattern)
            return
        for child in self.iterdir():
            if fnmatch.fnmatch(child.name, first):
                if not rest:
                    yield child
                elif child.is_dir():
                    yield from child.glob(rest)

    def read_bytes(self):
        """The whole file. A small one comes in one call; a larger one is streamed in a single request (not a call for every 24 KiB)."""
        first = self._ask("read", offset=0)
        data = base64.b64decode(first["content"])
        if first.get("eof") or not data:
            return data
        try:
            with self.local() as f:
                return f.read_bytes()
        except FolderError:                      # (no streaming here: take it piece by piece)
            out, offset = bytearray(data), len(data)
            while True:
                r = self._ask("read", offset=offset)
                chunk = base64.b64decode(r["content"])
                out += chunk
                offset += len(chunk)
                if r.get("eof") or not chunk:
                    return bytes(out)

    def read_text(self, encoding="utf-8", errors="strict"):
        return self.read_bytes().decode(encoding, errors)

    # -- changing ----------------------------------------------------------------------------------------

    def write_bytes(self, data):
        """The whole file, replacing what was there. A file over one piece is written a piece at a time (the first replaces the file, the rest
        are added), so another reader can see it half written: write a temporary name and `rename` it where that matters."""
        first, rest = data[:CHUNK], data[CHUNK:]
        self._ask("write", content=base64.b64encode(first).decode(), overwrite=True)
        for i in range(0, len(rest), CHUNK):
            self._ask("append", content=base64.b64encode(rest[i:i + CHUNK]).decode())
        return len(data)

    def write_text(self, text, encoding="utf-8"):
        return self.write_bytes(text.encode(encoding))

    def mkdir(self, parents=False, exist_ok=False):
        if self.exists():
            if exist_ok and self.is_dir():
                return
            raise FolderError(f"{self} is already there.")
        if not parents and self.parts and not self.parent.is_dir():
            raise FolderError(f"{self.parent} isn't there.")
        self._ask("mkdir")

    def rename(self, target, replace=False):
        self._ask("rename", to=target.path if isinstance(target, Folder) else str(target), replace=replace)
        return self._make(target.parts) if isinstance(target, Folder) else self._make(str(target).split("/"))

    def replace(self, target):
        """Move this file over `target` (a plain file), as `pathlib.Path.replace`."""
        return self.rename(target, replace=True)

    def copyfile(self, target, replace=True):
        """Copy this file to `target` in the same folder: the host does it, whatever the size."""
        self._ask("copy", to=target.path, replace=replace)
        return target

    def touch(self, exist_ok=True):
        if self.exists():
            if not exist_ok:
                raise FolderError(f"{self} is already there.")
            return
        self.write_bytes(b"")

    def rglob(self, pattern):
        return self.glob("**/" + pattern)

    def open(self, mode="r", encoding="utf-8"):
        """A small file as a file object (text or binary, read, write or append); what it holds goes through the host in pieces.
        For a media file that a library must open, use `.local()`."""
        import io
        if "r" in mode:
            data = self.read_bytes()
            return io.BytesIO(data) if "b" in mode else io.StringIO(data.decode(encoding))
        previous = self.read_bytes() if "a" in mode and self.exists() else b""
        place, binary = self, "b" in mode

        class Out(io.BytesIO if binary else io.StringIO):
            def close(self_):
                if not self_.closed:
                    value = self_.getvalue()
                    place.write_bytes(previous + (value if binary else value.encode(encoding)))
                super().close()

            def __exit__(self_, *a):
                self_.close()
        return Out()

    def unlink(self, missing_ok=False):
        """Delete: to the trash (when the owner allowed deletes). Returns the trash id, to restore it."""
        try:
            return self._ask("delete")["trash"]
        except FolderError:
            if missing_ok and not self.exists():
                return None
            raise

    def trash(self):
        return self._call("trash", {"folder": self.folder})["entries"]

    def restore(self, trash_id):
        return self._call("restore", {"folder": self.folder, "id": trash_id})["path"]

    def stream(self, byte_range="", base=None):
        """(status, headers, chunks) of this file as the host sends it, honouring a `Range: bytes=a-b`: for a page that plays a film."""
        url = f"{(base if base is not None else os.environ.get('BUGALUG_AI_URL', '')).rstrip('/')}/media/folder/fetch"
        req = urllib.request.Request(url, json.dumps({"folder": self.folder, "path": self.path}).encode(),
                                     {"Content-Type": "application/json", **caller_headers(), **({"Range": byte_range} if byte_range else {})})
        try:
            r = urllib.request.urlopen(req, timeout=60)
        except urllib.error.HTTPError as e:
            raise FolderError("There is no such file." if e.code in (400, 404) else f"Bugalug couldn't give it ({e.code}).") from None
        except OSError:
            raise FolderError("Couldn't reach Bugalug for the file.") from None

        def chunks():
            with r:
                while piece := r.read(1 << 20):
                    yield piece
        return r.status, dict(r.headers.items()), chunks()

    def usage(self):
        """{"used_mb", "quota_mb"} of this folder's data space (quota 0: no cap)."""
        return self._call("usage", {"folder": self.folder})

    @contextlib.contextmanager
    def local(self, scratch_mb=None, base=None):
        """This file as a real file on this program's own disk, for code that needs one (`av.open`, `PIL.Image.open`, a tool):

            with (shot / "video.mp4").local() as f:      # f is a pathlib.Path in a scratch folder
                frames = count_frames(f)

        The host streams the file over, and the copy is deleted when the block ends, so a long film never sits here whole: only the
        file in use does. Refused if it is bigger than `scratch_mb` (default SCRATCH_MB). Read only: a change to the copy is not sent back."""
        limit = (scratch_mb or SCRATCH_MB) * 1048576
        tmp = tempfile.mkdtemp(prefix="local-")
        try:
            target = os.path.join(tmp, self.name or "file")
            try:
                req = urllib.request.Request(f"{(base if base is not None else os.environ.get('BUGALUG_AI_URL', '')).rstrip('/')}/media/folder/fetch",
                                             json.dumps({"folder": self.folder, "path": self.path}).encode(), {"Content-Type": "application/json", **caller_headers()})
                with urllib.request.urlopen(req, timeout=60) as r, open(target, "wb") as out:
                    if int(r.headers.get("Content-Length") or 0) > limit:
                        raise FolderError(f"{self} is bigger than the {limit // 1048576} MB this program may bring in at once.")
                    shutil.copyfileobj(r, out, 1 << 20)
            except FolderError:
                raise
            except urllib.error.HTTPError as e:
                try:
                    said = json.loads(e.read()).get("error")
                except (ValueError, OSError):
                    said = None
                raise FolderError(said or f"Bugalug couldn't give {self} ({e.code}).") from None
            except (OSError, ValueError):
                raise FolderError("Couldn't reach Bugalug for the file.") from None
            from pathlib import Path
            yield Path(target)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
