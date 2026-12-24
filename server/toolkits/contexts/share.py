"""Sharing a project through git, in words that need no git: send my work, get others' work, and when two people
changed the same thing, show both and let the person choose. Also getting a project someone shared, and choosing a
folder. Standard library only.

Nothing here runs unless the person asks. A shared project has one history that everyone adds to; nothing is ever
overwritten or thrown away, and a clash leaves everything as it was until the person has chosen.
"""
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from . import github

ADDRESS = re.compile(r"^(https://|ssh://|git@[\w.-]+:|/|~/)[^\s]+$")  # no "ext::" or other helpers that run programs
ME = ("-c", "user.name=Shared project", "-c", "user.email=shared@localhost")
SHOWN = 200_000  # the most of one version of a file shown to choose from
KEEP = ("mine", "theirs", "both", "text")


def folders(path="", marker=""):
    """The folders inside one folder of the home directory, for choosing a project. Hidden ones are left out.
    `marker`: the file that makes a folder a project of this app."""
    home = Path.home().resolve()
    here = Path(path or home).expanduser().resolve()
    if not here.is_relative_to(home) or not here.is_dir():
        here = home
    found = []
    try:
        entries = sorted(here.iterdir(), key=lambda p: p.name.lower())
    except OSError:
        entries = []
    for p in entries:
        try:
            if p.name.startswith(".") or not p.is_dir():
                continue
            found.append({"name": p.name, "path": str(p), "project": bool(marker) and (p / marker).is_file()})
        except OSError:
            continue
    return {"path": str(here), "parent": "" if here == home else str(here.parent),
            "project": bool(marker) and (here / marker).is_file(), "folders": found}


def _run(folder, *args, ok=True):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")  # never stop to ask for a password nobody can type
    env.update(github.git_env())  # signed in to GitHub: its https addresses work
    env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
    try:
        r = subprocess.run(["git", "-c", "protocol.ext.allow=never", *args], cwd=folder, capture_output=True, env=env,
                           timeout=180)
    except FileNotFoundError:
        raise ValueError("Sharing needs git, which isn't installed.") from None
    except subprocess.TimeoutExpired:
        raise ValueError("That took too long; check the connection and try again.") from None
    if ok and r.returncode:
        raise ValueError((r.stderr or r.stdout).decode("utf-8", "replace").strip()[-600:] or f"git {args[0]} failed")
    return r


def _out(folder, *args, ok=True):
    return _run(folder, *args, ok=ok).stdout.decode("utf-8", "replace").strip()


def _plain(why):
    """A git failure as one plain sentence for someone who doesn't know git."""
    low = why.lower()
    if "took too long" in low or "could not resolve" in low or "unable to access" in low or "could not read from remote" in low \
            or "connection" in low or "network" in low or "unable to connect" in low:
        return "can't reach the shared copy (check the connection)."
    if "rejected" in low or "non-fast-forward" in low or "fetch first" in low or "failed to push" in low:
        return "the shared copy refused it, probably because it changed again. Try Send in a moment."
    if "authentication" in low or "permission denied" in low or "403" in low or "denied" in low:
        return "you aren't allowed to send there (check you're signed in)."
    if "save (or discard)" in low:
        return "some changes aren't saved yet; save or discard them, then send."
    if "unrelated histories" in low or "already holds something else" in low:
        return "the shared copy already holds something else."
    return "it couldn't be sent just now."


def _address(address):
    address = (address or "").strip()
    if not ADDRESS.match(address):
        raise ValueError("Give the address of the shared copy, e.g. git@github.com:you/name.git")
    return os.path.expanduser(address) if address.startswith("~/") else address


def clone(address, parent, marker=""):
    """Get a project someone shared, into a new folder inside `parent`. Returns the folder.
    marker: the file that must be in it (so what arrives really is one of this app's projects)."""
    address = _address(address)
    parent = Path(parent).expanduser().resolve()
    parent.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^\w.-]+", "-", re.split(r"[/:]", address.rstrip("/"))[-1].removesuffix(".git")).strip("-.") or "project"
    dest, n = parent / name, 2
    while dest.exists():
        dest, n = parent / f"{name}-{n}", n + 1
    try:  # no links from someone else's project to files elsewhere on this computer
        _run(parent, "clone", "-q", "-c", "core.symlinks=false", "--", address, str(dest))
        if marker and not (dest / marker).is_file():
            raise ValueError("That isn't one of this app's projects.")
    except ValueError:
        shutil.rmtree(dest, ignore_errors=True)  # ours, just made
        raise
    return dest


class Sharing:
    """One project folder. leave_out: file patterns that stay on this computer (large media, private notes).
    auto_save=False: for an app where the person saves deliberately. Only what they saved is sent, and others'
    changes wait while something unsaved is in the way."""

    def __init__(self, root, leave_out=(), auto_save=True, folder=".bugalug"):
        if not isinstance(root, (str, os.PathLike)):
            raise LookupError("Sharing isn't available while the app runs in its sandbox yet: it needs the project's folder itself.")
        self.root, self.leave_out, self.auto_save = Path(root), tuple(leave_out), auto_save
        self.folder = folder  # the context's own settings folder (its manifest lives there too)

    # ------------------------------------------------------------------ this person's choices about sharing

    def _settings_file(self):
        """Kept in <folder>/state/, which stays on this computer (never in the project's history, never sent):
        whether to send is each person's own choice, not something a collaborator's copy should inherit."""
        return self.root / self.folder / "state" / "sharing.json"

    def settings(self):
        try:
            found = json.loads(self._settings_file().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            found = {}
        return {"send_after_saving": found.get("send_after_saving") is True}  # off unless chosen

    def set_send_after_saving(self, on):
        if self._own_repository():  # keep it out of the history without touching any tracked file
            exclude = Path(self.out("rev-parse", "--git-path", "info/exclude"))
            exclude = exclude if exclude.is_absolute() else self.root / exclude
            line = f"/{self.folder.strip('/')}/state/"
            have = exclude.read_text(encoding="utf-8").splitlines() if exclude.is_file() else []
            if line not in have:
                exclude.parent.mkdir(parents=True, exist_ok=True)
                exclude.write_text("\n".join([*have, line]) + "\n", encoding="utf-8")
        f = self._settings_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({**self.settings(), "send_after_saving": bool(on)}) + "\n", encoding="utf-8")
        return self.settings()

    def git(self, *args, ok=True):
        return _run(self.root, *args, ok=ok)

    def out(self, *args, ok=True):
        return _out(self.root, *args, ok=ok)

    def _own_repository(self):
        """Its own repository (not merely a folder inside some other one)."""
        r = self.git("rev-parse", "--show-toplevel", ok=False)
        return r.returncode == 0 and Path(r.stdout.decode().strip()).resolve() == self.root.resolve()

    def _address_now(self):
        r = self.git("remote", "get-url", "origin", ok=False)
        return r.stdout.decode().strip() if r.returncode == 0 else ""

    def _theirs(self):
        """The shared copy's latest as last fetched (a commit), or ""."""
        branch = self.out("symbolic-ref", "--short", "HEAD", ok=False)
        for ref in (f"origin/{branch}", "origin/HEAD"):
            r = self.git("rev-parse", "-q", "--verify", f"refs/remotes/{ref}", ok=False)
            if r.returncode == 0:
                return r.stdout.decode().strip()
        return ""

    def status(self, look=False):
        """{"address" ("" if not shared), "unsaved" (files not saved), "unsent" (saved versions not yet sent),
        "incoming" (versions others sent that aren't here), "who" (their names), "reachable"}
        look: ask the shared copy what's new first. Looking changes none of the person's files."""
        nothing = {"address": "", "unsaved": 0, "unsent": 0, "incoming": 0, "who": [], "reachable": True,
                   **self.settings()}
        if not self._own_repository():
            return nothing
        address = self._address_now()
        reachable = not (look and address) or self.git("fetch", "-q", "origin", ok=False).returncode == 0
        theirs = self._theirs() if address else ""
        count = lambda span: int(n) if (n := self.out("rev-list", "--count", "--no-merges", span, ok=False)).isdigit() else 0
        who = self.out("log", "--no-merges", "--format=%an", f"HEAD..{theirs}", ok=False).splitlines() if theirs else []
        span = f"{theirs}..HEAD" if theirs else "HEAD"
        unsent = count(span) if address else 0
        if address and not unsent and self.out("rev-list", "--count", span, ok=False) not in ("", "0"):
            unsent = 1  # only a merge is waiting: still something to send
        return {"address": address, "unsaved": len(self.out("status", "--porcelain").splitlines()),
                "unsent": unsent, "incoming": count(f"HEAD..{theirs}") if theirs else 0, "who": sorted(set(who)),
                "reachable": reachable, **self.settings()}

    def _commit(self, *args):
        if self.git("commit", "-q", *args, ok=False).returncode:  # no git identity set up
            self.git(*ME, "commit", "-q", *args)

    def save(self, message="Shared project: my changes"):
        """Everything here into the project's history (made now if there is none)."""
        if not self._own_repository():
            self.git("init", "-q")
        if self.git("rev-parse", "-q", "--verify", "MERGE_HEAD", ok=False).returncode == 0:
            raise ValueError("This project is in the middle of a merge made outside the app: finish or cancel it first.")
        if self.leave_out:
            ignore = self.root / ".gitignore"
            have = ignore.read_text(encoding="utf-8").splitlines() if ignore.is_file() else []
            missing = [p for p in self.leave_out if p not in have]
            if missing:
                ignore.write_text("\n".join([*have, *missing]) + "\n", encoding="utf-8")
        if not self.auto_save:
            return
        self.git("add", "-A")
        if self.git("diff", "--cached", "--quiet", ok=False).returncode:
            self._commit("-m", message)

    def connect(self, address):
        address = _address(address)
        self.save()
        if not self.auto_save and self.git("rev-parse", "-q", "--verify", "HEAD", ok=False).returncode:
            raise ValueError("Save this project first: there's nothing in its history to share yet.")
        self.git("remote", "set-url" if self._address_now() else "add", "origin", address)

    def get(self):
        """Bring in what others sent. {"changed": bool, "clashes": [...], "theirs": commit}. With clashes, nothing
        here has changed: show them and call resolve()."""
        if not self._own_repository() or not self._address_now():
            raise ValueError("This project isn't shared yet.")
        self.save()
        self.git("fetch", "-q", "origin")
        theirs = self._theirs()
        nothing = {"changed": False, "clashes": [], "theirs": theirs}
        if not theirs or self.git("merge-base", "--is-ancestor", theirs, "HEAD", ok=False).returncode == 0:
            return nothing
        if not self.auto_save and self.git("merge-base", "--is-ancestor", "HEAD", theirs, ok=False).returncode == 0:
            # only they moved on: it arrives beside unsaved work, and git refuses if it would touch any of it
            if self.git("merge", "--ff-only", "-q", theirs, ok=False).returncode:
                raise ValueError("Save (or discard) your changes first: theirs touch the same files.")
            return {**nothing, "changed": True}
        self._must_be_saved()
        r = self._merge(theirs)
        if r.returncode == 0:
            self._commit("--no-edit")
            return {**nothing, "changed": True}
        try:
            clashes = [self._clash(f) for f in self._unmerged()]
        finally:
            self.git("merge", "--abort", ok=False)
        if not clashes:
            why = r.stderr.decode("utf-8", "replace")
            if "unrelated histories" in why:
                raise ValueError("That address already holds something else. Share to an empty one.")
            raise ValueError("Couldn't bring the changes in: " + why.strip()[-400:])
        return {**nothing, "clashes": clashes}

    def _must_be_saved(self):
        """Without auto_save: a merge (and backing out of one) mustn't touch work that isn't in the history."""
        if not self.auto_save and self.out("status", "--porcelain", "--untracked-files=no"):
            raise ValueError("Save (or discard) your changes first, then get the others' changes.")

    def _merge(self, theirs):
        r = self.git("merge", "--no-commit", "--no-ff", theirs, ok=False)
        if r.returncode and b"mail" in r.stderr:  # no git identity set up
            r = self.git(*ME, "merge", "--no-commit", "--no-ff", theirs, ok=False)
        return r

    def _unmerged(self):
        return [f for f in self.git("diff", "--name-only", "--diff-filter=U", "-z").stdout.decode().split("\0") if f]

    def _side(self, file, stage):
        """One side of a clashing file (2: mine, 3: theirs), or None if that side deleted it."""
        r = self.git("show", f":{stage}:{file}", ok=False)
        return r.stdout if r.returncode == 0 else None

    def _clash(self, file):
        mine, theirs = self._side(file, 2), self._side(file, 3)
        binary = any(b is not None and b"\0" in b[:8000] for b in (mine, theirs))
        text = lambda b: None if b is None or binary else b.decode("utf-8", "replace")[:SHOWN]
        return {"file": file, "mine": text(mine), "theirs": text(theirs), "binary": binary,
                "mine_deleted": mine is None, "theirs_deleted": theirs is None}

    def resolve(self, theirs, choices):
        """The person chose for every clashing file: {file: {"keep": "mine"|"theirs"|"both"|"text", "text": …}}.
        "both" keeps mine and puts theirs beside it as a copy. If others have sent more since, returns the
        clashes afresh instead."""
        self.save()
        self.git("fetch", "-q", "origin")
        if self._theirs() != theirs:
            return self.get()
        self._must_be_saved()
        self._merge(theirs)
        try:
            for file in self._unmerged():
                choice = choices.get(file) or {}
                keep = choice.get("keep")
                if keep not in KEEP:
                    raise ValueError(f"Choose what to keep for {file}.")
                self._apply(file, keep, choice.get("text"))
            self._commit("--no-edit")
        except (ValueError, OSError):
            self.git("merge", "--abort", ok=False)
            raise
        return {"changed": True, "clashes": [], "theirs": theirs}

    def _apply(self, file, keep, text):
        mine, theirs = self._side(file, 2), self._side(file, 3)
        path = self.root / file
        if keep == "text":
            if text is None:
                raise ValueError(f"Write what {file} should say.")
            path.write_text(text, encoding="utf-8")
        else:
            if keep == "both" and mine is not None and theirs is not None:
                copy, n = path.with_name(f"{path.stem} (theirs){path.suffix}"), 2
                while copy.exists():
                    copy, n = path.with_name(f"{path.stem} (theirs {n}){path.suffix}"), n + 1
                copy.write_bytes(theirs)
                self.git("add", "--", str(copy.relative_to(self.root)))
            content = theirs if keep == "theirs" or mine is None and keep == "both" else mine
            if content is None:
                self.git("rm", "-q", "-f", "--", file)
                return
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        self.git("add", "--", file)

    def send(self):
        """Get others' work, then send mine. Returns get()'s result plus "sent"."""
        got = self.get()
        if got["clashes"]:
            return {**got, "sent": False}
        self.git("push", "-q", "-u", "origin", "HEAD")
        return {**got, "sent": True}

    def after_save(self):
        """Call right after the person saved. If they chose "Send after saving", do what Send does; if that can't
        be done the save stands and the reason is said plainly. {"tried": bool, "sent": bool, "message": str,
        "clash": bool}. Nothing is ever pushed unless the choice is on and the project already has a shared copy."""
        did = {"tried": False, "sent": False, "message": "", "clash": False}
        if not self.settings()["send_after_saving"]:
            return did
        not_sent = lambda why: {**did, "tried": True, "message": f"Saved, not sent: {why}"}
        try:
            if not self._own_repository() or not self._address_now():
                return not_sent("this project isn't shared anywhere yet.")
            got = self.send()
        except ValueError as e:
            return not_sent(_plain(str(e)))
        if got["clashes"]:
            return {**not_sent("you and someone else changed the same thing. Open Share to choose what to keep."),
                    "clash": True}
        return {**did, "tried": True, "sent": True, "message": "Saved and sent."}
