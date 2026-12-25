"""jobs.py: the assistant's turns and helpers are registered with Bugalug's one scheduler (`/host/jobs`), and a host that is absent or refuses never stops a turn.
A fake host records what it was told."""
import asyncio
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

from server.toolkits.ai_assistant import Assistant, FilesPolicy, Records, jobs, loop


class Host(BaseHTTPRequestHandler):
    calls = []
    cancelled = set()
    listed = []

    def log_message(self, *a):
        pass

    def reply(self, out, status=200):
        data = json.dumps(out).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        Host.calls.append(("GET", self.path, None, self.headers.get("X-Bugalug-Caller")))
        self.reply({"jobs": Host.listed, "busy": {"busy": True}, "providers": ["openai"]})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or b"{}")
        Host.calls.append(("POST", self.path, body, self.headers.get("X-Bugalug-Caller")))
        action = body.get("action")
        if action == "register":
            n = sum(1 for c in Host.calls if (c[2] or {}).get("action") == "register")
            self.reply({"job": {"id": f"j{n}"}, "token": f"t{n}"})
        elif action == "report":
            self.reply({"state": "cancelled" if body["id"] in Host.cancelled else "running"})
        elif action == "finish":
            self.reply({"state": body["state"]})
        else:
            self.reply({"cancelled": [self.path.split("/")[-2]]})


class FakeModel:
    def __init__(self, *replies):
        self.replies = list(replies)

    async def complete(self, system, messages, tools):
        return loop.Reply(self.replies.pop(0) if self.replies else [{"type": "text", "text": "ok"}])


class Scheduled(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Host)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        Host.calls, Host.cancelled = [], set()
        self.home = Path(tempfile.mkdtemp())
        self.root = self.home / "ctx"
        (self.root / ".claude/agents").mkdir(parents=True)
        (self.root / ".claude/agents/editor.md").write_text("---\nname: editor\ndescription: Checks.\ntools: Read\n---\nMARK\n")
        env = mock.patch.dict(os.environ, {"BUGALUG_AI_URL": f"http://127.0.0.1:{self.server.server_port}/t/TOKEN", "BUGALUG_HOME": str(self.home / "b"),
                                           "XDG_CACHE_HOME": str(self.home / "cache"), "BUGALUG_OLLAMA": "http://127.0.0.1:1",
                                           "OPENAI_API_KEY": "k", "ANTHROPIC_API_KEY": ""})
        env.start()
        self.addCleanup(env.stop)

    def assistant(self, model):
        return Assistant("test-app", workdir=lambda: self.root, records=Records(lambda: self.root / ".state"), policy=FilesPolicy(root=lambda: self.root),
                         prompt=lambda c: "x", provider_factory=lambda name: model, usage_log=lambda: self.home / "usage.jsonl")

    def send(self, a, text):
        async def go():
            conv = a.conversation("c1")
            conv.send(text)
            while conv.busy:
                await asyncio.sleep(0.01)
        asyncio.run(go())

    def posts(self, action):
        return [c[2] for c in Host.calls if c[0] == "POST" and (c[2] or {}).get("action") == action]

    def test_a_turn_is_a_running_agent_job_that_ends_with_it(self):
        self.send(self.assistant(FakeModel()), "hi")
        (reg,), (fin,) = self.posts("register"), self.posts("finish")
        self.assertEqual((reg["kind"], reg["running"], "parent" in reg), ("agent", True, False))
        self.assertEqual((fin["id"], fin["token"], fin["state"]), ("j1", "t1", "done"))

    def test_a_helper_is_a_child_job_of_the_turn_and_ends_with_its_work(self):
        model = FakeModel([{"type": "tool_use", "id": "c1", "name": "Agent", "input": {"subagent_type": "editor", "prompt": "check"}}],
                          [{"type": "text", "text": "checked"}], [{"type": "text", "text": "done"}])
        self.send(self.assistant(model), "check it")
        reg = self.posts("register")
        self.assertEqual([r.get("parent") for r in reg], [None, "j1"])
        self.assertIn("editor", reg[1]["what"])
        self.assertEqual([(f["id"], f["state"]) for f in self.posts("finish")], [("j2", "done"), ("j1", "done")])

    def test_cancelling_in_the_host_stops_the_turn(self):
        from server.toolkits.ai_assistant import engine

        class Slow:
            async def complete(self, system, messages, tools):
                await asyncio.sleep(30)

        Host.cancelled.add("j1")
        with mock.patch.object(engine, "JOB_BEAT", 0.05):
            self.send(self.assistant(Slow()), "hi")      # returns only because the watcher saw "cancelled" and interrupted
        self.assertTrue(self.posts("report"))

    def test_no_host_means_nothing_is_tracked_and_nothing_breaks(self):
        with mock.patch.dict(os.environ, {"BUGALUG_AI_URL": ""}):
            self.assertIsNone(asyncio.run(jobs.start("x")))
            self.assertEqual(asyncio.run(jobs.mine()), {})
            self.send(self.assistant(FakeModel()), "hi")
        self.assertEqual(Host.calls, [])
        with mock.patch.dict(os.environ, {"BUGALUG_AI_URL": "http://127.0.0.1:1/t/x"}):
            self.assertIsNone(asyncio.run(jobs.start("x")))      # an unreachable host: no job, no error

    def test_an_apps_own_long_work_registers_as_an_app_job_and_is_reported_on_from_any_thread(self):
        job = jobs.register("Render scene 3", kind="app")
        self.assertEqual(self.posts("register")[0], {"action": "register", "kind": "app", "what": "Render scene 3", "running": True})
        self.assertEqual(job.report_now(status="Frame 4", percent=44), "running")
        Host.cancelled.add(job.id)
        again = jobs.resume(job.id, job.token)                   # (after a restart: the app kept the id and token)
        self.assertEqual(again.report_now(status="Frame 5"), "cancelled")
        again.finish_now("cancelled")
        self.assertEqual(self.posts("finish")[-1]["state"], "cancelled")
        self.assertIsNone(again.report_now())                    # (nothing is reported after the end)

    def test_cancel_and_list_are_typed_calls_and_a_bad_id_is_not_sent(self):
        self.assertEqual(asyncio.run(jobs.cancel("abc123")), ["abc123"])
        self.assertEqual(asyncio.run(jobs.cancel("../x")), [])
        self.assertEqual(asyncio.run(jobs.mine()), {"jobs": [], "busy": {"busy": True}, "providers": ["openai"]})
        self.assertEqual([c[1] for c in Host.calls], ["/t/TOKEN/host/jobs/abc123/cancel", "/t/TOKEN/host/jobs"])

    def test_the_panels_work_list_is_the_hosts_own_list_and_cancel_goes_through_the_host(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from server.toolkits.ai_assistant import router
        Host.listed = [{"id": "a1", "kind": "agent", "what": "Chef", "state": "running", "seconds": 3.0, "progress": None, "status": "", "parent": None},
                       {"id": "a2", "kind": "app", "what": "render", "state": "done", "seconds": 9.0},
                       {"id": "a3", "kind": "agent", "what": "Helper: editor", "state": "waiting", "parent": "a1", "app": "x", "token": "secret"}]
        self.addCleanup(setattr, Host, "listed", [])
        app = FastAPI()
        app.include_router(router(self.assistant(FakeModel())))
        with TestClient(app) as http:
            got = http.get("/api/assistant/work").json()
            self.assertEqual([j["id"] for j in got["jobs"]], ["a1", "a3"])             # (running and waiting only)
            self.assertTrue(got["busy"])
            self.assertNotIn("token", json.dumps(got))                                    # (only the fields the panel shows)
            self.assertEqual(http.post("/api/assistant/work/a1/cancel").json()["ok"], True)
            self.assertEqual(http.post("/api/assistant/work/a.b/cancel").json()["ok"], False)
        self.assertTrue(any(c[1].endswith("/host/jobs/a1/cancel") for c in Host.calls))


if __name__ == "__main__":
    unittest.main()
