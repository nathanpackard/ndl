"""contexts toolkit (its team side, once the git-collaboration toolkit): contract tests, run in every app that uses it. Two people on one repository."""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.toolkits.contexts import Branches, collab_router as router


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@x", *args], cwd=cwd, capture_output=True,
                          text=True)


def save(repo, name, text, msg):
    (Path(repo) / name).write_text(text)
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", msg)


class TwoPeople(unittest.TestCase):
    """Ann works in the repository; Bo works in his own working copy of it (as each person will when hosted)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.repo = self.tmp / "book"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        save(self.repo, "ch1.md", "One.\n\nTwo.\n\nThree.\n", "start")
        self.state = self.tmp / "state" / "branches.json"
        self.ann = Branches(self.repo, self.state)
        self.assertEqual(self.ann.ensure("Ann Smith"), "dev/ann")
        self.bo_copy = self.tmp / "bo"
        git(self.repo, "worktree", "add", "-q", "-b", "dev/bo", str(self.bo_copy), "main")
        self.bo = Branches(self.bo_copy, self.state)
        s = json.loads(self.state.read_text())
        s["people"]["Bo"] = "dev/bo"
        self.state.write_text(json.dumps(s))

    def test_each_on_their_own_branch(self):
        self.assertEqual(self.ann.current(), "dev/ann")
        self.assertEqual(self.ann.info("Ann Smith"), {"main": "main", "mine": "dev/ann", "people": {"Ann Smith": "dev/ann", "Bo": "dev/bo"}})
        self.assertIsNone(self.ann.ensure("Ann Smith"))  # already
        self.assertIsNone(self.ann.info("Nobody"))

    def test_publish_and_catch_up(self):
        save(self.repo, "ch1.md", "One!\n\nTwo.\n\nThree.\n", "Ann edits one")
        self.assertEqual(self.ann.unpublished("Ann Smith"), 1)
        sha, problem = self.ann.publish("Ann Smith")
        self.assertIsNone(problem)
        self.assertEqual(git(self.repo, "rev-parse", "main").stdout.strip(), sha)
        self.assertEqual(self.bo.behind("Bo"), 1)                     # Bo doesn't have it yet
        save(self.bo_copy, "ch1.md", (self.bo_copy / "ch1.md").read_text().replace("Three.", "Three!"), "Bo edits three")
        sha, problem = self.bo.publish("Bo")                           # catches up first: different lines, clean
        self.assertIsNone(problem)
        self.assertEqual((self.bo_copy / "ch1.md").read_text(), "One!\n\nTwo.\n\nThree!\n")
        self.assertEqual(self.ann.behind("Ann Smith"), 2)
        self.assertIsNone(self.ann.catch_up("Ann Smith"))
        self.assertEqual((self.repo / "ch1.md").read_text(), "One!\n\nTwo.\n\nThree!\n")

    def test_a_clash_changes_nothing_and_says_so(self):
        save(self.repo, "ch1.md", "One.\n\nTwo, by Ann.\n\nThree.\n", "Ann")
        self.ann.publish("Ann Smith")
        save(self.bo_copy, "ch1.md", "One.\n\nTwo, by Bo.\n\nThree.\n", "Bo")
        before = git(self.bo_copy, "rev-parse", "HEAD").stdout
        sha, problem = self.bo.publish("Bo")
        self.assertIsNone(sha)
        self.assertIn("clashes", problem)
        self.assertEqual(git(self.bo_copy, "rev-parse", "HEAD").stdout, before)
        self.assertEqual(git(self.bo_copy, "status", "--porcelain").stdout, "")
        self.assertEqual((self.bo_copy / "ch1.md").read_text(), "One.\n\nTwo, by Bo.\n\nThree.\n")

    def test_publish_checks_first(self):
        save(self.repo, "ch1.md", "x\n", "Ann")
        (self.repo / "ch1.md").write_text("unsaved\n")
        self.assertIn("unsaved", self.ann.publish("Ann Smith")[1])
        git(self.repo, "checkout", "--", "ch1.md")
        self.assertEqual(self.ann.publish("Ann Smith", check=lambda: "the tests failed"), (None, "the tests failed"))
        self.assertNotEqual(git(self.repo, "rev-parse", "main").stdout, git(self.repo, "rev-parse", "dev/ann").stdout)
        self.assertIsNotNone(self.ann.publish("Ann Smith")[0])
        self.assertEqual(self.ann.publish("Ann Smith"), (None, "Nothing new to publish."))


class Api(unittest.TestCase):
    def test_round_trip(self):
        tmp = Path(tempfile.mkdtemp())
        git(tmp, "init", "-q", "-b", "main")
        save(tmp, "a.md", "a\n", "start")
        team = Branches(tmp, tmp / ".state" / "branches.json")
        app = FastAPI()
        app.include_router(router(lambda: team, person=lambda: "Ann"))
        c = TestClient(app)
        self.assertIsNone(c.get("/api/collab").json()["mine"])
        s = c.post("/api/collab/join").json()
        self.assertEqual((s["mine"], s["on_my_branch"], s["main"]), ("dev/ann", True, "main"))
        (tmp / ".gitignore").write_text(".state/\n")
        save(tmp, "a.md", "b\n", "edit")
        self.assertEqual(c.get("/api/collab").json()["unpublished"], 1)
        r = c.post("/api/collab/publish").json()
        self.assertTrue(r["ok"])
        self.assertEqual(c.get("/api/collab").json()["unpublished"], 0)
        self.assertTrue(c.post("/api/collab/catch-up").json()["ok"])


class InTheDataSpace(unittest.TestCase):
    def test_a_folder_that_is_not_a_path_on_this_disk_is_refused_plainly(self):
        class Folder:        # (what an app in a sandbox is given for a folder of its data space)
            pass
        with self.assertRaisesRegex(LookupError, "sandbox"):
            Branches(Folder(), "state.json")
