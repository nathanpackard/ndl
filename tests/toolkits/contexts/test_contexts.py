"""contexts toolkit: contract tests, run in every app that uses it (against the app's own copy).
Every test works in scratch folders, with its own list and trash: never the person's real ones."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.toolkits.contexts import History, Library, Sharing, clone, github, history_router, library_router, sharing_router


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@x", *args], cwd=cwd,
                          capture_output=True, text=True).stdout.strip()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.starter = self.tmp / "starter"
        (self.starter / "notes").mkdir(parents=True)
        (self.starter / "README.md").write_text("About the starter itself (not copied)")
        (self.starter / "notes" / "start.md").write_text("# {title}\n\nBy {author}, begun {date}.\n")
        (self.starter / "info.json").write_text('{"name": "{title}"}\n')
        self.lib = Library("test-app", folder=".bugalug", starter=self.starter, noun="cookbook",
                           registry=self.tmp / "home" / "contexts.json", trash=self.tmp / "home" / "trash")
        self.parent = self.tmp / "work"
        self.parent.mkdir()


class Library_(Base):
    def test_create_from_the_starter(self):
        p = self.lib.create('Mum\'s "Best" Recipes', self.parent, author="Ann")
        self.assertEqual(p.name, "mum-s-best-recipes")
        self.assertIn('# Mum\'s "Best" Recipes', (p / "notes" / "start.md").read_text())
        self.assertEqual(json.loads((p / "info.json").read_text())["name"], 'Mum\'s "Best" Recipes')  # JSON-safe
        self.assertFalse((p / "README.md").exists())
        m = json.loads((p / ".bugalug" / "context.json").read_text())
        self.assertEqual((m["app"], m["title"], m["author"]), ("test-app", 'Mum\'s "Best" Recipes', "Ann"))
        self.assertIn("state/", (p / ".bugalug" / ".gitignore").read_text())
        self.assertEqual(git(p, "log", "--format=%s"), 'New cookbook: Mum\'s "Best" Recipes')
        self.assertEqual(git(p, "status", "--porcelain"), "")
        self.assertEqual([i["title"] for i in self.lib.list()], ['Mum\'s "Best" Recipes'])
        again = self.lib.create('Mum\'s "Best" Recipes', self.parent)
        self.assertEqual(again.name, "mum-s-best-recipes-2")

    def test_refusals(self):
        with self.assertRaises(ValueError):
            self.lib.create("  ", self.parent)
        with self.assertRaises(ValueError):
            self.lib.create("x", self.tmp / "nowhere")
        with self.assertRaises(LookupError):
            self.lib.rename(self.parent, "x")

    def test_add_an_existing_folder(self):
        folder = self.parent / "old_notes"
        folder.mkdir()
        (folder / "a.md").write_text("hi")
        r = self.lib.add(folder)
        self.assertEqual((r["needs_setup"], r["added"], r["title"]), (True, False, "Old Notes"))
        self.assertFalse(self.lib.is_context(folder))  # nothing changed until asked
        r = self.lib.add(folder, setup=True)
        self.assertTrue(r["added"])
        self.assertTrue(self.lib.is_context(folder))
        self.assertIn("Set up as a cookbook", git(folder, "log", "--format=%s"))

    def test_versions_share_history_and_count_saves(self):
        p = self.lib.create("Pies", self.parent)
        v = self.lib.version(p, "Short edition")
        self.assertEqual(v.name, "pies--short-edition")
        self.assertEqual(self.lib.branch(v), "short-edition")
        self.assertEqual(self.lib.manifest(v)["title"], "Pies (Short edition)")
        (v / "notes" / "start.md").write_text("changed in the version\n")
        git(v, "commit", "-qam", "a change")
        items = self.lib.list()
        self.assertEqual([i["title"] for i in items], ["Pies", "Pies (Short edition)"])  # the version after it
        self.assertEqual((items[1]["ahead"], items[1]["behind"], items[1]["version_of"]), (2, 0, str(p)))
        self.assertEqual(self.lib.version(p, "Short edition").name, "pies--short-edition-2")  # a fresh branch name
        with self.assertRaises(ValueError):
            self.lib.trash(p)  # it has versions
        moved = self.lib.trash(v)
        self.assertTrue(moved.is_dir() and not v.exists())
        self.assertIn("short-edition", git(p, "branch", "--list", "short-edition"))  # the branch stays

    def test_duplicate_archive_trash(self):
        p = self.lib.create("Soups", self.parent)
        (p / ".bugalug" / "state").mkdir()
        (p / ".bugalug" / "state" / "position.json").write_text("{}")
        d = self.lib.duplicate(p)
        self.assertEqual(self.lib.manifest(d)["title"], "Soups (copy)")
        self.assertFalse((d / ".bugalug" / "state").exists())  # per-machine state isn't copied
        self.lib.archive(d)
        self.assertTrue(next(i for i in self.lib.list() if i["path"] == str(d))["archived"])
        with self.assertRaises(ValueError):
            self.lib.trash(p, current=p)  # the open one
        self.lib.trash(p)
        self.assertNotIn(str(p), [i["path"] for i in self.lib.list()])
        self.assertTrue(any((self.tmp / "home" / "trash" / "test-app").iterdir()))

    def test_each_app_sees_only_its_own(self):
        self.lib.create("Mine", self.parent)
        other = Library("other-app", registry=self.lib.registry, trash=self.tmp / "t2")
        other.create("Theirs", self.parent)
        self.assertEqual([i["title"] for i in self.lib.list()], ["Mine"])
        self.assertEqual([i["title"] for i in other.list()], ["Theirs"])
        later = self.lib.create("Later", self.parent)
        self.assertEqual(self.lib.last_opened(), later)  # none opened yet: the newest
        self.lib.remember(self.parent / "mine")
        self.assertEqual(self.lib.last_opened(), self.parent / "mine")
        self.lib.archive(self.parent / "mine")
        self.assertEqual(self.lib.last_opened(), later)  # archived ones aren't picked


class History_(Base):
    def setUp(self):
        super().setUp()
        self.ctx = self.lib.create("Book", self.parent)
        (self.ctx / "logs").mkdir()
        self.h = History(self.ctx, paths=["notes", "logs", "info.json"], bookkeeping=["logs"], restorable=["notes"])
        self.note = self.ctx / "notes" / "start.md"

    def test_save_versions_diff(self):
        self.assertEqual(self.h.unsaved(), [])
        self.assertIsNone(self.h.save("nothing"))
        self.note.write_text("# Book\n\nA new opening.\n")
        (self.ctx / "logs" / "talk.md").write_text("log")
        (self.ctx / "elsewhere.txt").write_text("not part of it")
        unsaved = {u["file"]: u for u in self.h.unsaved()}
        self.assertEqual(set(unsaved), {"notes/start.md", "logs/talk.md"})
        self.assertTrue(unsaved["logs/talk.md"]["bookkeeping"])
        self.assertIn("{+A new opening.+}", self.h.diff())
        self.assertNotIn("log", self.h.diff().split("@@")[-1].replace("opening", ""))  # records left out of the view
        ref = self.h.save("New opening")
        self.assertEqual(self.h.versions()[0]["ref"], ref)
        self.assertEqual(self.h.versions()[0]["subject"], "New opening")
        self.assertIn("{+A new opening.+}", self.h.diff(ref))
        self.assertEqual([u["file"] for u in self.h.unsaved()], [])
        self.assertIn("elsewhere.txt", git(self.ctx, "status", "--porcelain"))  # untouched

    def test_undo_and_bring_back(self):
        self.note.write_text("first\n")
        ref = self.h.save("First change")
        msg = self.h.undo(ref)
        self.assertIn("Undid “First change”", msg)
        self.assertNotEqual(self.note.read_text(), "first\n")
        undo_ref = self.h.versions()[0]["ref"]
        self.assertIn("Brought back “First change”", self.h.undo(undo_ref))
        self.assertEqual(self.note.read_text(), "first\n")

    def test_restore_and_discard(self):
        original = self.h.versions()[0]["ref"]
        self.note.write_text("later\n")
        self.h.save("Later")
        self.note.write_text("unsaved\n")
        with self.assertRaises(ValueError):
            self.h.restore(original)  # unsaved changes first
        self.h.discard("notes/start.md")
        self.assertEqual(self.note.read_text(), "later\n")
        self.assertIn("Now matches", self.h.restore(original))
        self.assertIn("begun", self.note.read_text())
        (self.ctx / "notes" / "new.md").write_text("x")
        self.h.discard("notes/new.md")
        self.assertFalse((self.ctx / "notes" / "new.md").exists())

    def test_outside_paths_and_bad_refs_are_refused(self):
        for bad in ("../outside.md", "/etc/passwd", "elsewhere.txt"):
            with self.assertRaises(ValueError):
                self.h.discard(bad)
        for bad in ("HEAD; rm -rf /", "--all", "main"):
            with self.assertRaises(ValueError):
                self.h.undo(bad)
            with self.assertRaises(ValueError):
                self.h.restore(bad)
        with self.assertRaises(ValueError):
            self.h.diff(file="../x")


class Api(Base):
    def setUp(self):
        super().setUp()
        self.current = self.lib.create("Open One", self.parent)
        self.switched = []
        app = FastAPI()
        app.include_router(library_router(self.lib, current=lambda: self.current, switch=self.switched.append))
        app.include_router(history_router(lambda: History(self.current) if self.current else None))
        self.c = TestClient(app)
        os.environ.pop("BUGALUG_CODING_URL", None)

    def test_library(self):
        view = self.c.get("/api/contexts").json()
        self.assertEqual((view["noun"], view["current"], view["parent"]), ("cookbook", str(self.current), str(self.parent)))
        self.assertTrue(view["items"][0]["current"])
        made = self.c.post("/api/contexts", json={"title": "Cakes"}).json()
        self.assertEqual(Path(made["path"]).parent, self.parent)
        self.assertTrue(self.c.post("/api/contexts/rename", json={"path": made["path"], "title": "Bakes"}).json()["ok"])
        v = self.c.post("/api/contexts/version", json={"path": made["path"], "name": "draft"}).json()
        self.assertEqual(v["version_of"], made["path"])
        self.assertEqual(self.c.post("/api/contexts", json={"title": " "}).status_code, 400)
        self.assertEqual(self.c.post("/api/contexts/rename", json={"path": "/nowhere", "title": "x"}).status_code, 404)

    def test_opening_another(self):
        other = self.lib.create("Other", self.parent)
        r = self.c.post("/api/contexts/open", json={"path": str(other)}).json()
        self.assertEqual((r["switched"], r["redirect"]), (True, None))
        self.assertEqual(self.switched, [other])
        os.environ["BUGALUG_CODING_URL"] = "http://127.0.0.1:8760/apps/test-app/"
        try:
            r = self.c.post("/api/contexts/open", json={"path": str(other)}).json()
            self.assertTrue(r["redirect"].startswith("http://127.0.0.1:8760/apps/test-app/open?context="))
        finally:
            os.environ.pop("BUGALUG_CODING_URL")
        self.assertEqual(self.c.post("/api/contexts/open", json={"path": str(self.parent)}).status_code, 404)

    def test_history(self):
        (self.current / "notes" / "start.md").write_text("changed\n")
        view = self.c.get("/api/history").json()
        self.assertEqual(view["unsaved"][0]["file"], "notes/start.md")
        ref = self.c.post("/api/history/save", json={"message": "Edit"}).json()["ref"]
        self.assertTrue(ref)
        self.assertIn("changed", self.c.get("/api/history/diff", params={"ref": ref}).json()["diff"])
        self.assertIn("Undid", self.c.post("/api/history/undo", json={"ref": ref}).json()["message"])
        self.assertEqual(self.c.post("/api/history/undo", json={"ref": "nope!"}).status_code, 400)
        self.current = None
        self.assertEqual(self.c.get("/api/history").status_code, 409)


class GitHub(unittest.TestCase):
    """Signing in, with a pretend GitHub."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        env = mock.patch.dict(os.environ, {"BUGALUG_HOME": str(self.home), "BUGALUG_GITHUB_CLIENT_ID": "abc"})
        env.start()
        self.addCleanup(env.stop)

    def test_sign_in_keep_the_token_private_and_give_it_only_to_github(self):
        answers = iter([{"device_code": "d", "user_code": "AB-12", "interval": 1}, {"error": "authorization_pending"},
                        {"access_token": "tok"}, {"login": "ann"}])
        with mock.patch.object(github, "_ask", lambda *a, **k: next(answers)):
            self.assertEqual(github.start()["code"], "AB-12")
            self.assertFalse(github.poll())
            self.assertTrue(github.poll())
        self.assertEqual(github.status(), {"available": True, "signed_in": True, "login": "ann"})
        self.assertEqual((self.home / "github.json").stat().st_mode & 0o777, 0o600)
        env = github.git_env()
        self.assertEqual(env["GIT_CONFIG_KEY_0"], "http.https://github.com/.extraheader")
        self.assertNotIn("tok", env["GIT_CONFIG_VALUE_0"])  # sent encoded, as git sends it
        github.sign_out()
        self.assertEqual(github.git_env(), {})

    def test_without_a_client_id_there_is_nothing_to_sign_in_to(self):
        with mock.patch.dict(os.environ, {"BUGALUG_GITHUB_CLIENT_ID": ""}):
            self.assertFalse(github.status()["available"])
            with self.assertRaises(ValueError):
                github.start()


class TwoPeople(Base):
    """Ann shares; Ben gets it; both change things; nothing is lost and nobody uses git."""

    def setUp(self):
        super().setUp()
        self.address = self.tmp / "shared.git"
        git(self.tmp, "init", "-q", "--bare", str(self.address))
        self.ann = self.tmp / "ann"
        self.ann.mkdir()
        (self.ann / "story.md").write_text("Once.\n")
        (self.ann / "picture.png").write_bytes(b"big")
        self.a = Sharing(self.ann, leave_out=("*.png",))
        self.a.connect(str(self.address))
        self.assertTrue(self.a.send()["sent"])
        self.ben = clone(str(self.address), self.tmp / "bens", "story.md")
        self.b = Sharing(self.ben, leave_out=("*.png",))

    def test_what_is_left_out_stays_here(self):
        self.assertFalse((self.ben / "picture.png").exists())
        self.assertEqual(self.a.status(), {"address": str(self.address), "unsaved": 0, "unsent": 0, "incoming": 0, "who": [], "reachable": True, "send_after_saving": False})

    def test_looking_tells_who_sent_what_and_changes_nothing(self):
        (self.ben / "notes.md").write_text("Ben's\n")
        self.b.send()
        self.assertEqual(self.a.status()["incoming"], 0)  # not looked yet
        seen = self.a.status(look=True)
        self.assertEqual((seen["incoming"], seen["unsent"], seen["reachable"]), (1, 0, True))
        self.assertTrue(seen["who"])
        self.assertFalse((self.ann / "notes.md").exists())
        shutil.rmtree(self.address)
        self.assertFalse(self.a.status(look=True)["reachable"])

    def test_changes_to_different_things_just_arrive(self):
        (self.ben / "notes.md").write_text("Ben's\n")
        self.b.send()
        (self.ann / "story.md").write_text("Once, long ago.\n")
        self.assertEqual(self.a.status()["unsaved"], 1)
        done = self.a.send()
        self.assertEqual((done["sent"], done["changed"], done["clashes"]), (True, True, []))
        self.assertEqual((self.ann / "notes.md").read_text(), "Ben's\n")

    def clash(self):
        (self.ben / "story.md").write_text("Ben's start.\n")
        self.b.send()
        (self.ann / "story.md").write_text("Ann's start.\n")
        got = self.a.send()
        self.assertFalse(got["sent"])
        self.assertEqual([(c["file"], c["mine"], c["theirs"]) for c in got["clashes"]],
                         [("story.md", "Ann's start.\n", "Ben's start.\n")])
        self.assertEqual((self.ann / "story.md").read_text(), "Ann's start.\n")  # nothing changed yet
        self.assertEqual(git(self.ann, "status", "--porcelain"), "")
        return got["theirs"]

    def test_a_clash_is_shown_and_the_choice_kept(self):
        for keep, text, want in (("theirs", None, "Ben's start.\n"), ("text", "Both.\n", "Both.\n")):
            with self.subTest(keep):
                self.setUp()
                theirs = self.clash()
                self.assertEqual(self.a.resolve(theirs, {"story.md": {"keep": keep, "text": text}})["clashes"], [])
                self.assertEqual((self.ann / "story.md").read_text(), want)
                self.assertTrue(self.a.send()["sent"])

    def test_keeping_both_puts_theirs_beside_mine(self):
        theirs = self.clash()
        self.a.resolve(theirs, {"story.md": {"keep": "both"}})
        self.assertEqual((self.ann / "story.md").read_text(), "Ann's start.\n")
        self.assertEqual((self.ann / "story (theirs).md").read_text(), "Ben's start.\n")

    def test_every_clash_needs_a_choice(self):
        theirs = self.clash()
        with self.assertRaises(ValueError):
            self.a.resolve(theirs, {})
        self.assertEqual(git(self.ann, "status", "--porcelain"), "")

    def test_one_deleted_it(self):
        (self.ben / "story.md").unlink()
        self.b.send()
        (self.ann / "story.md").write_text("Still here.\n")
        got = self.a.get()
        self.assertTrue(got["clashes"][0]["theirs_deleted"])
        self.a.resolve(got["theirs"], {"story.md": {"keep": "theirs"}})
        self.assertFalse((self.ann / "story.md").exists())

    def test_an_app_that_saves_deliberately_sends_only_what_was_saved(self):
        a = Sharing(self.ann, leave_out=("*.png",), auto_save=False)
        (self.ben / "notes.md").write_text("Ben's\n")
        (self.ben / "story.md").write_text("Ben's start.\n")
        self.b.send()
        (self.ann / "story.md").write_text("Not saved.\n")
        with self.assertRaisesRegex(ValueError, "Save"):
            a.send()
        self.assertEqual((self.ann / "story.md").read_text(), "Not saved.\n")
        self.assertEqual(git(self.ann, "status", "--porcelain").strip(), "M story.md")
        git(self.ann, "checkout", "-q", "story.md")
        a.get()
        (self.ann / "story.md").write_text("Ann's, saved.\n")
        git(self.ann, "commit", "-qam", "saved")
        (self.ann / "draft.md").write_text("Never saved.\n")
        self.assertTrue(a.send()["sent"])
        self.assertEqual(git(self.ann, "status", "--porcelain").strip(), "?? draft.md")
        self.assertNotIn("draft.md", git(self.address, "ls-tree", "--name-only", "HEAD"))

    def test_their_changes_to_other_files_arrive_beside_unsaved_work(self):
        a = Sharing(self.ann, leave_out=("*.png",), auto_save=False)
        (self.ben / "notes.md").write_text("Ben's\n")
        self.b.send()
        (self.ann / "story.md").write_text("Not saved.\n")
        self.assertTrue(a.get()["changed"])
        self.assertEqual((self.ann / "notes.md").read_text(), "Ben's\n")
        self.assertEqual((self.ann / "story.md").read_text(), "Not saved.\n")

    def test_addresses_that_run_programs_are_refused(self):
        for bad in ("ext::sh -c id", "--upload-pack=id", ""):
            with self.assertRaises(ValueError):
                clone(bad, self.tmp / "bens")

    def test_only_a_project_of_this_app_is_taken(self):
        with self.assertRaises(ValueError):
            clone(str(self.address), self.tmp / "other", "project.toml")
        self.assertEqual(list((self.tmp / "other").iterdir()), [])

    def test_through_the_app(self):
        app = FastAPI()
        app.include_router(sharing_router(lambda id: self.a if id == "a" else None))
        web = TestClient(app)
        self.assertEqual(web.get("/api/sharing?id=a").json()["address"], str(self.address))
        self.assertEqual(web.post("/api/sharing/get?id=nope").status_code, 409)
        (self.ben / "new.md").write_text("x")
        self.b.send()
        done = web.post("/api/sharing/get?id=a").json()
        self.assertEqual((done["changed"], done["status"]["unsaved"]), (True, 0))




class AskingTheHost(unittest.TestCase):
    """An app in a sandbox asks Bugalug (through its gateway) to make a version of its context."""

    def serve(self, reply, code=200):
        import http.server
        import threading
        seen = self.seen = []

        class H(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                out = json.dumps(reply).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_port}/t/TOKEN"

    def test_the_host_makes_it_and_says_where(self):
        from server.toolkits.contexts.host_client import host_version
        base = self.serve({"path": "/home/x/book--short", "title": "Book (short)"})
        self.assertEqual(host_version("short", base), {"path": "/home/x/book--short", "title": "Book (short)"})
        self.assertEqual(self.seen, [("/t/TOKEN/contexts/version", {"name": "short"})])

    def test_a_new_one_is_asked_for_by_title_alone_and_the_host_says_where_it_is(self):
        from server.toolkits.contexts.host_client import host_create, in_vm
        base = self.serve({"path": "/home/x/Documents/Bugalug/app/kite", "title": "Kite"})
        self.assertEqual(host_create("Kite", "A story", "Ann", base), {"path": "/home/x/Documents/Bugalug/app/kite", "title": "Kite"})
        self.assertEqual(self.seen, [("/t/TOKEN/contexts/create", {"title": "Kite", "subtitle": "A story", "author": "Ann"})])
        with self.assertRaisesRegex(ValueError, "needs a title"):
            host_create("", base=self.serve({"error": "A book needs a title."}))
        with mock.patch.dict(os.environ, {"BUGALUG_SANDBOX": "1", "BUGALUG_AI_URL": "http://x/t/1"}):
            self.assertTrue(in_vm())                       # (even with no context open: a first book can be made)
        with mock.patch.dict(os.environ, {"BUGALUG_SANDBOX": "", "BUGALUG_AI_URL": "http://x/t/1"}):
            self.assertFalse(in_vm())

    def test_a_book_is_renamed_copied_or_trashed_by_the_host(self):
        from server.toolkits.contexts import host_client
        base = self.serve({"path": "/h/a", "title": "New name"})
        with mock.patch.dict(os.environ, {"BUGALUG_AI_URL": base}):
            self.assertEqual(host_client.host_manage("rename", "/h/a", "New name"), {"path": "/h/a", "title": "New name"})
            with self.assertRaisesRegex(ValueError, "isn't something"):
                host_client.host_manage("format", "/h/a")
        self.assertEqual(self.seen, [("/t/TOKEN/contexts/rename", {"path": "/h/a", "title": "New name"})])
        with mock.patch.dict(os.environ, {"BUGALUG_AI_URL": self.serve({})}):
            self.assertEqual(host_client.host_manage("trash", "/h/a"), {})

    def test_the_list_comes_from_the_host(self):
        from server.toolkits.contexts.host_client import host_list
        base = self.serve({"items": [{"path": "/h/a", "title": "A", "current": True}, {"path": "/h/b", "title": None}]})
        self.assertEqual(host_list(base), [{"path": "/h/a", "title": "A", "current": True}, {"path": "/h/b", "title": "", "current": False}])
        self.assertEqual(self.seen, [("/t/TOKEN/contexts/list", {})])

    def test_what_the_host_refuses_or_cant_do_is_said_plainly(self):
        from server.toolkits.contexts.host_client import host_version
        with self.assertRaisesRegex(ValueError, "needs a name"):
            host_version("", self.serve({"error": "A version needs a name."}))
        with self.assertRaisesRegex(ValueError, "wouldn't make"):
            host_version("x", self.serve({}, 403))
        with self.assertRaisesRegex(ValueError, "no Bugalug"):
            with mock.patch.dict(os.environ, {"BUGALUG_AI_URL": ""}):
                host_version("x")

    def test_it_is_for_an_app_in_a_sandbox(self):
        from server.toolkits.contexts.host_client import in_sandbox
        with mock.patch.dict(os.environ, {"BUGALUG_CONTEXT": "/work/context", "BUGALUG_AI_URL": "http://x"}):
            self.assertTrue(in_sandbox())
        with mock.patch.dict(os.environ, {"BUGALUG_CONTEXT": "", "BUGALUG_AI_URL": "http://x"}):
            self.assertFalse(in_sandbox())


class SendAfterSaving(Base):
    """Saving may also send, if the person chose it: and if it can't, the save stands and says why."""

    def setUp(self):
        super().setUp()
        self.address = self.tmp / "shared.git"
        git(self.tmp, "init", "-q", "--bare", str(self.address))
        self.ann = self.tmp / "ann"
        self.ann.mkdir()
        (self.ann / "story.md").write_text("Once.\n")
        self.s = Sharing(self.ann, auto_save=False)
        self.h = History(self.ann)
        self.s.save()
        self.s.git("add", "-A")
        self.s._commit("-m", "first")

    def share(self):
        self.s.connect(str(self.address))
        self.s.send()

    def edit(self, text):
        (self.ann / "story.md").write_text(text)
        self.h.save("edit")

    def remote_head(self):
        return git(self.address, "rev-parse", "HEAD") if git(self.address, "branch") else ""

    def test_off_by_default_and_never_pushes_when_off(self):
        self.share()
        before = self.remote_head()
        self.assertFalse(self.s.settings()["send_after_saving"])
        self.edit("Twice.\n")
        self.assertEqual(self.s.after_save(), {"tried": False, "sent": False, "message": "", "clash": False})
        self.assertEqual(self.remote_head(), before)
        self.assertEqual(self.s.status()["unsent"], 1)  # the marker works with the setting off

    def test_on_sends_the_save(self):
        self.share()
        self.s.set_send_after_saving(True)
        self.edit("Twice.\n")
        done = self.s.after_save()
        self.assertTrue(done["sent"])
        self.assertEqual(self.remote_head(), git(self.ann, "rev-parse", "HEAD"))
        self.assertEqual(self.s.status()["unsent"], 0)

    def test_the_choice_stays_out_of_the_history(self):
        self.share()
        self.s.set_send_after_saving(True)
        self.assertEqual(git(self.ann, "status", "--porcelain"), "")
        self.assertNotIn(".bugalug", git(self.ann, "ls-files"))
        self.assertTrue(Sharing(self.ann).settings()["send_after_saving"])
        self.s.set_send_after_saving(False)
        self.assertFalse(self.s.settings()["send_after_saving"])

    def test_no_shared_copy(self):
        self.s.set_send_after_saving(True)
        self.edit("Twice.\n")
        done = self.s.after_save()
        self.assertFalse(done["sent"])
        self.assertEqual(done["message"], "Saved, not sent: this project isn't shared anywhere yet.")

    def test_a_clash_sends_nothing(self):
        self.share()
        ben = clone(str(self.address), self.tmp / "bens", "story.md")
        b = Sharing(ben, auto_save=False)
        (ben / "story.md").write_text("Ben's.\n")
        History(ben).save("ben")
        b.send()
        before = self.remote_head()
        self.s.set_send_after_saving(True)
        self.edit("Ann's.\n")
        done = self.s.after_save()
        self.assertTrue(done["clash"])
        self.assertFalse(done["sent"])
        self.assertTrue(done["message"].startswith("Saved, not sent: you and someone else changed the same thing"))
        self.assertEqual(self.remote_head(), before)
        self.assertEqual((self.ann / "story.md").read_text(), "Ann's.\n")  # nothing changed here either
        self.assertEqual(git(self.ann, "status", "--porcelain"), "")

    def test_offline(self):
        self.share()
        self.s.set_send_after_saving(True)
        shutil.rmtree(self.address)
        self.edit("Twice.\n")
        done = self.s.after_save()
        self.assertFalse(done["sent"])
        self.assertTrue(done["message"].startswith("Saved, not sent: "))
        self.assertEqual(self.s.status()["unsent"], 1)

    def test_push_refused(self):
        self.share()
        self.s.set_send_after_saving(True)
        hook = self.address / "hooks" / "pre-receive"
        hook.write_text("#!/bin/sh\necho nope >&2\nexit 1\n")
        hook.chmod(0o755)
        self.edit("Twice.\n")
        done = self.s.after_save()
        self.assertFalse(done["sent"])
        self.assertTrue(done["message"].startswith("Saved, not sent: "))
        self.assertEqual(git(self.ann, "log", "-1", "--format=%s"), "edit")  # the save stands

    def test_through_the_api(self):
        self.share()
        app = FastAPI()
        app.include_router(sharing_router(lambda id: Sharing(self.ann, auto_save=False)))
        app.include_router(history_router(lambda: History(self.ann), after_save=lambda: Sharing(self.ann, auto_save=False)))
        c = TestClient(app)
        self.assertFalse(c.get("/api/sharing").json()["send_after_saving"])
        (self.ann / "story.md").write_text("Two.\n")
        r = c.post("/api/history/save", json={"message": "m"}).json()
        self.assertEqual((r["sent"], r["message"]), (False, ""))
        self.assertEqual(c.get("/api/sharing").json()["unsent"], 1)
        self.assertTrue(c.post("/api/sharing/settings", json={"send_after_saving": True}).json()["send_after_saving"])
        (self.ann / "story.md").write_text("Three.\n")
        r = c.post("/api/history/save", json={"message": "m2"}).json()
        self.assertTrue(r["sent"])
        self.assertEqual(c.get("/api/sharing").json()["unsent"], 0)


class SharingInTheDataSpace(unittest.TestCase):
    def test_a_project_in_the_data_space_is_refused_plainly(self):
        from server.toolkits.contexts import Sharing, folder_client
        with self.assertRaisesRegex(LookupError, "sandbox"):
            Sharing(folder_client.Folder("films", "mr-grimes"))


class HistoryInTheDataSpace(unittest.TestCase):
    def test_a_project_in_the_data_space_is_refused_plainly(self):
        from server.toolkits.contexts import folder_client
        from server.toolkits.contexts.history import History
        with self.assertRaisesRegex(LookupError, "sandbox"):
            History(folder_client.Folder("films", "mr-grimes"))
