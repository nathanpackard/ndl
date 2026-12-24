"""Several people on one git repository: each on their own branch, publishing into the main one.

Standard library only, so Bugalug itself uses this same module for apps' code (bugalug/builtin.py loads it),
and apps use it for their users' work (a book with several editors). One implementation, one set of tests.

    team = Branches(repo, state_file)       # state_file: where the main branch and each person's branch are kept
    team.ensure("ann")                      # Ann works on dev/ann (made from wherever the repo was, keeping her unsaved work)
    team.unpublished("ann")                 # saved versions on dev/ann not yet in main
    team.catch_up("ann")                    # bring what others published into dev/ann (a clash stops cleanly)
    team.publish("ann", check=run_tests)    # catch up, check, then move main to dev/ann's commit

Nobody merges by hand: a clean merge just happens; a clash stops with everything left as it was, and says so.
(Resolving clashes with the AI, shown to both people, is the next step: see AGENTS.md.)
"""

import os
import json
import re
import subprocess
from pathlib import Path


def slug(name):
    name = (name or "").strip()
    return re.sub(r"[^a-z0-9]+", "-", (name.split()[0] if name.split() else name).lower()).strip("-") or "me"


class Branches:
    def __init__(self, repo, state_file, prefix="dev/"):
        if not isinstance(repo, (str, os.PathLike)):   # (an app in a sandbox is given its data space's folder, which is not a path on this disk)
            raise LookupError("Branches aren't available while the app runs in its sandbox yet: they need the repository's folder itself.")
        self.repo, self.state_file, self.prefix = Path(repo), Path(state_file), prefix

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.repo, capture_output=True, text=True)

    def _git_or_as_bugalug(self, *args):
        """A git command that may need an identity (merge commits): the person's, else Bugalug's."""
        r = self.git(*args)
        if r.returncode and ("identity" in r.stderr or "user.email" in r.stderr):
            r = self.git("-c", "user.name=Bugalug", "-c", "user.email=bugalug@localhost", *args)
        return r

    def _saved(self):
        try:
            return json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {}

    def _exists(self, name):
        return self.git("show-ref", "--verify", "--quiet", f"refs/heads/{name}").returncode == 0

    def current(self):
        return self.git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()

    def info(self, person):
        """{"main", "mine", "people"} once this person has a branch, else None."""
        saved = self._saved()
        mine = (saved.get("people") or {}).get(person)
        return {"main": saved["main"], "mine": mine, "people": saved.get("people") or {}} if mine and saved.get("main") else None

    def ensure(self, person):
        """Put the repository on this person's branch. Returns the branch's name if it changed, else None."""
        if self.git("rev-parse", "--git-dir").returncode:
            return None
        saved = self._saved()
        people = saved.get("people") or {}
        mine = people.get(person) or f"{self.prefix}{slug(person)}"
        current = self.current()
        if current == mine and saved.get("main"):
            return None
        if current in ("", "HEAD") or self.git("rev-parse", "-q", "--verify", "MERGE_HEAD").returncode == 0:
            return None  # detached, or in the middle of a merge: leave it alone
        main = saved.get("main") or (current if not current.startswith(self.prefix) else next(
            (n for n in ("main", "master") if self._exists(n)), current))
        r = self.git("switch", mine) if self._exists(mine) else self.git("switch", "-c", mine)
        if r.returncode:
            return None  # e.g. unsaved work that would clash: try again later
        people[person] = mine
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(json.dumps({"main": main, "people": people}), encoding="utf-8")
        return mine

    def unpublished(self, person):
        b = self.info(person)
        if not b:
            return 0
        r = self.git("rev-list", "--count", f"{b['main']}..{b['mine']}")
        return int(r.stdout.strip() or 0) if r.returncode == 0 else 0

    def behind(self, person):
        """Published versions this person's branch doesn't have yet."""
        b = self.info(person)
        if not b:
            return 0
        r = self.git("rev-list", "--count", f"{b['mine']}..{b['main']}")
        return int(r.stdout.strip() or 0) if r.returncode == 0 else 0

    def catch_up(self, person):
        """Bring what others published into this person's branch. Returns None, or why not (a clash leaves
        everything exactly as it was)."""
        b = self.info(person)
        if not b:
            return "There's no branch of yours here yet."
        if self.git("merge-base", "--is-ancestor", b["main"], b["mine"]).returncode == 0:
            return None
        if self.git("status", "--porcelain").stdout.strip():
            return "There are unsaved changes: save them first, then catch up."
        if self._git_or_as_bugalug("merge", "--no-edit", b["main"]).returncode:
            self.git("merge", "--abort")
            return (f"What's been published to {b['main']} clashes with your changes on {b['mine']}: "
                    "the same lines were changed differently. Nothing was changed.")
        return None

    def publish(self, person, check=None):
        """Catch up, check (check() returns None or why not), then move main to this person's commit.
        Returns (commit, None) or (None, why not)."""
        b = self.info(person)
        if not b:
            return None, "There's no branch of yours here yet."
        if self.current() != b["mine"]:
            return None, f"You're not on your branch ({b['mine']})."
        if self.git("status", "--porcelain").stdout.strip():
            return None, "There are unsaved changes: save them as a version first (or discard them)."
        problem = self.catch_up(person)
        if problem:
            return None, "Not published: " + problem[0].lower() + problem[1:]
        if check:
            problem = check()
            if problem:
                return None, problem
        old, sha = self.git("rev-parse", b["main"]).stdout.strip(), self.git("rev-parse", b["mine"]).stdout.strip()
        if old == sha:
            return None, "Nothing new to publish."
        r = self.git("update-ref", f"refs/heads/{b['main']}", sha, old)
        if r.returncode:
            return None, f"Couldn't move {b['main']}: {r.stderr.strip()}"
        return sha, None
