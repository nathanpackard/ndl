"""Save & History: a small, plain-words view of git for one context.

What's unsaved, the saved versions, what changed in each, and undo-style actions: save, undo one saved
change, restore some files to an earlier version (as unsaved changes to look over), discard an unsaved
change. Undoing an "undo" brings the change back. Only the context's own files are touched.

    History(root, paths=None, bookkeeping=(), restorable=None)
      paths:       what counts as the context's content (None: the whole repository)
      bookkeeping: paths the app writes for its own records (logs, the backlog): they're saved with
                   everything else but flagged, so the person's view can leave them out
      restorable:  what "restore to this version" puts back (default: paths)
"""

import os
import re
import subprocess
from pathlib import Path

SEP = "\x1f"


class History:
    def __init__(self, root, paths=None, bookkeeping=(), restorable=None):
        if not isinstance(root, (str, os.PathLike)):
            raise LookupError("A project's history isn't available while the app runs in its sandbox yet: it needs the project's folder itself.")
        self.root = Path(root)
        self.paths = [p.strip("/") for p in paths] if paths else ["."]
        self.bookkeeping = tuple(b.strip("/") + ("/" if (self.root / b).is_dir() or b.endswith("/") else "")
                                 for b in bookkeeping)
        self.restorable = [p.strip("/") for p in restorable] if restorable else self.paths

    def git(self, *args, input=None):
        return subprocess.run(["git", *args], cwd=self.root, capture_output=True, text=True, input=input)

    def _is_bookkeeping(self, f):
        return bool(self.bookkeeping) and f.startswith(self.bookkeeping)

    def _inside(self, f):
        rel = Path(f).as_posix()
        if ".." in Path(rel).parts or rel.startswith("/"):
            return False
        return "." in self.paths or any(rel == p or rel.startswith(p + "/") for p in self.paths)

    # ------------------------------------------------------------------ looking

    def unsaved(self):
        """[{file, change: new|changed|deleted, bookkeeping}]"""
        out = []
        for line in self.git("status", "--porcelain", "--untracked-files=all", "--", *self.paths).stdout.splitlines():
            code, f = line[:2], line[3:].strip().strip('"')
            if " -> " in f:
                f = f.split(" -> ", 1)[1]
            change = "new" if "?" in code or "A" in code else "deleted" if "D" in code else "changed"
            out.append({"file": f, "change": change, "bookkeeping": self._is_bookkeeping(f)})
        return out

    def versions(self, limit=80):
        """Saved versions touching the context, newest first: [{ref, time, author, subject, files, bookkeeping}]"""
        fmt = SEP.join(["%h", "%at", "%an", "%s"])
        r = self.git("log", f"-n{limit}", f"--format=@@{fmt}", "--name-only", "--", *self.paths)
        out = []
        for chunk in r.stdout.split("@@")[1:]:
            head, *files = [l for l in chunk.split("\n") if l.strip()]
            ref, at, author, subject = head.split(SEP, 3)
            out.append({"ref": ref, "time": int(at), "author": author, "subject": subject, "files": files,
                        "bookkeeping": bool(files) and all(self._is_bookkeeping(f) for f in files)})
        return out

    def diff(self, ref=None, file=None):
        """A word diff ([-removed-]{+added+}) of a saved version, or of what's unsaved (ref None)."""
        if file and not self._inside(file):
            raise ValueError("That file isn't part of this context.")
        paths = [file] if file else [*self.paths, *(f":(exclude){b.rstrip('/')}" for b in self.bookkeeping)]
        if ref:
            if not re.fullmatch(r"[0-9a-f]{4,40}", ref):
                raise ValueError("That isn't a saved version.")
            return self.git("show", "--format=", "--word-diff=plain", "--unified=2", ref, "--", *paths).stdout
        text = self.git("diff", "HEAD", "--word-diff=plain", "--unified=2", "--", *paths).stdout
        for s in self.unsaved():
            if s["change"] == "new" and not s["bookkeeping"] and (not file or s["file"] == file):
                try:
                    content = (self.root / s["file"]).read_text(encoding="utf-8")[:20000]
                except (OSError, UnicodeDecodeError):
                    continue
                text += f"diff --git a/{s['file']} b/{s['file']}\nnew file\n@@ new @@\n{{+{content}+}}\n"
        return text

    def changed_lines(self, prefix):
        """Unsaved changes under prefix, as {file: [[first, last], …]} (line numbers in the new file)."""
        out, cur = {}, None
        for line in self.git("diff", "-U0", "HEAD", "--", prefix).stdout.splitlines():
            if line.startswith("+++ "):
                cur = line[6:] if line.startswith("+++ b/") else None
                if cur:
                    out.setdefault(cur, [])
            elif line.startswith("@@") and cur:
                m = re.search(r"\+(\d+)(?:,(\d+))?", line)
                start, n = int(m.group(1)), int(m.group(2) or 1)
                out[cur].append([max(1, start), start + max(n, 1) - 1])
        for s in self.unsaved():
            if s["change"] == "new" and s["file"].startswith(prefix.rstrip("/") + "/"):
                out[s["file"]] = [[1, 10 ** 9]]
        return out

    # ------------------------------------------------------------------ changing

    def save(self, message):
        """Save everything unsaved as a new version. Returns its ref, or None if there was nothing."""
        message = re.sub(r"\s+", " ", message or "").strip() or "Save"
        if not self.unsaved():
            return None
        self.git("add", "-A", "--", *self.paths)
        r = self.git("commit", "-q", "-m", message)
        if r.returncode:
            r = self.git("-c", "user.name=Bugalug", "-c", "user.email=bugalug@localhost", "commit", "-q", "-m", message)
        if r.returncode:
            raise ValueError(r.stderr.strip() or "Couldn't save.")
        return self.git("rev-parse", "--short", "HEAD").stdout.strip()

    def undo(self, ref):
        """Reverse one saved version's change. Saved as a new version if those files were otherwise
        clean, else left unsaved. Returns a plain sentence; raises ValueError if it can't."""
        if not re.fullmatch(r"[0-9a-f]{4,40}", ref or ""):
            raise ValueError("That isn't a saved version.")
        files = [f for f in self.git("show", "--name-only", "--format=", ref).stdout.split()
                 if not self._is_bookkeeping(f) and self._inside(f)]
        if not files:
            raise ValueError("That version only changed the app's own records; there's nothing to undo.")
        dirty = self.git("status", "--porcelain", "--", *files).stdout.strip()
        patch = self.git("show", "--format=", "--binary", ref, "--", *files).stdout
        if self.git("apply", "-R", input=patch).returncode:
            raise ValueError("Couldn't undo it cleanly: the same text has changed since.")
        subject = self.git("log", "-1", "--format=%s", ref).stdout.strip()
        back = subject[6:-1] if subject.startswith("Undo “") and subject.endswith("”") else None
        did, title = ("Brought back", f"Bring back “{back}”") if back else ("Undid", f"Undo “{subject}”")
        what = back or subject
        if dirty:
            return f"{did} “{what}”. It's unsaved, because those files had other unsaved changes; save when ready."
        r = self.git("commit", "-q", "-m", title, "--", *files)
        if r.returncode:
            self.git("-c", "user.name=Bugalug", "-c", "user.email=bugalug@localhost", "commit", "-q", "-m", title, "--", *files)
        return f"{did} “{what}” (saved as a new version)."

    def restore(self, ref):
        """Make the restorable files match an earlier version, as unsaved changes to look over."""
        if not re.fullmatch(r"[0-9a-f]{4,40}", ref or ""):
            raise ValueError("That isn't a saved version.")
        if self.git("status", "--porcelain", "--", *self.restorable).stdout.strip():
            raise ValueError("Save or discard the unsaved changes first, so nothing is lost.")
        r = self.git("checkout", ref, "--", *self.restorable)
        if r.returncode:
            raise ValueError(r.stderr.strip() or "Couldn't restore that version.")
        subject = self.git("log", "-1", "--format=%s", ref).stdout.strip()
        return f"Now matches “{subject}”. Look over the changes, then save (or discard them)."

    def discard(self, file):
        """Throw away the unsaved changes to one file (a new file is deleted)."""
        rel = Path(file).as_posix()
        if not self._inside(rel):
            raise ValueError("That file isn't part of this context.")
        if any(s["file"] == rel and s["change"] == "new" for s in self.unsaved()):
            (self.root / rel).unlink(missing_ok=True)
            return
        r = self.git("checkout", "HEAD", "--", rel)
        if r.returncode:
            raise ValueError(r.stderr.strip() or "Couldn't discard that change.")
