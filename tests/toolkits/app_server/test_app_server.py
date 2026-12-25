"""app-server toolkit: contract tests. They run in every app that uses the toolkit (vendored to
tests/toolkits/app-server/), against the app's own copy (server/toolkits/app_server/)."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from server.toolkits.app_server import CONTEXT_ENV, Outside, context_from, create, inside, limits


class AppServer(unittest.TestCase):
    def setUp(self):
        self.dist = Path(tempfile.mkdtemp())
        (self.dist / "assets").mkdir()
        (self.dist / "index.html").write_text('<script src="/assets/main-abc123.js"></script>')
        (self.dist / "assets" / "main-abc123.js").write_text("console.log(1)")
        (self.dist / "favicon.svg").write_text("<svg/>")
        self.app = create("Test App", Path("/data/ctx"), web_dist=self.dist)

        @self.app.get("/api/hello")
        def hello() -> dict:
            return {"hi": True}

        self.client = TestClient(self.app)

    def test_health(self):
        r = self.client.get("/api/health")
        self.assertEqual(r.json(), {"ok": True, "app": "Test App", "context": "/data/ctx"})

    def test_the_page_is_always_sent_in_full(self):
        # A browser holding a newer copy asks "modified since?" / "still this one?"; an undone change
        # puts back an older page, so the answer must be the page itself, never 304.
        r = self.client.get("/", headers={"If-Modified-Since": "Fri, 01 Jan 2100 00:00:00 GMT",
                                          "If-None-Match": "*"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("main-abc123.js", r.text)
        self.assertEqual(r.headers["cache-control"], "no-cache")
        self.assertNotIn("etag", r.headers)
        self.assertNotIn("last-modified", r.headers)
        r = self.client.get("/favicon.svg", headers={"If-None-Match": "*"})
        self.assertEqual((r.status_code, r.headers["cache-control"]), (200, "no-cache"))

    def test_built_assets_are_cached_for_good(self):
        r = self.client.get("/assets/main-abc123.js")
        self.assertEqual(r.status_code, 200)
        self.assertIn("immutable", r.headers["cache-control"])

    def test_web_routes_get_the_page_and_api_routes_are_not_shadowed(self):
        self.assertIn("main-abc123.js", self.client.get("/books/42/edit").text)
        self.assertEqual(self.client.get("/api/hello").json(), {"hi": True})
        self.assertEqual(self.client.get("/api/nothing-here").status_code, 404)
        self.assertEqual(self.client.get("/../../etc/passwd").status_code, 200)  # the page, not the file
        self.assertNotIn("root:", self.client.get("/..%2F..%2Fetc%2Fpasswd").text)

    def test_not_built_yet_says_so(self):
        client = TestClient(create("Bare", None, web_dist=Path(tempfile.mkdtemp())))
        r = client.get("/")
        self.assertEqual(r.status_code, 503)
        self.assertIn("setup.sh", r.text)
        self.assertIsNone(client.get("/api/health").json()["context"])

    def test_the_context_comes_only_from_bugalug(self):
        old = os.environ.pop(CONTEXT_ENV, None)
        try:
            self.assertIsNone(context_from(None))
            os.environ[CONTEXT_ENV] = "/somewhere/ctx"
            self.assertEqual(context_from(None), Path("/somewhere/ctx"))
            self.assertEqual(context_from("/given"), Path("/given"))  # the argument wins
        finally:
            os.environ.pop(CONTEXT_ENV, None)
            if old is not None:
                os.environ[CONTEXT_ENV] = old

    def test_the_api_is_described(self):
        spec = self.client.get("/openapi.json").json()
        self.assertIn("/api/health", spec["paths"])
        self.assertNotIn("/{path}", spec["paths"])  # the page isn't part of the API


class Reach(unittest.TestCase):
    """An app that declares what it may reach is held to it."""

    def start(self, manifest):
        folder = Path(tempfile.mkdtemp())
        (folder / "bugalug.json").write_text(json.dumps(manifest))
        limits.start(folder)
        self.addCleanup(limits.stop)

    def test_other_programs_and_addresses_are_refused(self):
        self.start({"reach": {"network": ["*.example.org"]},
                    "toolkits": {"x": {"reach": {"programs": ["git"]}}}})
        subprocess.run(["git", "--version"], capture_output=True, check=True)  # a toolkit's need
        subprocess.run([sys.executable, "-c", "pass"], check=True)             # the app's own Python
        with self.assertRaises(PermissionError):
            subprocess.run(["uname"], capture_output=True)
        with self.assertRaises(PermissionError):
            subprocess.run("echo hi", shell=True, capture_output=True)
        with self.assertRaises(PermissionError):
            os.system("true")
        with self.assertRaises(PermissionError):
            socket.getaddrinfo("example.com", 443)
        with self.assertRaises(PermissionError):
            with socket.socket() as s:
                s.connect(("203.0.113.7", 80))  # (a documentation address: refused before anything is sent)
        self.assertTrue(socket.getaddrinfo("127.0.0.1", 80))  # this computer is always reachable

    def test_an_app_that_declares_nothing_is_not_held(self):
        self.start({"toolkits": {"x": {"answers": {"a": 1}}}})
        subprocess.run(["uname"], capture_output=True, check=True)
        self.assertEqual((limits.answers("x"), limits.answers("y")), ({"a": 1}, {}))
        limits.stop()
        self.assertEqual(limits.answers("x"), {})

    def test_names_that_are_listed(self):
        self.assertTrue(limits._listed("api.example.org", {"*.example.org"}))
        self.assertFalse(limits._listed("badexample.org", {"*.example.org"}))
        self.assertTrue(limits._listed("anything.net", {"any"}))


class Security(unittest.TestCase):
    def setUp(self):
        self.app = create("Test App", max_body=20, hosts=["studio.local"])

        @self.app.post("/api/note")
        def note(body: dict) -> dict:
            return body

        self.client = TestClient(self.app, base_url="http://127.0.0.1:8800")

    def test_only_its_own_names(self):
        self.assertEqual(self.client.get("/api/health").status_code, 200)
        self.assertEqual(self.client.get("/api/health", headers={"Host": "studio.local:8800"}).status_code, 200)
        self.assertEqual(self.client.get("/api/health", headers={"Host": "evil.example"}).status_code, 403)

    def test_another_sites_page_changes_nothing(self):
        ok = self.client.post("/api/note", json={"a": 1}, headers={"Origin": "http://localhost:5173"})
        self.assertEqual(ok.status_code, 200)
        for origin in ("https://evil.example", "null"):
            self.assertEqual(self.client.post("/api/note", json={}, headers={"Origin": origin}).status_code, 403)

    def test_too_much_is_refused(self):
        self.assertEqual(self.client.post("/api/note", json={"a": "x" * 40}).status_code, 413)
        chunks = iter([b'{"a": "', b"x" * 40, b'"}'])  # no length given: counted as it arrives
        r = self.client.post("/api/note", content=chunks, headers={"Content-Type": "application/json"})
        self.assertEqual(r.status_code, 413)

    def test_careful_headers(self):
        h = self.client.get("/api/health").headers
        self.assertEqual(h["x-content-type-options"], "nosniff")
        self.assertIn("frame-ancestors 'self' http://127.0.0.1:*", h["content-security-policy"])

    def test_paths_stay_inside(self):
        folder = Path(tempfile.mkdtemp())
        self.assertEqual(inside(folder, "a/b.txt"), folder.resolve() / "a" / "b.txt")
        (folder / "out").symlink_to("/etc")
        for bad in ("../x", "/etc/passwd", "out/passwd"):
            with self.assertRaises(Outside):
                inside(folder, bad)


class InAppData(unittest.TestCase):
    """2.0: an app that opens its own data is started with no context, and the old hand-me-a-folder way still works but says it is deprecated."""

    def serve(self, make_app, argv):
        import warnings
        from unittest import mock
        from server.toolkits import app_server
        seen = []
        with mock.patch("uvicorn.run", lambda app, **k: seen.append(app)), warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            app_server.serve(make_app, 8123, argv=argv)
        return seen[0], caught

    def test_make_app_may_take_no_context_and_nothing_is_deprecated_then(self):
        old = os.environ.pop(CONTEXT_ENV, None)
        try:
            app, caught = self.serve(lambda: create("In App"), [])
            self.assertIsNone(app.state.context)
            self.assertFalse([w for w in caught if issubclass(w.category, DeprecationWarning) and "deprecated" in str(w.message)])
        finally:
            if old:
                os.environ[CONTEXT_ENV] = old

    def test_a_handed_context_still_works_and_is_deprecated(self):
        got = []
        app, caught = self.serve(lambda context: (got.append(context), create("Old", context))[1], ["--context", "/somewhere/ctx"])
        self.assertEqual(got, [Path("/somewhere/ctx")])
        self.assertTrue([w for w in caught if issubclass(w.category, DeprecationWarning) and "deprecated" in str(w.message)])
