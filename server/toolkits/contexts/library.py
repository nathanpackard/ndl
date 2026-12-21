"""A person's workspaces in an app (contexts): where they are, and making, filing and versioning them.

A context is a folder the person owns, kept in git, marked by `<folder>/context.json` (folder is the
app's answer, `.bugalug` by default): {"app", "title", "subtitle", "author", …}. The toolkit reads and
writes only the generic keys; anything else an app keeps there is left exactly as it is.

The list of contexts is per person, shared by every app and by Bugalug itself
(`~/.bugalug/contexts.json`, or $BUGALUG_HOME): just where each one lives, which app it belongs to, and
how it's filed (archived, when last opened, which context it's a version of). Everything else is read
from the context's own manifest, so a context moved by hand can simply be added again.

  - create:     a new context from the app's starter folder, its placeholders filled, as its own git repo
  - add:        an existing folder (set up as a context only when asked)
  - version:    a git branch of a context, checked out in its own folder beside it (git worktree): it
                shares the history and starts from the last save, yet opens as a context of its own
  - duplicate:  a separate copy, history included, sharing nothing afterwards
  - trash:      the folder moves to ~/.bugalug/trash/; nothing is erased (a version's branch stays)
"""

import json
import os
import re
import shutil
import subprocess
import time
from datetime import date, datetime
from pathlib import Path

TEXT_SUFFIXES = {".md", ".json", ".txt", ".yaml", ".yml", ""}


def bugalug_home():
    return Path(os.environ.get("BUGALUG_HOME", Path.home() / ".bugalug"))


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)


def _commit(path, *args):
    """Commit with the person's git identity, or the app's when none is set."""
    if _git(path, "commit", "-q", *args).returncode:
        _git(path, "-c", "user.name=Bugalug", "-c", "user.email=bugalug@localhost", "commit", "-q", *args)


def slug(text):
    return re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")[:60] or "untitled"


def clean(text):
    return re.sub(r"\s+", " ", text or "").strip()


class Library:
    def __init__(self, app_id, folder=".bugalug", starter=None, fill=None, skip=("README.md",), noun="project",
                 registry=None, trash=None):
        """app_id: whose contexts; folder: the settings folder inside each; starter: the folder a new
        one starts from (None: empty); fill(meta) -> {placeholder: value} for the starter's text files
        (default: {title}, {subtitle}, {author}, {date}); skip: starter files not copied."""
        self.app = app_id
        self.folder = folder
        self.starter = Path(starter) if starter else None
        self.fill = fill or (lambda m: {"{title}": m["title"], "{subtitle}": m.get("subtitle", ""),
                                        "{author}": m.get("author", ""), "{date}": f"{date.today():%Y-%m-%d}",
                                        "{subtitle_dash}": f": {m['subtitle']}" if m.get("subtitle") else "",
                                        "{subtitle_line}": f"*{m['subtitle']}*\n\n" if m.get("subtitle") else ""})
        self.skip = set(skip)
        self.noun = noun
        self.registry = Path(registry) if registry else bugalug_home() / "contexts.json"
        self.trash_dir = (Path(trash) if trash else bugalug_home() / "trash") / app_id

    # ------------------------------------------------------------------ the manifest

    def marker(self, path):
        return Path(path) / self.folder / "context.json"

    def is_context(self, path):
        return self.marker(path).is_file()

    def manifest(self, path):
        try:
            return json.loads(self.marker(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def _write_manifest(self, path, **changes):
        m = self.manifest(path)
        m.update(changes)
        self.marker(path).parent.mkdir(parents=True, exist_ok=True)
        self.marker(path).write_text(json.dumps(m, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    def _ensure_ignored(self, path):
        ignore = Path(path) / self.folder / ".gitignore"
        if not ignore.exists():
            ignore.parent.mkdir(parents=True, exist_ok=True)
            ignore.write_text("# The app's per-machine state for this context\nstate/\ncache/\n", encoding="utf-8")

    # ------------------------------------------------------------------ the person's list

    def _load(self):
        try:
            data = json.loads(self.registry.read_text(encoding="utf-8"))
            return data if isinstance(data.get("contexts"), list) else {"contexts": []}
        except (OSError, json.JSONDecodeError):
            return {"contexts": []}

    def _save(self, data):
        self.registry.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.registry.with_name(self.registry.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        tmp.replace(self.registry)

    def _entry(self, data, path):
        return next((c for c in data["contexts"] if c["path"] == str(path) and c.get("app") == self.app), None)

    def remember(self, path, opened=True, **extra):
        path = Path(path).resolve()
        data = self._load()
        e = self._entry(data, path)
        if not e:
            e = {"path": str(path), "app": self.app, "added": time.time(), "archived": False}
            data["contexts"].append(e)
        if opened:
            e["opened"] = time.time()
        e.update(extra)
        self._save(data)

    def last_opened(self):
        """The context opened most recently (or, if none was opened yet, added most recently) that's
        still there and not archived, or None."""
        mine = [c for c in self._load()["contexts"] if c.get("app") == self.app and not c.get("archived")
                and self.is_context(c["path"])]
        return Path(max(mine, key=lambda c: (c.get("opened") or 0, c.get("added") or 0))["path"]) if mine else None

    def branch(self, path):
        r = _git(path, "rev-parse", "--abbrev-ref", "HEAD")
        return r.stdout.strip() if r.returncode == 0 else None

    def ahead_behind(self, version, original):
        r = _git(version, "rev-list", "--left-right", "--count", f"HEAD...{self.branch(original)}")
        try:
            a, b = map(int, r.stdout.split())
            return a, b
        except ValueError:
            return 0, 0

    def list(self, current=None):
        """Every context of this app, most recently opened first, each version right after its original."""
        current = str(Path(current).resolve()) if current else None
        out = []
        for c in self._load()["contexts"]:
            if c.get("app") != self.app:
                continue
            exists = self.is_context(c["path"])
            m = self.manifest(c["path"]) if exists else {}
            item = {"path": c["path"], "title": m.get("title") or Path(c["path"]).name,
                    "subtitle": m.get("subtitle", ""), "author": m.get("author", ""),
                    "archived": bool(c.get("archived")), "opened": c.get("opened"), "added": c.get("added"),
                    "exists": exists, "current": c["path"] == current,
                    "branch": self.branch(c["path"]) if exists else None, "version_of": c.get("version_of"),
                    "ahead": 0, "behind": 0}
            if exists and item["version_of"] and self.is_context(item["version_of"]):
                item["ahead"], item["behind"] = self.ahead_behind(c["path"], item["version_of"])
            out.append(item)
        out.sort(key=lambda b: -(b["opened"] or b["added"] or 0))
        paths = {x["path"] for x in out}
        originals = [b for b in out if not b["version_of"] or b["version_of"] not in paths]
        versions = lambda o: [v for v in out if v["version_of"] == o["path"]]
        originals.sort(key=lambda o: not (o["current"] or any(v["current"] for v in versions(o))))
        return [b for o in originals for b in [o, *versions(o)]]

    # ------------------------------------------------------------------ making and filing

    def _free(self, parent, name):
        p = Path(parent).expanduser().resolve() / name
        n = 2
        while p.exists():
            p = p.with_name(f"{name}-{n}")
            n += 1
        return p

    def create(self, title, parent, subtitle="", author="", **extra):
        """A new context from the starter, as its own git repository. Returns its folder."""
        title = clean(title)
        if not title:
            raise ValueError(f"A {self.noun} needs a title.")
        parent = Path(parent).expanduser()
        if not parent.is_dir():
            raise ValueError(f"There's no folder {parent}.")
        dest = self._free(parent, slug(title))
        meta = {"title": title, "subtitle": clean(subtitle), "author": clean(author), **extra}
        if self.starter and self.starter.is_dir():
            shutil.copytree(self.starter, dest, ignore=shutil.ignore_patterns(*self.skip, "__pycache__"))
            values = self.fill(meta)
            for f in dest.rglob("*"):
                if f.is_file() and f.suffix in TEXT_SUFFIXES:
                    text = f.read_text(encoding="utf-8")
                    for k, v in values.items():
                        text = text.replace(k, json.dumps(v)[1:-1] if f.suffix == ".json" else v)
                    f.write_text(text, encoding="utf-8")
        else:
            dest.mkdir(parents=True)
        self._write_manifest(dest, **{"app": self.app, **{k: v for k, v in meta.items() if v != ""}})
        self._ensure_ignored(dest)
        _git(dest, "init", "-q")
        _git(dest, "add", "-A")
        _commit(dest, "-m", f"New {self.noun}: {title}")
        self.remember(dest, opened=False)
        return dest

    def add(self, path, setup=False, title=None):
        """Add a folder that isn't in the list yet. A folder that isn't a context yet is made one only
        when asked (setup=True). Returns {"path", "added"} or {"path", "needs_setup", "title"}."""
        p = Path(path or "").expanduser().resolve()
        if not p.is_dir():
            raise ValueError(f"There's no folder {p}.")
        if self.is_context(p):
            self.remember(p, opened=False)
            return {"path": str(p), "added": True, "needs_setup": False, "title": self.manifest(p).get("title", p.name)}
        title = clean(title) or re.sub(r"[-_]+", " ", p.name).strip().title() or "Untitled"
        if not setup:
            return {"path": str(p), "added": False, "needs_setup": True, "title": title}
        self._write_manifest(p, app=self.app, title=title)
        self._ensure_ignored(p)
        if not self.branch(p):
            _git(p, "init", "-q")
            _git(p, "add", "-A")
            _commit(p, "-m", f"Set up as a {self.noun}: {title}")
        self.remember(p, opened=False)
        return {"path": str(p), "added": True, "needs_setup": False, "title": title}

    def rename(self, path, title):
        title = clean(title)
        if not title:
            raise ValueError(f"A {self.noun} needs a title.")
        if not self.is_context(path):
            raise LookupError(f"That folder isn't a {self.noun} any more.")
        self._write_manifest(path, title=title)

    def version(self, path, name):
        """A new version: a branch of the context, in its own folder beside it. Returns the folder."""
        src = Path(path).resolve()
        name = clean(name)
        if not name:
            raise ValueError("A version needs a name, like “short edition”.")
        if not self.is_context(src):
            raise LookupError(f"That folder isn't a {self.noun} any more.")
        if not self.branch(src):
            raise ValueError(f"That {self.noun} isn't kept in git, so it can't have versions.")
        new_branch, n = slug(name), 2
        while _git(src, "show-ref", "--verify", "--quiet", f"refs/heads/{new_branch}").returncode == 0:
            new_branch, n = f"{slug(name)}-{n}", n + 1
        dest = self._free(src.parent, f"{src.name}--{new_branch}")
        r = _git(src, "worktree", "add", "-q", "-b", new_branch, str(dest))
        if r.returncode:
            raise ValueError(f"Couldn't make the version: {r.stderr.strip()}")
        self._write_manifest(dest, title=f"{self.manifest(src).get('title') or src.name} ({name})")
        _commit(dest, "-m", f"New version: {name}", "--", str(self.marker(dest).relative_to(dest)))
        self.remember(dest, opened=False, version_of=str(src))
        return dest

    def duplicate(self, path, title=None):
        """A separate copy, history included, beside the original (without the app's per-machine state)."""
        src = Path(path).resolve()
        if not self.is_context(src):
            raise LookupError(f"That folder isn't a {self.noun} any more.")
        title = clean(title) or f"{self.manifest(src).get('title') or src.name} (copy)"
        dest = self._free(src.parent, slug(title))
        folder = self.folder.strip("/")
        shutil.copytree(src, dest, ignore=lambda d, names: {"state", "cache"} & set(names)
                        if Path(d).name == folder else set())
        self._write_manifest(dest, title=title)
        self.remember(dest, opened=False)
        return dest

    def archive(self, path, archived=True):
        data = self._load()
        e = self._entry(data, Path(path).resolve())
        if not e:
            raise LookupError(f"That {self.noun} isn't in the list.")
        e["archived"] = bool(archived)
        self._save(data)

    def trash(self, path, current=None):
        """Take a context out of the list and move its folder to the trash (nothing is erased)."""
        path = Path(path).resolve()
        if current and path == Path(current).resolve():
            raise ValueError(f"That's the {self.noun} that's open; open another one first.")
        data = self._load()
        e = self._entry(data, path)
        if not e:
            raise LookupError(f"That {self.noun} isn't in the list.")
        if any(c.get("version_of") == str(path) and Path(c["path"]).exists() for c in data["contexts"]):
            raise ValueError(f"This {self.noun} has versions; move them to the trash first (they share its history).")
        moved = None
        if path.exists():
            self.trash_dir.mkdir(parents=True, exist_ok=True)
            moved = self.trash_dir / f"{path.name}-{datetime.now():%Y%m%d-%H%M%S}"
            if (path / ".git").is_file():  # a version (a git worktree): keep a copy, let git forget the folder
                shutil.copytree(path, moved, ignore=shutil.ignore_patterns(".git"))
                if _git(path, "worktree", "remove", "--force", str(path)).returncode:
                    shutil.rmtree(path)
                    original = e.get("version_of")
                    if original and Path(original).is_dir():
                        _git(original, "worktree", "prune")
            else:
                shutil.move(str(path), moved)
        data["contexts"] = [c for c in data["contexts"] if not (c["path"] == str(path) and c.get("app") == self.app)]
        self._save(data)
        return moved
