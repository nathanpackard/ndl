"""Where an assistant works, whether the project is a folder of this computer or one reached through Bugalug (an app in a sandbox).

    place = on_folder(folder, key)                    # `folder` is a Path, or the contexts toolkit's `Folder`
    Assistant("my-app", workdir=place.work, records=Records(place.records), policy=FilesPolicy(root=place.work, ...),
              settings=Settings(place.settings), ...)

On this computer nothing changes: it works in the folder, with its records in `.assistant/`. In a sandbox the project is in the person's data
space, which the assistant's file tools cannot open, so:
- it reads a scratch copy of the project's small text files (never pictures, sound, video or logs), made again when the project changes;
  the copy is read-only for the assistant, a change to the project is still proposed and approved the usual way;
- its conversations are kept in the project's own folder under `assistant/conversations` (a project is a folder, and everything about it is in
  it; the data service keeps hidden names for Bugalug);
- its settings are the app's own, on its private disk.
"""
import os
import re
import tempfile
import time
from pathlib import Path

TEXT = re.compile(r"\.(md|toml|json|txt|csv|yaml|yml)$", re.I)
SKIP = re.compile(r"^(old-|\.)", re.I)
MAX_FILE, MAX_FILES, MAX_TOTAL, MAX_DEPTH, EVERY = 200_000, 300, 3_000_000, 3, 15.0
_last = {}


def reached(folder):
    """Whether `folder` is in the data space (reached through Bugalug) and not a folder of this computer."""
    return not isinstance(folder, Path)


def scratch_dir(app, key):
    d = Path(tempfile.gettempdir()) / f"{app}-assistant" / re.sub(r"[^a-z0-9_-]", "-", str(key).lower())[:60]
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    return d


def sync(folder, dest, skip=(), now=None):
    """Make `dest` match `folder`'s small text files (at most every few seconds). `skip`: extra names to leave out (patterns). Returns `dest`."""
    dest, now = Path(dest), now or time.time()
    if now - _last.get(str(dest), 0) < EVERY and any(dest.iterdir()):
        return dest
    _last[str(dest)] = now
    left_out = [re.compile(p, re.I) for p in skip]
    wanted, total = {}, 0
    stack = [(folder, 0)]
    while stack and len(wanted) < MAX_FILES:
        here, depth = stack.pop()
        try:
            names = sorted(here.iterdir(), key=lambda p: p.name)
        except OSError:
            continue
        for p in names:
            if SKIP.match(p.name) or any(r.search(p.name) for r in left_out):
                continue
            try:
                if p.is_dir():
                    if depth < MAX_DEPTH:
                        stack.append((p, depth + 1))
                elif TEXT.search(p.name):
                    size = p.stat().st_size
                    if size <= MAX_FILE and total + size <= MAX_TOTAL:
                        wanted[p.relative_to(folder).as_posix()] = p
                        total += size
            except OSError:
                continue
    for rel, p in wanted.items():
        try:
            text = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.exists() or target.read_text(encoding="utf-8", errors="replace") != text:
            target.write_text(text, encoding="utf-8")
    for old in sorted(dest.rglob("*"), reverse=True):     # (what is no longer in the project goes from the copy too)
        rel = old.relative_to(dest).as_posix()
        if old.is_file() and rel not in wanted:
            old.unlink()
        elif old.is_dir() and not any(old.iterdir()):
            old.rmdir()
    return dest


class Place:
    def __init__(self, folder, app, key, skip=()):
        self.folder, self.app, self.key, self.skip = folder, app, key, tuple(skip)

    def work(self):
        """The folder the assistant reads: the project, or (in a sandbox) a scratch copy of its text."""
        return sync(self.folder, scratch_dir(self.app, self.key), self.skip) if reached(self.folder) else self.folder

    def records(self):
        return self.folder / "assistant" / "conversations" if reached(self.folder) else self.folder / ".assistant"

    def settings(self):
        if reached(self.folder):
            return Path(os.environ.get("BUGALUG_DATA") or tempfile.gettempdir()) / "assistant" / self.app / f"{self.key}.json"
        return self.folder / ".assistant" / "settings.json"


def on_folder(folder, key, app="app", skip=()):
    """The assistant's place for this project. `skip`: names (regular expressions) never copied to the scratch folder, as `^scenes$`."""
    return Place(folder, app, key, skip)
