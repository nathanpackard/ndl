"""ai-assistant toolkit: contract tests, run in every app that uses it. A scripted stand-in for the Claude
client replays what the AI says and does (with the SDK's own message types, and asking permission the
way the real client does), so every path is tested without spending an AI call."""
import asyncio
import json
import os
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path
from types import SimpleNamespace

from claude_agent_sdk import (AssistantMessage, PermissionResultAllow, RateLimitEvent, ResultMessage, TextBlock,
                              ToolResultBlock, ToolUseBlock, UserMessage)
from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.toolkits.ai_assistant import Allowance, Assistant, ExtraTool, FilesPolicy, Memory, Records, Verdict, Watch, loop, models, plan_steps, router, team
from server.toolkits.app_server import limits
from server.toolkits.ai_assistant.engine import runs_commands


def setUpModule():
    """These tests choose their own models and keys: an app's check runs with Bugalug's gateway address in its environment,
    which would answer with this computer's real ones."""
    os.environ.pop("BUGALUG_AI_URL", None)


class FakeClient:
    """Plays one scripted turn per query: ("text", s), ("tool", name, input), ("result", cost),
    ("limit", status), ("wait", seconds)."""
    scripts = []
    made = []

    def __init__(self, options):
        self.options, self.queries, self.models, self.denials = options, [], [], []
        FakeClient.made.append(self)

    async def connect(self):
        pass

    async def disconnect(self):
        pass

    async def set_model(self, m):
        self.models.append(m)

    async def interrupt(self):
        self.interrupted = True

    async def query(self, text):
        self.queries.append(text)
        self.script = FakeClient.scripts.pop(0) if FakeClient.scripts else [("text", "ok"), ("result", 0.01)]

    async def receive_messages(self):
        n = 0
        for step in self.script:
            kind = step[0]
            if kind == "text":
                yield AssistantMessage(content=[TextBlock(step[1])], model="fake")
            elif kind == "wait":
                await asyncio.sleep(step[1])
            elif kind == "tool":
                name, inp = step[1], step[2]
                n += 1
                tid = f"tool-{n}"
                yield AssistantMessage(content=[ToolUseBlock(tid, name, inp)], model="fake")
                ctx = SimpleNamespace(tool_use_id=tid, agent_id=None)
                result = await self.options["can_use_tool"](name, inp, ctx)
                ok = isinstance(result, PermissionResultAllow)
                if not ok:
                    self.denials.append(getattr(result, "message", ""))
                if ok and name in ("Edit", "Write"):
                    p = Path(inp["file_path"])
                    if name == "Write":
                        p.parent.mkdir(parents=True, exist_ok=True)
                        p.write_text(inp["content"])
                    else:
                        p.write_text(p.read_text().replace(inp["old_string"], inp["new_string"], 1))
                yield UserMessage(content=[ToolResultBlock(tid, "done" if ok else getattr(result, "message", ""), not ok)])
            elif kind == "limit":
                info = SimpleNamespace(status=step[1], rate_limit_type="five_hour", utilization=0.9,
                                       resets_at=time.time() + step[2] if len(step) > 2 else None)
                yield RateLimitEvent(rate_limit_info=info, uuid="u", session_id="s")
            elif kind == "result":
                yield ResultMessage(subtype="success", duration_ms=1, duration_api_ms=1, is_error=False, num_turns=1,
                                    session_id="session-1", total_cost_usd=step[1])
                return


class Base(unittest.TestCase):
    def setUp(self):
        FakeClient.scripts, FakeClient.made = [], []
        self.home = Path(tempfile.mkdtemp())
        self.root = self.home / "ctx"
        (self.root / "notes").mkdir(parents=True)
        (self.root / "notes" / "a.md").write_text("The cold day.\n")
        (self.root / "private").mkdir()
        self.settings = {"edit": "ask"}
        self.policy = FilesPolicy(root=lambda: self.root, editable=lambda rel, mode: rel.startswith("notes/"),
                                  setting=lambda cat, mode: self.settings.get(cat, "ask"),
                                  commands=lambda: [["python3", "tests/check.py"]])
        self.a = Assistant("test-app", workdir=lambda: self.root,
                           records=Records(lambda: self.root / ".state", logs=lambda: self.root / "logs",
                                           names=("Ann", "Chef")),
                           policy=self.policy, prompt=lambda c: "Be helpful.", name="Chef",
                           modes={"chat": "Conversation", "unattended": "Working alone"},
                           model_for=lambda mode: "sonnet", client_factory=FakeClient,
                           usage_log=lambda: self.home / "usage.jsonl")

    def run_turns(self, conv, *texts):
        async def go():
            for t in texts:
                conv.send(t)
                while conv.busy:
                    await asyncio.sleep(0.01)
        asyncio.run(go())


class Forgetting(Base):
    def talk(self, *ids):
        FakeClient.scripts = [[("text", "Hello."), ("result", 0.1)] for _ in ids]
        for cid in ids:
            self.run_turns(self.a.conversation(cid), "Hi there")

    def test_deleting_one_removes_its_record_and_its_log_and_the_index_forgets_it(self):
        self.talk("c1", "c2")
        log = json.loads((self.root / ".state" / "c1.json").read_text())["log"]
        self.assertTrue((self.root / "logs" / log).is_file())
        self.assertEqual(asyncio.run(self.a.forget("c1")), 1)
        self.assertFalse((self.root / ".state" / "c1.json").exists())
        self.assertFalse((self.root / "logs" / log).exists())
        self.assertTrue((self.root / ".state" / "c2.json").is_file())
        other = json.loads((self.root / ".state" / "c2.json").read_text())["log"]
        self.assertNotEqual(other, log)                                   # (two begun in one minute on one subject keep their own logs)
        self.assertTrue((self.root / "logs" / other).is_file())
        self.assertNotIn(log, (self.root / "logs" / "index.md").read_text())
        self.assertEqual([r["id"] for r in self.a.records.list()], ["c2"])
        self.assertEqual(asyncio.run(self.a.forget("c1")), 0)

    def test_clearing_removes_every_conversation(self):
        self.talk("c1", "c2")
        self.assertEqual(asyncio.run(self.a.forget()), 2)
        self.assertEqual(self.a.records.list(), [])
        self.assertEqual([f.name for f in (self.root / "logs").glob("*.md")], ["index.md"])

    def test_an_id_cannot_reach_outside_the_conversations(self):
        self.talk("c1")
        (self.root / "keep.json").write_text("{}")
        self.assertFalse(self.a.records.delete("../keep"))
        self.assertTrue((self.root / "keep.json").exists())

    def test_the_creator_decides_through_the_api(self):
        self.talk("c1", "c2")
        app = FastAPI()
        app.include_router(router(self.a))
        with TestClient(app) as http:
            self.assertEqual(http.delete("/api/assistant/conversations/c1").status_code, 200)
            self.assertEqual(http.delete("/api/assistant/conversations/c1").status_code, 404)
            self.a.user_can = self.a.user_can - {"forget"}
            self.assertEqual(http.delete("/api/assistant/conversations/c2").status_code, 403)
            self.assertEqual(http.post("/api/assistant/conversations/clear").status_code, 403)
            self.assertEqual([r["id"] for r in self.a.records.list()], ["c2"])
            self.a.user_can = self.a.user_can | {"forget"}
            self.assertEqual(http.post("/api/assistant/conversations/clear").json()["message"], "Deleted 1.")


class LogsStayBounded(Base):
    def test_a_usage_log_past_its_size_is_packed_away_whole_and_a_fresh_one_begins(self):
        import gzip
        from server.toolkits.ai_assistant import rotate as rot
        log = self.home / "usage.jsonl"
        log.write_text('{"n": 1}\n' * 50)
        self.assertIsNone(rot.rotate(log, max_bytes=10_000))
        made = rot.rotate(log, max_bytes=100)
        self.assertFalse(log.exists())
        self.assertEqual(gzip.open(made, "rt").read(), '{"n": 1}\n' * 50)
        self.assertEqual(oct(made.stat().st_mode & 0o777), "0o600")
        log.write_text('{"n": 2}\n' * 50)
        self.assertNotEqual(rot.rotate(log, max_bytes=100), made)     # (a second archive in the same second is another file)

    def test_a_turn_rotates_the_usage_log_it_wrote_to(self):
        from server.toolkits.ai_assistant import rotate as rot
        (self.home / "usage.jsonl").write_text("x" * (rot.MAX_BYTES + 1))
        FakeClient.scripts = [[("text", "Hello."), ("result", 0.1)]]
        self.run_turns(self.a.conversation("c1"), "Hi")
        self.assertEqual(len(list(self.home.glob("usage-*.jsonl.gz"))), 1)
        self.assertLess((self.home / "usage.jsonl").stat().st_size, 1000)


class Conversations(Base):
    def test_a_turn_is_recorded_logged_and_counted(self):
        FakeClient.scripts = [[("text", "Here's a thought."), ("result", 0.25)]]

        async def go():
            c = self.a.conversation("c1")
            q = c.subscribe()
            c.send("What do you think of the opening?")
            seen = []
            while not seen or seen[-1]["type"] != "done":
                seen.append(await q.get())
            return c, seen
        c, seen = asyncio.run(go())
        self.assertEqual([e["type"] for e in seen], ["start", "text", "done"])
        rec = json.loads((self.root / ".state" / "c1.json").read_text())
        self.assertEqual((rec["title"], rec["session"], rec["turns"][0]["cost"]), ("What do you think of the opening?", "session-1", 0.25))
        self.assertIn("**Ann:**", (self.root / "logs" / rec["log"]).read_text())
        self.assertIn(rec["log"], (self.root / "logs" / "index.md").read_text())
        usage = json.loads((self.home / "usage.jsonl").read_text().splitlines()[0])
        self.assertEqual((usage["app"], usage["conversation"], usage["cost_usd"], usage["kind"]), ("test-app", "c1", 0.25, "runtime"))
        self.assertEqual(FakeClient.made[0].options["model"], "sonnet")
        self.assertIn("Be helpful.", FakeClient.made[0].options["system_prompt"]["append"])

    def test_an_edit_is_asked_applied_and_undone(self):
        edit = {"file_path": str(self.root / "notes" / "a.md"), "old_string": "cold", "new_string": "warm"}
        FakeClient.scripts = [[("tool", "Edit", edit), ("result", 0.0)]]

        async def go():
            c = self.a.conversation("c2")
            q = c.subscribe()
            c.send("Make it warmer")
            while True:
                ev = await q.get()
                if ev["type"] == "permission":
                    self.assertIn("<del>cold</del><ins>warm</ins>", ev["diff"])
                    self.assertEqual((ev["file"], ev["where"]), ("notes/a.md", "line 1"))
                    self.assertTrue(self.a.answer(ev["id"], True))
                if ev["type"] == "done":
                    return c, ev
        c, _ = asyncio.run(go())
        self.assertEqual((self.root / "notes" / "a.md").read_text(), "The warm day.\n")
        perm = next(e for e in c.record["turns"][0]["events"] if e["type"] == "permission")
        self.assertEqual(perm["verdict"], "approved")
        self.assertTrue(self.a.view("c2")["turns"][0]["events"][next(i for i, e in enumerate(c.record["turns"][0]["events"]) if e["type"] == "permission")]["undoable"])
        self.assertIsNone(self.a.undo(perm["id"]))
        self.assertEqual((self.root / "notes" / "a.md").read_text(), "The cold day.\n")
        self.assertIn("undid your Edit", c.notes[-1])  # the assistant is told with the next message

    def test_a_declined_edit_isnt_applied_and_the_note_is_passed_on(self):
        edit = {"file_path": str(self.root / "notes" / "a.md"), "old_string": "cold", "new_string": "warm"}
        FakeClient.scripts = [[("tool", "Edit", edit), ("result", 0.0)]]

        async def go():
            c = self.a.conversation("c3")
            q = c.subscribe()
            c.send("Make it warmer")
            while True:
                ev = await q.get()
                if ev["type"] == "permission":
                    self.a.answer(ev["id"], False, "keep it cold")
                if ev["type"] == "done":
                    return c
        c = asyncio.run(go())
        self.assertEqual((self.root / "notes" / "a.md").read_text(), "The cold day.\n")
        result = next(e for e in c.record["turns"][0]["events"] if e["type"] == "edited")
        self.assertFalse(result["ok"])

    def test_the_queue_waits_and_goes_together(self):
        FakeClient.scripts = [[("wait", 0.2), ("text", "first"), ("result", 0.0)], [("text", "both"), ("result", 0.0)]]

        async def go():
            c = self.a.conversation("c4")
            self.assertEqual(c.send("one"), "started")
            self.assertEqual(c.send("two"), "queued")
            self.assertEqual(c.send("three"), "queued")
            held = c.record["queue"][0]["id"]
            c.queue_update(held, "two, edited", editing=True)  # being edited: the queue waits for it
            while c.busy:
                await asyncio.sleep(0.01)
            self.assertEqual(len(c.record["queue"]), 2)  # nothing sent while editing
            c.queue_update(held, editing=False)         # done editing: both go now, together
            await asyncio.sleep(0.01)
            while c.busy:
                await asyncio.sleep(0.01)
            return c
        c = asyncio.run(go())
        sent = FakeClient.made[0].queries
        self.assertEqual(sent[0], "one")
        self.assertIn("1. two, edited", sent[1])
        self.assertIn("2. three", sent[1])
        self.assertEqual(c.record["queue"], [])

    def test_a_usage_limit_stops_spending(self):
        FakeClient.scripts = [[("limit", "rejected"), ("result", 0.0)]]
        c = self.a.conversation("c5")
        self.run_turns(c, "hello")
        self.assertEqual(self.a.limit.view()["state"], "limited")
        self.run_turns(c, "again")
        self.assertEqual(FakeClient.made[0].queries, ["hello"])  # the second never reached the AI
        self.assertEqual(c.record["turns"][1]["events"][0]["type"], "limit")


class Policy(Base):
    def decide(self, name, inp, mode="chat"):
        conv = self.a.conversation(None, mode)
        return asyncio.run(self.policy.decide(conv, name, inp, None))

    def test_reads_stay_inside_the_context(self):
        self.assertEqual(type(self.decide("Read", {"file_path": str(self.root / "notes" / "a.md")})).__name__, "Allow")
        self.assertEqual(type(self.decide("Grep", {"pattern": "x"})).__name__, "Allow")
        d = self.decide("Read", {"file_path": "/etc/passwd"})
        self.assertEqual(type(d).__name__, "Deny")
        self.assertEqual(type(self.decide("Read", {"file_path": str(self.root / ".." / "other" / "x")})).__name__, "Deny")

    def test_commands(self):
        for ok in ("git status", "git log --oneline | head", "python3 tests/check.py"):
            self.assertEqual(type(self.decide("Bash", {"command": ok})).__name__, "Allow", ok)
        for bad in ("rm -rf .", "git status\nrm x", "cat /etc/passwd", "git push"):
            d = self.decide("Bash", {"command": bad})
            self.assertEqual(type(d).__name__, "Deny", bad)
            self.assertIn("Refused", d.event["text"])

    def test_edits_by_place_and_setting(self):
        inside = {"file_path": str(self.root / "notes" / "a.md"), "old_string": "cold", "new_string": "warm"}
        self.assertEqual(type(self.decide("Edit", inside)).__name__, "Ask")
        self.assertEqual(type(self.decide("Edit", {**inside, "file_path": str(self.root / "private" / "x.md")})).__name__, "Deny")
        self.assertEqual(type(self.decide("Write", {"file_path": "/tmp/elsewhere.md", "content": "x"})).__name__, "Deny")
        self.settings["edit"] = "do"
        d = self.decide("Edit", inside)
        self.assertEqual((type(d).__name__, d.event["verdict"]), ("Allow", "auto"))
        self.settings["edit"] = "never"
        self.assertEqual(type(self.decide("Edit", inside)).__name__, "Deny")
        self.settings["edit"] = "ask"
        self.assertEqual(type(self.decide("Edit", inside, mode="unattended")).__name__, "Hold")  # nobody to ask
        self.assertEqual(type(self.decide("NotebookEdit", {})).__name__, "Deny")

    def test_an_apps_own_check_comes_first(self):
        async def router_first(conv, tool, rel, inp, ctx):
            return "Consult the router first."
        self.policy.before_edit = router_first
        d = self.decide("Edit", {"file_path": str(self.root / "notes" / "a.md"), "old_string": "a", "new_string": "b"})
        self.assertEqual((type(d).__name__, d.message), ("Deny", "Consult the router first."))

    def test_held_edits_are_applied_later_by_the_person(self):
        edit = {"file_path": str(self.root / "notes" / "a.md"), "old_string": "cold", "new_string": "warm"}
        FakeClient.scripts = [[("tool", "Edit", edit), ("result", 0.0)]]
        c = self.a.conversation("u1", "unattended")
        self.run_turns(c, "Work through the backlog")
        self.assertEqual((self.root / "notes" / "a.md").read_text(), "The cold day.\n")  # held, not applied
        held = next(e for e in c.record["turns"][0]["events"] if e.get("verdict") == "held")
        self.assertIsNone(self.a.apply_held("u1", held["id"], True))
        self.assertEqual((self.root / "notes" / "a.md").read_text(), "The warm day.\n")
        self.assertIn("isn't waiting", self.a.apply_held("u1", held["id"], True))


class Api(Base):
    def test_send_stream_approve(self):
        edit = {"file_path": str(self.root / "notes" / "a.md"), "old_string": "cold", "new_string": "warm"}
        FakeClient.scripts = [[("text", "Changing it."), ("tool", "Edit", edit), ("result", 0.1)]]
        app = FastAPI()
        app.include_router(router(self.a))
        with TestClient(app) as http:
            o = http.get("/api/assistant").json()
            self.assertEqual((o["name"], o["limit"]["state"], o["available"]), ("Chef", "ok", True))
            cid = http.post("/api/assistant/conversations", json={}).json()["id"]
            self.assertEqual(http.post(f"/api/assistant/conversations/{cid}/send", json={"text": "warmer"}).json()["state"], "started")
            # (The test client reads a stream in full before returning it, so approve first, as a panel
            # reopened mid-turn would: from the conversation's view.)
            import time
            for _ in range(200):
                waiting = [e for t in http.get(f"/api/assistant/conversations/{cid}").json()["turns"]
                           for e in t["events"] if e["type"] == "permission" and not e.get("verdict")]
                if waiting:
                    break
                time.sleep(0.02)
            self.assertTrue(http.post(f"/api/assistant/approvals/{waiting[0]['id']}", json={"allow": True}).json()["ok"])
            body = http.get(f"/api/assistant/conversations/{cid}/stream").text  # the rest of the turn, or idle
            last = [json.loads(l[6:])["type"] for l in body.splitlines() if l.startswith("data: ")][-1]
            self.assertIn(last, ("done", "idle"))
            for _ in range(200):
                view = http.get(f"/api/assistant/conversations/{cid}").json()
                if not view["busy"]:
                    break
                time.sleep(0.02)
            self.assertFalse(view["busy"])
            perm = next(e for e in view["turns"][0]["events"] if e["type"] == "permission")
            self.assertEqual((perm["verdict"], perm["undoable"]), ("approved", True))
            self.assertNotIn("input", perm)  # what the AI sent isn't handed to the page
            self.assertEqual((self.root / "notes" / "a.md").read_text(), "The warm day.\n")
            self.assertTrue(http.post(f"/api/assistant/edits/{perm['id']}/undo").json()["ok"])
            self.assertEqual((self.root / "notes" / "a.md").read_text(), "The cold day.\n")
            self.assertEqual(http.post("/api/assistant/approvals/nope", json={"allow": True}).status_code, 404)
            self.assertEqual(http.get("/api/assistant/conversations/nope").status_code, 404)
            self.assertEqual(http.post(f"/api/assistant/conversations/{cid}/send", json={"text": " "}).status_code, 400)
            idle = http.get(f"/api/assistant/conversations/{cid}/stream").text
            self.assertIn('"idle"', idle)


class FakeModel:
    """A model that isn't Claude Code: plays one reply per request, each a list of content blocks."""

    def __init__(self, *replies):
        self.replies, self.asked = list(replies), []

    async def complete(self, system, messages, tools):
        self.asked.append((system, json.loads(json.dumps(messages)), [t["name"] for t in tools]))
        content = self.replies.pop(0) if self.replies else [{"type": "text", "text": "ok"}]
        return loop.Reply(content)


def said(text):
    return {"type": "text", "text": text}


def call(name, **inp):
    return {"type": "tool_use", "id": f"call-{name}-{len(inp)}", "name": name, "input": inp}


class OtherModels(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.root = self.home / "ctx"
        (self.root / ".claude/agents").mkdir(parents=True)
        (self.root / ".claude/skills/spelling").mkdir(parents=True)
        (self.root / "CLAUDE.md").write_text("MARK-RULES: be kind.\n")
        (self.root / ".claude/agents/editor.md").write_text(
            "---\nname: editor\ndescription: Checks the writing.\ntools: Read, Grep\nskills: spelling, missing\n---\nMARK-EDITOR\n")
        (self.root / ".claude/skills/spelling/SKILL.md").write_text(
            "---\nname: spelling\ndescription: How to spell.\n---\nMARK-SPELLING\n")
        (self.root / "a.md").write_text("The cold day.\n")
        (self.home / "outside.txt").write_text("secret")
        env = mock.patch.dict(os.environ, {"BUGALUG_HOME": str(self.home / "bugalug"), "XDG_CACHE_HOME": str(self.home / "cache"),
                                           "BUGALUG_OLLAMA": "http://127.0.0.1:1", "ANTHROPIC_API_KEY": "",
                                           "OPENAI_API_KEY": "test-key", "GEMINI_API_KEY": "", "GOOGLE_API_KEY": ""})
        env.start()
        self.addCleanup(env.stop)

    def assistant(self, model, **more):
        return Assistant("test-app", workdir=lambda: self.root, records=Records(lambda: self.root / ".state"),
                         policy=FilesPolicy(root=lambda: self.root), prompt=lambda c: "MARK-APP",
                         provider_factory=lambda name: model, usage_log=lambda: self.home / "usage.jsonl", **more)

    def send(self, a, text, answer=None, context=""):
        async def go():
            conv = a.conversation("c1")
            conv.context = context
            conv.send(text)
            while conv.busy:
                if answer is not None and a.pending:
                    a.answer(next(iter(a.pending)), answer)
                await asyncio.sleep(0.01)
            return conv.record["turns"][-1]
        return asyncio.run(go())

    def test_the_models_offered_are_the_ones_this_person_has(self):
        a = self.assistant(FakeModel())
        self.assertEqual({c["provider"] for c in a.choices()}, {"openai"})  # no Claude login, no Ollama here
        self.assertEqual(a.model(), "openai:gpt-4o")
        only_local = self.assistant(FakeModel(), providers=("ollama",))
        self.assertEqual(only_local.choices(), [])
        self.assertIn("no AI to use", self.send(only_local, "hello")["events"][0]["text"])

    def test_the_next_turn_still_has_what_the_tools_returned(self):
        model = FakeModel([call("Read", file_path="a.md")], [said("Read it.")], [said("Cold.")])
        a = self.assistant(model)
        self.send(a, "read a.md")
        self.send(a, "what did it say?")
        sent = json.dumps(model.asked[-1][1])
        self.assertIn("tool_result", sent)
        self.assertIn("The cold day.", sent)
        self.assertNotIn("loop", a.view("c1"))  # kept for the model, not sent to the page

    def test_a_round_that_reaches_the_step_limit_says_so_and_carries_on(self):
        from server.toolkits.ai_assistant import engine
        model = FakeModel(*[[call("Read", file_path="a.md")]] * 9)
        a = self.assistant(model)
        with mock.patch.object(engine, "MAX_STEPS", 2):
            self.send(a, "read it again and again")
            conv = a.conversation("c1")
            asyncio.run(asyncio.sleep(0))
        notes = [e["text"] for t in conv.record["turns"] for e in t["events"] if e["type"] == "note"]
        self.assertEqual([n for n in notes if "carrying on" in n], ["Stopped after 2 steps, carrying on"] * engine.CAP_CARRY_ONS)
        self.assertIn("step limit", notes[-1])                         # then it stops, and says how to go on
        self.assertEqual(len(model.asked), 2 * (1 + engine.CAP_CARRY_ONS))
        self.assertEqual(engine.LOCAL_MAX_STEPS > engine.MAX_STEPS, True)

    def test_a_running_turn_says_what_it_is_doing_and_every_sign_of_life_counts(self):
        seen = []

        class Watching(FakeModel):
            on_thinking = None

            async def complete(self, system, messages, tools):
                seen.append((conv.run["state"], conv.run["last_activity"]))
                if self.on_thinking and len(seen) == 1:
                    for _ in range(3):   # thinking tokens: not shown (at most one a second), but each one is a sign of life
                        before = conv.run["last_activity"]
                        await asyncio.sleep(0.02)
                        self.on_thinking()
                        assert conv.run["last_activity"] > before
                return await super().complete(system, messages, tools)

        model = Watching([call("Read", file_path="a.md")], [said("Cold.")])
        a = self.assistant(model)
        conv = a.conversation("c1")
        states = []
        original = conv.mark
        conv.mark = lambda state: (states.append(state), original(state))[1]
        self.send(a, "read a.md")
        self.assertEqual(states[0], "model")
        self.assertIn("tool", states)
        self.assertEqual(states[-1], "idle")
        self.assertEqual([s for s, _ in seen], ["model", "model"])
        view = a.view("c1")
        self.assertEqual((view["busy"], view["run"]["state"], view["run"]["quiet"]), (False, "idle", 0.0))
        self.assertGreater(conv.run["last_activity"], conv.run["since"] - 1)

    def test_a_thinking_model_keeps_the_run_alive(self):
        class Thinker(FakeModel):
            on_text = on_thinking = None

            async def complete(self, system, messages, tools):
                for _ in range(3):
                    await asyncio.sleep(0.02)
                    self.on_thinking()
                return await super().complete(system, messages, tools)

        a = self.assistant(Thinker([said("Hm.")]))
        conv = a.conversation("c1")
        times = []
        original = conv.touch
        conv.touch = lambda: (times.append(time.time()), original())[1]
        self.send(a, "think")
        self.assertGreaterEqual(len(times), 3)       # one for each thinking line, though few were said
        self.assertEqual(sum(e["type"] == "thinking" for t in conv.record["turns"] for e in t["events"]), 0)   # (they are not recorded)

    def test_the_stream_sends_heartbeats_and_goes_on_into_the_next_queued_turn(self):
        import threading
        a = self.assistant(FakeModel())
        conv = a.conversation("c1")
        conv.busy = True
        conv.mark("tool")

        def later():
            time.sleep(0.35)
            conv.emit({"type": "text", "text": "Part one."})
            conv.emit({"type": "done", "cost": 0, "error": False, "queued": 1})   # a queued message starts the next turn
            time.sleep(0.2)
            conv.emit({"type": "start", "turn": 1, "text": "and this"})
            conv.emit({"type": "text", "text": "Part two."})
            conv.emit({"type": "done", "cost": 0, "error": False, "queued": 0})
        app = FastAPI()
        app.include_router(router(a))
        with mock.patch("server.toolkits.ai_assistant.HEARTBEAT", 0.1), TestClient(app) as http:
            threading.Thread(target=later, daemon=True).start()
            body = http.get("/api/assistant/conversations/c1/stream").text
            view = http.get("/api/assistant/conversations/c1").json()
        events = [json.loads(l[6:]) for l in body.splitlines() if l.startswith("data: ")]
        self.assertEqual(events[0]["type"], "heartbeat")             # at once: what it is doing
        self.assertEqual(events[0]["state"], "tool")
        self.assertGreaterEqual(sum(e["type"] == "heartbeat" for e in events), 3)
        kinds = [e["type"] for e in events if e["type"] != "heartbeat"]
        self.assertEqual(kinds, ["text", "done", "start", "text", "done"])    # one stream across both turns
        self.assertEqual(view["run"]["state"], "tool")

    def test_no_absolute_host_path_reaches_the_model(self):
        model = FakeModel([call("Read", file_path="missing.md")], [call("Grep", pattern="cold")],
                          [call("Glob", pattern="*.md")], [call("Read", file_path="../outside.txt")],
                          [call("Read", file_path="nope.md")],
                          [said("done")])
        data = self.home / "data"
        a = self.assistant(model, mounts=lambda: {"shared/data": str(data)})
        self.send(a, "look around")
        seen = json.dumps([model.asked[-1][1], [m[0] for m in model.asked]])
        for real in (str(self.root), str(self.root.resolve()), str(self.home), str(data)):
            self.assertNotIn(real, seen)
        self.assertIn("a.md", seen)
        self.assertIn("working directory", model.asked[0][0].replace("\n", " "))

    def test_a_mounted_folder_is_read_and_listed_by_its_alias(self):
        data = self.home / "data"
        data.mkdir()
        (data / "x.txt").write_text("in the data folder")
        model = FakeModel([call("Read", file_path="shared/data/x.txt")], [call("Glob", pattern="*.txt", path="shared/data")],
                          [said("done")])

        async def allow(name, inp, ctx):
            return SimpleNamespace(behavior="allow", updated_input=inp)
        messages = [{"role": "user", "content": "go"}]
        asyncio.run(loop.run(model, "sys", messages, allow, str(self.root), mounts={"shared/data": str(data)}))
        seen = json.dumps(messages)
        self.assertIn("in the data folder", seen)
        self.assertIn("shared/data/x.txt", seen)
        self.assertNotIn(str(data), seen)

    def test_a_local_model_that_is_thinking_is_heard_and_its_words_are_streamed(self):
        from server.toolkits.ai_assistant import ollama as ollama_mod
        lines = [b'{"message": {"thinking": "hm"}}\n', b'{"message": {"thinking": "ok"}}\n', b'{"message": {"content": "Hi"}}\n',
                 b'{"message": {"content": " there", "tool_calls": []}, "done": true}\n']

        class Answer(list):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False
        heard, thought = [], []
        model = ollama_mod.Ollama("m")
        model.on_text, model.on_thinking = heard.append, lambda: thought.append(1)
        now = SimpleNamespace(call_soon_threadsafe=lambda f, *a: f(*a))
        with mock.patch("urllib.request.urlopen", return_value=Answer(lines)):
            data = model._stream("http://x/api/chat", {}, now, __import__("threading").Event())
        self.assertEqual((heard, len(thought)), (["Hi", " there"], 2))
        self.assertEqual(data["message"]["content"], "Hi there")

    def test_a_model_that_stops_answering_is_tried_again_once_then_the_person_chooses(self):
        class Stuck(FakeModel):
            async def complete(self, system, messages, tools):
                raise loop.StalledError("nothing for 120 seconds")
        a = self.assistant(Stuck())
        first = self.send(a, "read a.md")
        retry = next(e for e in first["events"] if e["type"] == "retry")
        self.assertIn("trying again", retry["why"])
        self.assertFalse(retry.get("choose"))
        again = self.send(a, retry["again"])
        retry = [e for e in again["events"] if e["type"] == "retry"][-1]
        self.assertTrue(retry["choose"])
        self.assertIn("stopped answering again", retry["why"])

    def test_a_local_call_that_goes_quiet_is_given_up_and_its_connection_closed(self):
        import http.server
        import threading
        from server.toolkits.ai_assistant import ollama as ollama_mod
        closed = threading.Event()

        class Quiet(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                self.rfile.read(int(self.headers["Content-Length"]))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"message": {"thinking": "hm"}}\n')
                self.wfile.flush()
                try:
                    while not closed.is_set():          # says nothing more, and notices when the other side goes
                        self.connection.settimeout(0.2)
                        try:
                            if self.connection.recv(1) == b"":
                                closed.set()
                        except TimeoutError:
                            pass
                except OSError:
                    closed.set()

            def log_message(self, *a):
                pass
        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Quiet)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.shutdown)
        model = ollama_mod.Ollama("m")
        model.on_text = lambda piece: None
        with mock.patch.dict(os.environ, {"BUGALUG_OLLAMA": f"http://127.0.0.1:{httpd.server_address[1]}"}), \
                mock.patch.object(ollama_mod, "IDLE_SECONDS", 1.0), mock.patch.object(ollama_mod, "FIRST_SECONDS", 1.0):
            with self.assertRaises(loop.StalledError):
                asyncio.run(model.complete("s", [{"role": "user", "content": "hi"}], []))
        self.assertTrue(closed.wait(3), "the connection was left open")
        closed.clear()   # and Stop does the same, at once

        async def stopped():
            work = asyncio.ensure_future(model.complete("s", [{"role": "user", "content": "hi"}], []))
            await asyncio.sleep(0.5)
            work.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await work
        with mock.patch.dict(os.environ, {"BUGALUG_OLLAMA": f"http://127.0.0.1:{httpd.server_address[1]}"}):
            asyncio.run(stopped())
        self.assertTrue(closed.wait(3), "Stop left the connection open")

    def test_a_cd_into_the_apps_folder_is_dropped_and_scrubbed_from_what_is_read(self):
        root = "/home/someone/git/app"
        self.assertEqual(loop._unquote_cd("Bash", {"command": f"cd {root} && python3 tests/check.py"}, root)["command"],
                         "python3 tests/check.py")
        self.assertEqual(loop._unquote_cd("Bash", {"command": "cd /elsewhere && ls"}, root)["command"], "cd /elsewhere && ls")
        self.assertEqual(loop.scrub(f"FileNotFoundError: '{root}/src/a.py' in {root}", root), "FileNotFoundError: 'src/a.py' in .")
        self.assertEqual(loop.scrub("/d/x/y.txt", root, {"shared/x": "/d/x"}), "shared/x/y.txt")

    def test_a_refused_cd_is_told_to_leave_it_out(self):
        from server.toolkits.ai_assistant import shell
        hint = shell.command_hint("cd /x && python3 -m unittest", "cd isn't one of the commands that run here")
        self.assertIn("working directory", hint)

    def test_a_busy_provider_keeps_the_work_and_offers_to_try_again(self):
        class Busy(FakeModel):
            async def complete(self, system, messages, tools):
                if len(self.asked) == 1:
                    self.asked.append(None)
                    raise loop.BusyError("its service is overloaded")
                return await super().complete(system, messages, tools)

        model = Busy([call("Read", file_path="a.md")], [said("Carried on.")])
        a = self.assistant(model)
        turn = self.send(a, "read a.md")
        retry = next(e for e in turn["events"] if e["type"] == "retry")
        self.assertIn("overloaded", retry["why"])
        self.assertGreater(retry["at"], time.time() + 30)
        self.send(a, retry["again"])
        sent = json.dumps(model.asked[-1][1])
        self.assertIn("The cold day.", sent)            # the work done before it stopped is still there
        self.assertIn("stopped after 1 step", sent)

    def test_a_daily_limit_says_to_choose_another_model_and_offers_no_retry(self):
        class Spent(FakeModel):
            async def complete(self, system, messages, tools):
                raise loop.RateLimitError("the day's allowance is used up", daily=True)

        turn = self.send(self.assistant(Spent()), "hello")
        self.assertNotIn("retry", [e["type"] for e in turn["events"]])
        self.assertIn("choose another model", turn["events"][-1]["text"])

    def test_one_catalogue_reads_earlier_names_and_an_apps_own_payer(self):
        self.assertEqual([models.normalize(m) for m in ("opus", "", "local:q:1", "openai:gpt-4o")],
                         ["claude:opus", "claude:", "ollama:q:1", "openai:gpt-4o"])
        self.assertEqual(models.name("sonnet"), "Sonnet (your Claude login)")
        offered = models.choices(("anthropic",), key=lambda p: "plan-key", paid_by="Pro plan",
                                 allows=lambda mid: "haiku" in mid)
        self.assertEqual([(c["id"], c["label"]) for c in offered],
                         [("anthropic:claude-haiku-4-5-20251001", "Haiku 4.5 (Pro plan)")])
        self.assertTrue(offered[0]["about"])

    def test_an_edit_waits_for_approval_and_the_context_rules_and_prompt_are_told(self):
        model = FakeModel([call("Edit", file_path="a.md", old_string="cold", new_string="warm")], [said("Warmer now.")])
        a = self.assistant(model, news=lambda conv: ["MARK-NEWS"])
        turn = self.send(a, "warm it", answer=True, context="MARK-CONTEXT")
        self.assertEqual((self.root / "a.md").read_text(), "The warm day.\n")
        self.assertEqual([e["type"] for e in turn["events"]], ["tool", "permission", "text", "edited"])
        system, messages, tools = model.asked[0]
        for mark in ("MARK-APP", "MARK-RULES", "editor: Checks the writing."):
            self.assertIn(mark, system)
        for mark in ("MARK-CONTEXT", "MARK-NEWS", "warm it"):
            self.assertIn(mark, messages[-1]["content"])
        self.assertNotIn("Bash", tools)
        self.send(a, "again")
        self.assertEqual([m["role"] for m in model.asked[-1][1]],  # the whole exchange, tool call and result included
                         ["user", "assistant", "user", "assistant", "user"])

    def test_a_declined_edit_changes_nothing_and_nothing_outside_is_read(self):
        model = FakeModel([call("Edit", file_path="a.md", old_string="cold", new_string="warm")],
                          [call("Glob", pattern="../*")], [call("Read", file_path="../outside.txt")], [said("Done.")])
        self.send(self.assistant(model), "warm it", answer=False)
        self.assertEqual((self.root / "a.md").read_text(), "The cold day.\n")
        results = [b["content"] for m in model.asked[-1][1] if isinstance(m["content"], list)
                   for b in m["content"] if b.get("type") == "tool_result"]
        self.assertNotIn("outside", results[1])
        self.assertNotIn("secret", " ".join(results))

    def test_a_helper_and_a_skill_work_with_any_model(self):
        model = FakeModel([call("Agent", subagent_type="editor", prompt="check it")],
                          [call("Skill", skill="spelling")], [said("MARK-FOUND")], [said("The editor says so.")])
        turn = self.send(self.assistant(model), "check")
        helper_system, _, helper_tools = model.asked[1]
        self.assertIn("MARK-EDITOR", helper_system)
        self.assertEqual(helper_tools, ["Read", "Grep", "Skill"])  # only what its file lists
        self.assertIn("MARK-SPELLING", json.dumps(model.asked[2][1]))
        self.assertIn("MARK-FOUND", json.dumps(model.asked[3][1]))
        self.assertEqual([e["text"] for e in turn["events"] if e["type"] == "text"], ["The editor says so."])

    def test_a_helper_whose_header_names_a_tier_works_on_that_tiers_model(self):
        (self.root / ".claude/agents/editor.md").write_text("---\nname: editor\ndescription: Checks.\ntools: Read\nmodel: strong\n---\nMARK-EDITOR\n")
        ids = [c["id"] for c in self.assistant(FakeModel()).choices()]
        main_id = self.assistant(FakeModel()).model()
        other_id = next(i for i in ids if i != main_id)
        main = FakeModel([call("Agent", subagent_type="editor", prompt="check it")], [said("All done.")])
        other = FakeModel([said("Checked on the strong model.")])
        by = {main_id: main, other_id: other}
        a = Assistant("test-app", workdir=lambda: self.root, records=Records(lambda: self.root / ".state"), policy=FilesPolicy(root=lambda: self.root),
                      prompt=lambda c: "MARK-APP", provider_factory=lambda name: by[name], usage_log=lambda: self.home / "usage.jsonl",
                      tiers={"strong": (other_id,)})
        turn = self.send(a, "check")
        self.assertEqual(len(other.asked), 1)                                   # the helper asked the tier's model...
        self.assertIn("MARK-EDITOR", other.asked[0][0])
        self.assertEqual(len(main.asked), 2)                                    # ...and the conversation's model only asked twice (call, then summary)
        self.assertTrue(any(e["type"] == "note" and "editor is working on" in e["text"] for e in turn["events"]))
        self.assertIn("Checked on the strong model.", json.dumps(main.asked[1][1]))

    def test_the_choices_instruction_is_specific_enough_for_a_small_model(self):
        model = FakeModel([said("ok")])
        self.send(self.assistant(model), "hello")
        system = model.asked[0][0]
        for want in ("```choices", "under about eight words", "Don't number them", "(recommended)", "what would"):
            self.assertIn(want, system)

    def test_what_an_app_leaves_out_is_not_offered(self):
        model = FakeModel([said("ok")])
        self.send(self.assistant(model, features=()), "hello")
        system, _, tools = model.asked[0]
        self.assertEqual(tools, [])
        self.assertNotIn("```choices", system)
        self.assertNotIn("Checks the writing", system)
        with self.assertRaises(ValueError):
            self.assistant(model, features=("dancing",))

    def offered(self, policy=None, **more):
        model = FakeModel([said("ok")])
        a = Assistant("test-app", workdir=lambda: self.root, records=Records(lambda: self.root / ".state"),
                      policy=policy or FilesPolicy(root=lambda: self.root), prompt=lambda c: "",
                      provider_factory=lambda name: model, usage_log=lambda: self.home / "usage.jsonl", **more)
        return sorted(t["name"] for t in a.offered_tools())

    def test_an_editable_policy_offers_the_file_tools_as_before(self):
        self.assertEqual(self.offered(), ["Edit", "Glob", "Grep", "Read", "Write"])

    def test_a_read_only_policy_offers_no_tool_that_writes(self):
        self.assertEqual(self.offered(FilesPolicy(root=lambda: self.root, read_only=True)), ["Glob", "Grep", "Read"])

    def test_a_tool_the_app_disallows_is_not_offered(self):
        self.assertEqual(self.offered(disallowed=("Write", "Grep")), ["Edit", "Glob", "Read"])

    def test_a_read_only_policy_still_refuses_an_edit_that_is_tried(self):
        policy = FilesPolicy(root=lambda: self.root, read_only=True)
        got = asyncio.run(policy.decide(SimpleNamespace(mode="default"), "Write", {"file_path": str(self.root / "x.md"), "content": "no"}, None))
        self.assertEqual(type(got).__name__, "Deny")

    def test_the_disallowed_and_read_only_tools_are_kept_from_claude_code_too(self):
        seen = []

        def factory(options):
            seen.append(options)
            raise RuntimeError("stop here")
        a = self.assistant(FakeModel(), disallowed=("Grep",), client_factory=factory)
        a.policy.read_only = True
        conv = a.conversation("c1")
        try:
            asyncio.run(conv.ensure_client())
        except RuntimeError:
            pass
        self.assertTrue(seen)
        self.assertTrue({"Grep", "Edit", "Write", "MultiEdit", "NotebookEdit"} <= set(seen[0]["disallowed_tools"]))

    def test_the_api_serves_one_assistant_per_folder_only_to_this_computer(self):
        made = []

        def make(key):
            if key != "my film":
                raise LookupError("There's no such film.")
            made.append(key)
            return self.assistant(FakeModel())

        app = FastAPI()
        app.include_router(router(make))
        here = TestClient(app)
        headers = {"x-assistant-context": "my%20film"}
        self.assertEqual(here.get("/api/assistant", headers=headers).json()["model"], "openai:gpt-4o")
        crew = here.get("/api/assistant/team", headers=headers).json()
        self.assertEqual([x["name"] for x in crew["agents"] + crew["skills"]], ["editor", "spelling"])
        self.assertIn(["agent:editor", "skill:spelling"], crew["edges"])
        self.assertIn("doesn't exist: missing", " ".join(f["message"] for f in crew["findings"]))
        self.assertEqual(made, ["my film"])
        self.assertEqual(here.get("/api/assistant", headers={"x-assistant-context": "other"}).status_code, 404)
        for bad in ({"origin": "http://evil.example"}, {"host": "evil.example"}):
            self.assertEqual(here.get("/api/assistant", headers={**headers, **bad}).status_code, 403, bad)
        elsewhere = TestClient(app, client=("10.0.0.5", 1234))
        self.assertEqual(elsewhere.get("/api/assistant", headers=headers).status_code, 403)


class Guidance(Base):
    """The rules, helpers and skills: the person can read and change them, inside their own folder only."""

    def test_saved_read_and_removed(self):
        team.save(self.root, "agent", "editor", "---\ndescription: edits\n---\nBe kind.")
        team.learn(self.root, "- Short lines.")
        team.learn(self.root, "- No adverbs.")
        found = {(g["kind"], g["name"]): g["text"] for g in team.guidance(self.root)}
        self.assertIn("Be kind.", found[("agent", "editor")])
        self.assertIn("- Short lines.\n\n- No adverbs.", found[("rules", "learned")])
        self.assertIn("No adverbs", team.rules(self.root))  # a model is given what was kept
        team.save(self.root, "agent", "editor", "")
        self.assertEqual([g["name"] for g in team.guidance(self.root)], ["learned"])

    def test_nothing_outside_the_folder(self):
        for kind, name in (("rules", "../x"), ("agent", "a/b"), ("skill", ".."), ("hooks", "x")):
            with self.assertRaises(ValueError):
                team.save(self.root, kind, name, "x")
        elsewhere = Path(tempfile.mkdtemp())
        (self.root / ".claude").mkdir(exist_ok=True)
        (self.root / ".claude" / "rules").symlink_to(elsewhere)
        with self.assertRaises(ValueError):
            team.save(self.root, "rules", "x", "text")
        self.assertEqual(list(elsewhere.iterdir()), [])


class CreatorsAnswers(unittest.TestCase):
    """What the creator chose in the setup questions holds, whatever the app's code asks for."""

    def assistant(self, **answers):
        with mock.patch.object(limits, "answers", return_value=answers):
            folder = Path(tempfile.mkdtemp())
            return Assistant("t", workdir=lambda: folder, records=Records(lambda: folder, logs=lambda: folder / "logs"),
                             policy=FilesPolicy(root=lambda: folder), prompt=lambda c: "")

    def test_nothing_chosen_changes_nothing(self):
        a = self.assistant()
        self.assertIn("files", a.features)
        self.assertEqual(a.forbidden("Edit"), "")

    def test_models_files_helpers_and_logs_are_narrowed(self):
        a = self.assistant(models=["on this computer"], files="read", team=False, logs=False)
        self.assertEqual(a.providers, ("ollama",))
        self.assertNotIn("team", a.features)
        self.assertIsNone(a.records.logs)
        self.assertEqual(a.forbidden("Read"), "")
        self.assertIn("doesn't change", a.forbidden("Write"))
        a = self.assistant(files="nothing")
        self.assertNotIn("files", a.features)
        for tool in ("Read", "Edit", "Bash"):
            self.assertTrue(a.forbidden(tool), tool)

    def test_the_name_choices_guidance_and_feedback_follow_the_answers(self):
        self.assertEqual(self.assistant(name="Arthur").name, "Arthur")
        self.assertEqual(self.assistant(name="Assistant").name, "Assistant")  # the unanswered default doesn't override the app
        a = self.assistant()
        a.default_name = "Chef"
        self.assertEqual(a.name, "Chef")
        a = self.assistant(choices=False, guidance=False, feedback=False)
        self.assertNotIn("choices", a.features)
        self.assertNotIn("guidance", a.features)
        self.assertEqual(self.assistant(start="online").preferred[0], "claude:")

    def test_what_the_people_using_the_app_may_change_is_the_creators_to_say(self):
        folder = Path(tempfile.mkdtemp())
        from server.toolkits.ai_assistant import Settings
        (folder / "CLAUDE.md").write_text("Be kind.")
        keep = ["their settings", "what each message carries"]  # not: the model, helpers and skills, rules and documents, conversations
        with mock.patch.object(limits, "answers", return_value={"user_can": keep, "theme": "dark", "accent": "#336699", "icon": "🍳"}):
            a = Assistant("t", workdir=lambda: folder, records=Records(lambda: folder), policy=FilesPolicy(root=lambda: folder), prompt=lambda c: "",
                          settings=Settings(lambda: folder / "s.json", categories={"x": "X"}), features=("files", "team", "choices", "guidance"))
        self.assertEqual({k for k in ("settings", "model", "told", "team", "rules", "conversations") if a.may(k)}, {"settings", "told"})
        self.assertEqual(a.look(), {"theme": "dark", "accent": "#336699", "icon": "🍳"})
        app = FastAPI()
        app.include_router(router(a))
        with TestClient(app) as http:
            got = http.get("/api/assistant").json()
            self.assertEqual((got["can"]["settings"], got["can"]["team"], got["can"]["rules"], got["can"]["conversations"]), (True, False, False, False))
            self.assertEqual(got["look"], {"theme": "dark", "accent": "#336699", "icon": "🍳"})
            self.assertEqual(http.put("/api/assistant/settings", json={"max_per_run": 7}).status_code, 200)    # open
            self.assertEqual(http.put("/api/assistant/settings", json={"told": {"news": False}}).status_code, 200)
            for call in (lambda: http.put("/api/assistant/guidance", json={"kind": "rules", "name": "x", "text": "y"}),
                         lambda: http.put("/api/assistant/guidance", json={"kind": "agent", "name": "x", "text": "y"}),
                         lambda: http.put("/api/assistant/documents", json={"name": "style", "text": "y"}),
                         lambda: http.post("/api/assistant/learned", json={"text": "y"}),
                         lambda: http.post("/api/assistant/skills/check", json={"text": "---", "dry": True, "overwrite": False}),
                         lambda: http.put("/api/assistant/helpers/x", json={"description": "d", "tools": None, "skills": []})):
                self.assertEqual(call().status_code, 403)
            self.assertEqual((folder / "CLAUDE.md").read_text(), "Be kind.")
        with mock.patch.object(limits, "answers", return_value={"user_can": ["their rules and documents"]}):
            b = Assistant("t", workdir=lambda: folder, records=Records(lambda: folder), policy=FilesPolicy(root=lambda: folder), prompt=lambda c: "",
                          settings=Settings(lambda: folder / "s2.json", categories={"x": "X"}))
        other = FastAPI()
        other.include_router(router(b))
        with TestClient(other) as http:
            self.assertEqual(http.put("/api/assistant/settings", json={"max_per_run": 7}).status_code, 403)    # fixed
            self.assertEqual(b.told_open(), {"context": False, "news": False, "actions": False})

    def test_the_creator_can_offer_only_some_models(self):
        folder = Path(tempfile.mkdtemp())
        every = [{"id": "ollama:qwen", "label": "q", "provider": "ollama", "sends_to": ""}, {"id": "claude:sonnet", "label": "s", "provider": "claude", "sends_to": "Anthropic"},
                 {"id": "claude:opus", "label": "o", "provider": "claude", "sends_to": "Anthropic"}]
        with mock.patch.object(limits, "answers", return_value={"models_offered": "ollama:, claude:sonnet"}), mock.patch("server.toolkits.ai_assistant.engine.models.choices", return_value=every):
            a = Assistant("t", workdir=lambda: folder, records=Records(lambda: folder), policy=FilesPolicy(root=lambda: folder), prompt=lambda c: "")
            self.assertEqual([m["id"] for m in a.choices()], ["ollama:qwen", "claude:sonnet"])

    def test_the_creator_sets_the_order_models_are_tried_in_and_only_offered_ones_are_picked(self):
        folder = Path(tempfile.mkdtemp())
        every = [{"id": "ollama:qwen", "label": "q", "provider": "ollama", "sends_to": ""}, {"id": "claude:sonnet", "label": "s", "provider": "claude", "sends_to": "Anthropic"},
                 {"id": "claude:opus", "label": "o", "provider": "claude", "sends_to": "Anthropic"}]
        def make(**answers):
            with mock.patch.object(limits, "answers", return_value=answers), mock.patch("server.toolkits.ai_assistant.engine.models.choices", return_value=every):
                a = Assistant("t", workdir=lambda: folder, records=Records(lambda: folder), policy=FilesPolicy(root=lambda: folder), prompt=lambda c: "",
                              preferred=("ollama:",))
                return a, a.model()
        self.assertEqual(make()[1], "ollama:qwen")                                                    # (the app's own order)
        self.assertEqual(make(models_default="claude:opus, ollama:")[1], "claude:opus")              # (the creator's order first)
        self.assertEqual(make(models_default="claude:opus", models_offered="ollama:, claude:sonnet")[1], "ollama:qwen")   # (not offered: never picked)

    def test_a_tier_resolves_to_the_first_model_this_person_has_so_local_only_cloud_only_and_both_all_work(self):
        folder = Path(tempfile.mkdtemp())
        local = [{"id": "ollama:qwen", "label": "q", "provider": "ollama", "sends_to": ""}]
        cloud = [{"id": "claude:sonnet", "label": "s", "provider": "claude", "sends_to": "Anthropic"}]
        def make(offered, **answers):
            with mock.patch.object(limits, "answers", return_value=answers):
                a = Assistant("t", workdir=lambda: folder, records=Records(lambda: folder), policy=FilesPolicy(root=lambda: folder), prompt=lambda c: "",
                              tiers={"strong": ("claude:sonnet", "ollama:qwen"), "fast": ("ollama:",)})
            only = [m for m in offered if any(m["id"].startswith(p.strip()) for p in str(answers.get("models_offered") or m["id"]).split(","))]
            a.choices = lambda: only
            return a
        self.assertEqual(make(local).tier_model("strong"), "ollama:qwen")               # (no cloud: the next on its list)
        self.assertEqual(make(cloud).tier_model("strong"), "claude:sonnet")             # (no local: the cloud one)
        self.assertEqual(make(local + cloud).tier_model("strong"), "claude:sonnet")     # (both: the best first)
        self.assertEqual(make(cloud).tier_model("fast"), "")                            # (nothing for it: not available)
        a = make(cloud)
        self.assertEqual(a.helper_model("fast", "claude:sonnet"), "claude:sonnet")      # ... so the helper keeps the conversation's model
        self.assertEqual(a.helper_model("", "claude:sonnet"), "claude:sonnet")
        self.assertEqual(a.helper_model("sonnet", "claude:sonnet"), "claude:sonnet")    # (a Claude Code alias is left to Claude Code)
        both = make(local + cloud)
        self.assertEqual(both.helper_model("ollama:qwen", "claude:sonnet"), "ollama:qwen")
        self.assertEqual(both.helper_model("ollama:nothere", "claude:sonnet"), "claude:sonnet")
        mine = make(local + cloud, models_tiers="strong=ollama:qwen; vision=claude:")   # the creator's own lists win, and may add a tier
        self.assertEqual((mine.tier_model("strong"), mine.tier_model("vision")), ("ollama:qwen", "claude:sonnet"))
        only = make(local + cloud, models_offered="ollama:")                           # a model the creator did not offer is never used
        self.assertEqual(only.tier_model("strong"), "ollama:qwen")

    def test_a_kind_of_work_skips_models_that_cannot_do_it_and_says_when_none_can(self):
        from server.toolkits.ai_assistant import models as models_mod, ollama as ollama_mod
        folder = Path(tempfile.mkdtemp())
        offered = [{"id": "ollama:text", "label": "t", "provider": "ollama", "sends_to": ""},
                   {"id": "ollama:eyes", "label": "e", "provider": "ollama", "sends_to": ""}]
        seen = {"text": frozenset({"completion", "tools"}), "eyes": frozenset({"completion", "tools", "vision", "long"})}

        def make(only, **answers):
            with mock.patch.object(limits, "answers", return_value=answers):
                a = Assistant("t", workdir=lambda: folder, records=Records(lambda: folder), policy=FilesPolicy(root=lambda: folder), prompt=lambda c: "",
                              tiers={"look": ("ollama:",), "plain": ("ollama:",)}, tiers_need={"look": ("vision",)})
            a.choices = lambda: [m for m in offered if m["id"] in only]
            return a
        with mock.patch.object(ollama_mod, "abilities", lambda name: seen[name]):
            self.assertEqual(models_mod.can("ollama:text"), frozenset({"tools", "schema"}))                    # (it does not see)
            self.assertEqual(models_mod.can("ollama:eyes"), frozenset({"tools", "vision", "schema", "long"}))
            self.assertEqual(models_mod.can("claude:sonnet"), frozenset(models_mod.CAN))                       # (online models: all)
            both = make({"ollama:text", "ollama:eyes"})
            self.assertEqual((both.tier_model("look"), both.tier_model("plain")), ("ollama:eyes", "ollama:text"))   # (the one that sees, even if second)
            blind = make({"ollama:text"})
            self.assertEqual((blind.tier_model("look"), blind.tier_model("plain")), ("", "ollama:text"))
            self.assertEqual(blind.tier_gaps(), [("look", ("vision",))])                                        # (said before a task fails)
            self.assertEqual(both.tier_gaps(), [])
            wants = make({"ollama:text", "ollama:eyes"}, models_needs="plain=long; look=")                      # (the creator's own needs win)
            self.assertEqual((wants.tier_model("plain"), wants.tier_model("look")), ("ollama:eyes", "ollama:text"))

    def test_the_app_ships_a_team_and_the_projects_own_files_win(self):
        from server.toolkits.ai_assistant import team as team_mod
        project, shipped = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        (shipped / ".claude/agents").mkdir(parents=True)
        (shipped / ".claude/agents/editor.md").write_text("---\nname: editor\ndescription: App's editor\nmodel: strong\n---\nShipped.")
        (shipped / ".claude/agents/checker.md").write_text("---\nname: checker\ndescription: Checks\nmodel: vision\n---\nCheck.")
        (project / ".claude/agents").mkdir(parents=True)
        (project / ".claude/agents/editor.md").write_text("---\nname: editor\ndescription: Mine\n---\nMine.")
        crew = team_mod.load(project, shipped)
        by = {a["name"]: a for a in crew["agents"]}
        self.assertEqual((by["editor"]["description"], by["editor"].get("shipped")), ("Mine", None))
        self.assertEqual((by["checker"]["model"], by["checker"]["shipped"]), ("vision", True))
        self.assertEqual([a["name"] for a in team_mod.load(project)["agents"]], ["editor"])    # (nothing shipped: as before)

    def test_a_part_of_what_is_sent_can_be_fixed_by_the_creator(self):
        from server.toolkits.ai_assistant import Settings
        folder = Path(tempfile.mkdtemp())
        st = Settings(lambda: folder / "s.json", categories={"x": "X"})
        with mock.patch.object(limits, "answers", return_value={"told_context": "always on", "told_news": "never", "told_actions": "user's choice, off"}):
            a = Assistant("t", workdir=lambda: folder, records=Records(lambda: folder), policy=FilesPolicy(root=lambda: folder), prompt=lambda c: "",
                          settings=st, news=lambda conv: ["You edited line 3."])
        self.assertEqual(a.told(), {"context": True, "news": False, "actions": False})
        self.assertEqual(a.told_open(), {"context": False, "news": False, "actions": True})
        self.assertEqual(a.news(None), [])                       # never: nothing is added
        st.save({"told": {"context": False, "actions": True}})  # the person tries all of them
        self.assertEqual(a.told(), {"context": True, "news": False, "actions": True})  # only the open one took
        app = FastAPI()
        app.include_router(router(a))
        with TestClient(app) as http:
            got = http.get("/api/assistant").json()
            self.assertEqual((got["told"], got["told_open"]["context"], got["told_open"]["actions"]), ({"context": True, "news": False, "actions": True}, False, True))
            put = http.put("/api/assistant/settings", json={"told": {"news": True, "actions": False}}).json()
            self.assertEqual(put["told"], {"context": True, "news": False, "actions": False})


class SharedContexts(Base):
    def test_a_context_that_could_run_commands_is_loaded_without_its_settings(self):
        self.run_turns(self.a.conversation("c1"), "hello")
        self.assertEqual(FakeClient.made[-1].options["setting_sources"], ["project"])
        (self.root / ".claude").mkdir()
        (self.root / ".claude" / "settings.json").write_text('{"hooks": {}}')
        self.run_turns(self.a.conversation("c2"), "hello")
        self.assertEqual(FakeClient.made[-1].options["setting_sources"], [])


class ExtensionPoints(Base):
    """What an app (or Bugalug) plugs in: extra tools, memory, a trace, and steps around edits and turns."""

    def make(self, **more):
        policy = more.pop("policy", self.policy)
        return Assistant("test-app", workdir=lambda: self.root, records=Records(lambda: self.root / ".state"),
                         policy=policy, prompt=lambda c: "Be helpful.", name="Chef", model_for=lambda mode: "sonnet",
                         client_factory=FakeClient, usage_log=lambda: self.home / "usage.jsonl", **more)

    def drive(self, a, text, cid="h1"):
        async def go():
            conv = a.conversation(cid)
            q = conv.subscribe()
            conv.send(text)
            seen = []
            while not seen or seen[-1]["type"] != "done":
                seen.append(await asyncio.wait_for(q.get(), 10))
            return conv, seen
        return asyncio.run(go())

    def edit(self):
        return {"file_path": str(self.root / "notes" / "a.md"), "old_string": "cold", "new_string": "warm"}

    def test_on_edit_is_told_and_can_stop_an_edit(self):
        self.settings["edit"] = "do"
        told = []
        a = self.make(on_edit=lambda conv, tool, rel, inp: told.append((tool, rel)))
        FakeClient.scripts = [[("tool", "Edit", self.edit()), ("result", 0.0)]]
        self.drive(a, "warmer")
        self.assertEqual(told, [("Edit", "notes/a.md")])
        self.assertIn("warm", (self.root / "notes" / "a.md").read_text())
        (self.root / "notes" / "a.md").write_text("The cold day.\n")
        a = self.make(on_edit=lambda conv, tool, rel, inp: "No snapshot could be taken.")
        FakeClient.scripts = [[("tool", "Edit", self.edit()), ("result", 0.0)]]
        self.drive(a, "warmer")
        self.assertEqual((self.root / "notes" / "a.md").read_text(), "The cold day.\n")

    def test_after_turn_may_add_notes_and_ask_for_one_more_round_and_done_comes_last(self):
        calls = []

        async def after(conv, turn):
            calls.append(turn["text"])
            return Verdict(notes=["MARK-NOTE"], again="MARK-AGAIN")  # asks every time: only one more round
        a = self.make(after_turn=after)
        conv, seen = self.drive(a, "first")
        self.assertEqual(len(FakeClient.made[0].queries), 2)
        self.assertIn("MARK-AGAIN", FakeClient.made[0].queries[1])
        self.assertIn("MARK-NOTE", FakeClient.made[0].queries[1])
        self.assertEqual(calls, ["first", "MARK-AGAIN"])
        self.assertEqual([e["type"] for e in seen].count("done"), 1)
        self.assertEqual(seen[-1]["type"], "done")

    def test_a_failing_after_turn_is_shown_and_doesnt_break_the_conversation(self):
        def after(conv, turn):
            raise RuntimeError("boom")
        conv, seen = self.drive(self.make(after_turn=after), "hi")
        self.assertTrue(any(e["type"] == "error" and "boom" in e["text"] for e in seen))
        self.assertEqual(seen[-1]["type"], "done")

    def test_notes_are_kept_in_the_record(self):
        a = self.make()
        conv, _ = self.drive(a, "hi")
        conv.notes.append("MARK-KEPT")
        conv.save()
        self.assertIn("MARK-KEPT", a.records.load("h1")["notes"])

    def test_trace_sees_events_and_each_turns_model_tokens_and_time(self):
        seen = []
        self.drive(self.make(trace=seen.append), "hi")
        self.assertIn("event", [r["kind"] for r in seen])
        turn = next(r for r in seen if r["kind"] == "turn")
        self.assertEqual((turn["conversation"], turn["model"].split(":")[0]), ("h1", "claude"))
        self.assertIn("seconds", turn)
        broken = self.make(trace=lambda r: 1 / 0)  # a failing sink never breaks anything
        self.assertEqual(self.drive(broken, "hi", "h2")[1][-1]["type"], "done")

    def test_memory_is_told_at_the_start_and_saved_at_the_end(self):
        saved = []
        memory = Memory(load=lambda conv: "MARK-REMEMBERED", save=lambda conv, summary: saved.append(summary))
        a = self.make(memory=memory)
        conv, _ = self.drive(a, "one")
        self.assertIn("MARK-REMEMBERED", FakeClient.made[0].queries[0])
        self.run_turns(conv, "two")
        self.assertNotIn("MARK-REMEMBERED", FakeClient.made[0].queries[1])
        asyncio.run(a.end("h1"))
        self.assertEqual(len(saved), 1)

    def test_an_extra_tool_is_offered_to_claude_and_decided_by_the_policy(self):
        tool = ExtraTool("lookup", "Look something up.", {"type": "object", "properties": {"q": {"type": "string"}}},
                         lambda conv, inp: "FOUND " + inp["q"])
        allowing = FilesPolicy(root=lambda: self.root, allowed_tools=("lookup",))
        a = self.make(extra_tools=[tool], policy=allowing)
        conv, _ = self.drive(a, "hi")
        self.assertIn("extras", FakeClient.made[0].options["mcp_servers"])
        ctx = SimpleNamespace(agent_id=None, tool_use_id=None)
        allowed = asyncio.run(conv.can_use_tool("mcp__extras__lookup", {"q": "x"}, ctx))
        self.assertIsInstance(allowed, PermissionResultAllow)
        self.assertEqual(asyncio.run(conv._extra_call(tool, {"q": "x"})), "FOUND x")
        refusing = self.make(extra_tools=[tool])  # the policy doesn't list it: refused, like any tool
        conv, _ = self.drive(refusing, "hi", "h2")
        refused = asyncio.run(conv.can_use_tool("mcp__extras__lookup", {"q": "x"}, ctx))
        self.assertNotIsInstance(refused, PermissionResultAllow)

    def test_a_failing_extra_tool_is_the_models_to_read(self):
        def broken(conv, inp):
            raise ValueError("no index")
        tool = ExtraTool("lookup", "x", {"type": "object"}, broken)
        conv, _ = self.drive(self.make(extra_tools=[tool]), "hi")
        self.assertIn("no index", asyncio.run(conv._extra_call(tool, {})))

    def test_a_policy_can_name_more_folders_to_read(self):
        other = self.home / "shared"
        other.mkdir()
        (other / "x.txt").write_text("hi")
        policy = FilesPolicy(root=lambda: self.root, readable=lambda: [other])
        conv = self.a.conversation("p1")
        for path, allowed in ((other / "x.txt", True), (self.home / "elsewhere.txt", False)):
            decision = asyncio.run(policy.decide(conv, "Read", {"file_path": str(path)}, None))
            self.assertEqual(type(decision).__name__, "Allow" if allowed else "Deny")
        decision = asyncio.run(policy.decide(conv, "Write", {"file_path": str(other / "x.txt"), "content": "x"}, None))
        self.assertEqual(type(decision).__name__, "Deny")  # readable isn't editable


class ExtensionPointsOtherModels(unittest.TestCase):
    def setUp(self):
        self.home = Path(tempfile.mkdtemp())
        self.root = self.home / "ctx"
        self.root.mkdir()
        env = mock.patch.dict(os.environ, {"BUGALUG_HOME": str(self.home / "bugalug"), "XDG_CACHE_HOME": str(self.home / "cache"),
                                           "BUGALUG_OLLAMA": "http://127.0.0.1:1", "ANTHROPIC_API_KEY": "",
                                           "OPENAI_API_KEY": "test-key", "GEMINI_API_KEY": "", "GOOGLE_API_KEY": ""})
        env.start()
        self.addCleanup(env.stop)

    def run_with(self, model, tool, allowed, **more):
        a = Assistant("test-app", workdir=lambda: self.root, records=Records(lambda: self.root / ".state"),
                      policy=FilesPolicy(root=lambda: self.root, allowed_tools=allowed), prompt=lambda c: "",
                      provider_factory=lambda name: model, usage_log=lambda: self.home / "usage.jsonl",
                      extra_tools=[tool], **more)

        async def go():
            conv = a.conversation("c1")
            conv.send("look it up")
            while conv.busy:
                await asyncio.sleep(0.01)
        asyncio.run(go())

    def test_an_extra_tool_runs_only_when_the_policy_allows_it(self):
        ran = []
        tool = ExtraTool("lookup", "Look up.", {"type": "object"}, lambda conv, inp: ran.append(inp) or "FOUND")
        model = FakeModel([call("lookup", q="x")], [said("Done.")])
        self.run_with(model, tool, ("lookup",))
        self.assertEqual(ran, [{"q": "x"}])
        self.assertIn("lookup", model.asked[0][2])
        self.assertEqual(model.asked[1][1][-1]["content"][0]["content"], "FOUND")
        ran.clear()
        model = FakeModel([call("lookup", q="x")], [said("Done.")])
        self.run_with(model, tool, ())
        self.assertEqual(ran, [])  # refused by the policy: never ran
        self.assertTrue(model.asked[1][1][-1]["content"][0]["is_error"])

    def test_before_request_and_on_usage_surround_each_request(self):
        log = []
        tool = ExtraTool("lookup", "x", {"type": "object"}, lambda conv, inp: "ok")
        self.run_with(FakeModel([said("Hi.")]), tool, (), before_request=lambda: log.append("before"),
                      on_usage=lambda usage: log.append("usage"))
        self.assertEqual(log, ["before", "usage"])


class GrownFromBugalug(Base):
    """2.6.0: what Bugalug's own coding assistant does that apps want too."""

    def make(self, **more):
        return Assistant("test-app", workdir=lambda: self.root, records=Records(lambda: self.root / ".state"),
                         policy=self.policy, prompt=lambda c: "Be helpful.", name="Chef", model_for=lambda mode: "sonnet",
                         client_factory=FakeClient, usage_log=lambda: self.home / "usage.jsonl", **more)

    def drive(self, a, text, cid="g1"):
        async def go():
            conv = a.conversation(cid)
            q = conv.subscribe()
            conv.send(text)
            seen = []
            while not seen or seen[-1]["type"] != "done":
                seen.append(await asyncio.wait_for(q.get(), 10))
            return conv, seen
        return asyncio.run(go())

    def test_a_refused_command_comes_with_the_way_that_works(self):
        from server.toolkits.ai_assistant import shell
        why = "cat isn't one of the commands that run here"
        self.assertIn("Read tool", shell.command_hint("cat x", why))
        self.assertIn("Glob", shell.command_hint("ls -la", "ls isn't one of the commands that run here"))
        self.assertIn("no network", shell.command_hint("curl x", "curl isn't one of the commands that run here").lower())
        self.assertIn("saves changes itself", shell.command_hint("git commit -m x", "git commit isn't read-only"))
        self.assertIn("without $", shell.command_hint("echo $HOME", "it expands $ or ` (use single quotes)"))
        self.assertEqual(shell.command_hint("frobnicate", "frobnicate isn't one of the commands that run here"), "")
        mine = [(("cat",), "Use the app's viewer.")]
        self.assertIn("app's viewer", shell.command_hint("cat x", why, mine))

    def test_the_policys_refusal_names_the_way_that_works(self):
        conv = self.a.conversation("h1")
        decision = asyncio.run(self.policy.decide(conv, "Bash", {"command": "cat notes/a.md"}, None))
        self.assertEqual(type(decision).__name__, "Deny")
        self.assertIn("Read tool", decision.message)
        self.assertIn("Don't try variants", decision.message)

    def test_a_secret_is_never_written_into_a_file(self):
        key = "sk-ant-" + "a1B2" * 8
        private = "-----BEGIN " + "RSA PRIVATE KEY-----"
        word = "pass" + "word = " + '"' + "x" * 10 + '"'
        a = self.make()
        for tool, inp in (("Write", {"content": f"KEY = '{key}'"}), ("Edit", {"new_string": private}),
                          ("MultiEdit", {"edits": [{"new_string": "fine"}, {"new_string": word}]})):
            why = a.secret_refusal(tool, inp)
            self.assertIn("Refused", why, tool)
            self.assertNotIn(key, why)
        self.assertEqual(a.secret_refusal("Edit", {"new_string": "The warm day."}), "")
        self.assertEqual(a.secret_refusal("Read", {"new_string": key}), "")
        self.assertEqual(self.make(guard_secrets=False).secret_refusal("Write", {"content": key}), "")
        mine = self.make(secret_patterns=[("an internal code", r"ZZ-\d{6}")])
        self.assertIn("an internal code", mine.secret_refusal("Write", {"content": "ZZ-123456"}))

    def test_an_edit_with_a_secret_is_refused_and_the_file_is_unchanged(self):
        self.settings["edit"] = "do"
        edit = {"file_path": str(self.root / "notes" / "a.md"), "old_string": "cold", "new_string": "AKIA" + "B" * 16}
        FakeClient.scripts = [[("tool", "Edit", edit), ("result", 0.0)]]
        conv, _ = self.drive(self.make(), "add it")
        self.assertEqual((self.root / "notes" / "a.md").read_text(), "The cold day.\n")
        self.assertTrue(any(e["type"] == "refused" and "access key" in e["text"] for e in conv.record["turns"][0]["events"]))

    def test_the_report_style_is_asked_for_only_when_wanted(self):
        self.drive(self.make(), "hi", "r1")
        self.assertNotIn("What changed", FakeClient.made[-1].options["system_prompt"]["append"])
        self.drive(self.make(report_style=True), "hi", "r2")
        self.assertIn("**What changed**", FakeClient.made[-1].options["system_prompt"]["append"])
        self.drive(self.make(report_style="Say it in rhyme."), "hi", "r3")
        self.assertIn("Say it in rhyme.", FakeClient.made[-1].options["system_prompt"]["append"])

    def test_changing_the_model_says_so_once(self):
        a = self.make()
        current = {"model": "claude:sonnet"}
        a.model = lambda conv=None, mode=None: current["model"]
        conv, first = self.drive(a, "one")
        self.assertFalse(any("Switched" in e.get("text", "") for e in first))
        current["model"] = "claude:opus"

        async def second():
            q = conv.subscribe()
            conv.send("two")
            seen = []
            while not seen or seen[-1]["type"] != "done":
                seen.append(await asyncio.wait_for(q.get(), 10))
            return seen
        seen = asyncio.run(second())
        switched = [e["text"] for e in seen if "Switched" in e.get("text", "")]
        self.assertEqual(len(switched), 1)
        self.assertIn("opus", switched[0].lower())
        self.assertIn("sonnet", switched[0].lower())

    def test_a_note_reaches_the_newest_conversation_even_when_none_is_open(self):
        a = self.make()
        self.drive(a, "hello", "n1")
        asyncio.run(a.end("n1"))
        a.note("MARK-KEPT: the person kept your change.")
        restarted = self.make()
        self.drive(restarted, "next", "n1")
        self.assertIn("MARK-KEPT", FakeClient.made[-1].queries[0])
        open_one = self.make()
        open_conv, _ = self.drive(open_one, "hi", "n2")
        open_one.note("MARK-LIVE")
        self.assertIn("MARK-LIVE", open_conv.notes)

    def test_a_long_conversation_is_read_a_part_at_a_time_and_the_list_is_cached(self):
        a = self.make()
        rec = a.records.new("p1", "chat")
        rec["title"] = "long"
        rec["turns"] = [{"time": float(n), "text": f"turn {n}", "events": []} for n in range(5)]
        a.records.save(rec)
        page = a.page("p1", limit=2)
        self.assertEqual((page["first"], page["total"], [t["text"] for t in page["turns"]]), (3, 5, ["turn 3", "turn 4"]))
        page = a.page("p1", limit=2, before=3)
        self.assertEqual((page["first"], [t["text"] for t in page["turns"]]), (1, ["turn 1", "turn 2"]))
        self.assertIsNone(a.page("nope"))
        self.assertEqual([r["id"] for r in a.records.list()], ["p1"])
        rec["title"] = "a much longer title than before"
        a.records.save(rec)
        self.assertEqual(a.records.list()[0]["title"], "a much longer title than before")
        (self.root / ".state" / "p1.json").unlink()
        self.assertEqual(a.records.list(), [])



class GrownFromTheApps(GrownFromBugalug):
    """2.7.0: what WritingBuddy's, Bugalug's and the other apps' assistants do that apps want too."""

    def test_the_plan_becomes_steps_in_plain_words(self):
        todos = {"todos": [{"content": "Read it", "status": "completed", "activeForm": "Reading it"},
                           {"content": "Fix it", "status": "in_progress", "activeForm": "Fixing it"},
                           {"content": "Check it", "status": "pending", "activeForm": "Checking it"}]}
        self.assertEqual(plan_steps(todos), [{"text": "Read it", "now": "Reading it", "state": "done"},
                                             {"text": "Fix it", "now": "Fixing it", "state": "doing"},
                                             {"text": "Check it", "now": "Checking it", "state": "todo"}])
        self.assertEqual(plan_steps(None), [])
        self.assertEqual([s["text"] for s in plan_steps({"todos": [{"status": "pending"}, {"content": "odd", "status": "weird"}]})], ["odd"])
        FakeClient.scripts = [[("tool", "TodoWrite", todos), ("result", 0.0)]]
        conv, seen = self.drive(self.make(), "plan it")
        steps = [e for e in seen if e["type"] == "steps"]
        self.assertEqual([s["state"] for s in steps[0]["steps"]], ["done", "doing", "todo"])
        self.assertEqual(conv.record["turns"][0]["events"][-1]["type"], "steps")  # kept with the turn

    def test_places_are_named_the_apps_way(self):
        from server.toolkits.ai_assistant import describe_tool
        self.assertEqual(describe_tool("Read", {"file_path": "/x/notes/a.md"}), "Reading a.md")
        self.assertEqual(describe_tool("Edit", {"file_path": "/x/notes/a.md"}, lambda p: "the notes"), "Changing the notes")
        a = self.make(place=lambda p: "the book")
        self.assertEqual(a.describe("Read", {"file_path": "/x/y"}), "Reading the book")

    def test_changes_made_outside_are_told_once_and_its_own_are_not(self):
        a = self.make(watch=Watch(lambda: self.root))
        conv, _ = self.drive(a, "hello", "w1")
        (self.root / "notes" / "b.md").write_text("new")  # the person adds a file between messages
        (self.root / "notes" / "a.md").write_text("The very cold day.\n")

        async def again(text):
            q = conv.subscribe()
            conv.send(text)
            while True:
                if (await asyncio.wait_for(q.get(), 10))["type"] == "done":
                    return
        asyncio.run(again("next"))
        told = FakeClient.made[-1].queries[-1]
        self.assertIn("added: notes/b.md", told)
        self.assertIn("changed: notes/a.md", told)
        asyncio.run(again("and then"))
        self.assertNotIn("Changed outside", FakeClient.made[-1].queries[-1])

    def test_validate_gets_the_files_changed_and_one_round_to_fix(self):
        self.settings["edit"] = "do"
        seen = []

        def validate(conv, files):
            seen.append(files)
            return ["notes/a.md: still says cold"] if len(seen) == 1 else None
        FakeClient.scripts = [[("tool", "Edit", {"file_path": str(self.root / "notes" / "a.md"), "old_string": "cold",
                                                 "new_string": "warm"}), ("result", 0.0)]]
        conv, _ = self.drive(self.make(validate=validate), "warmer", "v1")
        self.assertEqual(seen[0], ["notes/a.md"])
        self.assertIn("still says cold", FakeClient.made[0].queries[1])
        self.assertEqual(len(FakeClient.made[0].queries), 2)

    def test_it_carries_on_by_itself_once_a_limit_resets(self):
        FakeClient.scripts = [[("limit", "rejected", 0.2), ("result", 0.0)]]
        a = self.make(carry_on=True)

        async def go():
            conv = a.conversation("l1")
            q = conv.subscribe()
            conv.send("start")
            kinds = []
            while kinds.count("done") < 2:
                kinds.append((await asyncio.wait_for(q.get(), 10))["type"])
            return kinds
        kinds = asyncio.run(go())
        self.assertIn("limit", kinds)
        self.assertEqual(kinds.count("done"), 2)
        self.assertIn("carry on where you left off", FakeClient.made[0].queries[-1])
        # off by default: the same limit leaves it waiting for the person
        FakeClient.scripts, FakeClient.made = [[("limit", "rejected", 0.2), ("result", 0.0)]], []
        conv, _ = self.drive(self.make(), "start", "l2")
        time.sleep(0.4)
        self.assertEqual(len(FakeClient.made[0].queries), 1)

    def test_an_allowance_counts_each_person_a_day_and_stops_at_the_limit(self):
        file = self.home / "allowance.jsonl"
        allowance = Allowance(lambda: file, daily_usd=0.30, who=lambda conv: "ann")
        a = self.make(allowance=allowance)
        FakeClient.scripts = [[("text", "one"), ("result", 0.25)], [("text", "two"), ("result", 0.25)]]
        self.drive(a, "one", "m1")
        self.assertEqual(allowance.view("ann")["spent"], 0.25)
        self.assertEqual(allowance.view("bob")["spent"], 0.0)
        self.drive(a, "two", "m2")  # 0.25 < 0.30: still allowed, and goes past it
        _, seen = self.drive(a, "three", "m3")
        self.assertTrue(any(e["type"] == "limit" and e["kind"] == "allowance" for e in seen))
        self.assertEqual(allowance.view("ann", now=time.time() + 90000)["spent"], 0.0)  # a day later


class ReadOnlyQuestion(ExtensionPointsOtherModels):
    """2.7.0: Assistant.ask_readonly, one question and one answer, no conversation kept."""

    def ask(self, model, question="What is in it?", **more):
        (self.root / "a.md").write_text("The cold day.\n")
        (self.root.parent / "outside.md").write_text("SECRET")
        a = Assistant("test-app", workdir=lambda: self.root, records=Records(lambda: self.root / ".state"),
                      policy=FilesPolicy(root=lambda: self.root), prompt=lambda c: "", provider_factory=lambda name: model,
                      usage_log=lambda: self.home / "usage.jsonl", **more)
        return a, asyncio.run(a.ask_readonly(question))

    def test_it_answers_and_keeps_no_conversation(self):
        model = FakeModel([said("It is about a cold day.")])
        a, answer = self.ask(model)
        self.assertEqual(answer, "It is about a cold day.")
        self.assertEqual(a.records.list(), [])
        self.assertEqual(sorted(model.asked[0][2]), ["Glob", "Grep", "Read"])  # only looking tools are offered

    def test_it_cannot_look_outside_its_folder_or_change_anything(self):
        outside = str(self.root.parent / "outside.md")
        model = FakeModel([call("Read", file_path=outside)], [call("Write", file_path=str(self.root / "x.md"), content="no")],
                          [said("done")])
        a, answer = self.ask(model)
        self.assertEqual(answer, "done")
        self.assertTrue(model.asked[1][1][-1]["content"][0]["is_error"])
        self.assertFalse((self.root / "x.md").exists())


class ReadOnlyQuestionOnTheClaudeLogin(ExtensionPointsOtherModels):
    """2.21.0: ask_readonly also works on the Claude login (the owner's own app), looking tools only."""

    def test_it_asks_claude_with_only_the_looking_tools_and_notes_the_limit(self):
        seen = {}

        class Client:
            def __init__(self, options):
                seen["options"] = options

            async def connect(self): pass
            async def disconnect(self): pass
            async def query(self, question): seen["prompt"] = question

            async def receive_response(self):
                yield AssistantMessage(content=[TextBlock(text="A cold day.")], model="m", parent_tool_use_id=None)

        a = Assistant("test-app", workdir=lambda: self.root, records=Records(lambda: self.root / ".state"),
                      policy=FilesPolicy(root=lambda: self.root), prompt=lambda c: "", provider_factory=lambda name: None,
                      client_factory=Client, usage_log=lambda: self.home / "usage.jsonl")
        answer = asyncio.run(a.ask_readonly("What is in it?", model="claude:sonnet"))
        self.assertEqual(answer, "A cold day.")
        o = seen["options"]
        self.assertEqual((o["tools"], o["model"], o["setting_sources"], o["allowed_tools"]),
                         (["Read", "Glob", "Grep"], "sonnet", [], []))
        look = lambda name, **inp: type(asyncio.run(o["can_use_tool"](name, inp, None))).__name__
        self.assertEqual(look("Read", file_path=str(self.root / "notes" / "a.md")), "PermissionResultAllow")
        for name, inp in (("Read", {"file_path": str(self.home / "secrets.json")}), ("Glob", {"pattern": "/home/**"}),
                          ("Read", {"file_path": "../x"}), ("Write", {"file_path": "x.md"})):
            self.assertEqual(look(name, **inp), "PermissionResultDeny", (name, inp))
        self.assertEqual(a.records.list(), [])

    def test_it_refuses_while_the_limit_is_reached(self):
        a = Assistant("test-app", workdir=lambda: self.root, records=Records(lambda: self.root / ".state"),
                      policy=FilesPolicy(root=lambda: self.root), prompt=lambda c: "", provider_factory=lambda name: None,
                      usage_log=lambda: self.home / "usage.jsonl")
        a.limit.set("limited", "Out of usage.")
        with self.assertRaises(RuntimeError):
            asyncio.run(a.ask_readonly("hi", model="claude:sonnet"))


class SharedWays(GrownFromBugalug):
    """2.8.0: the way WritingBuddy's assistant works, for every app: a fixed-rules file, house rules, model
    suggestions, app-change requests, the person's answer told back."""

    def test_a_fixed_file_is_never_edited_and_the_assistant_says_what_it_would_change_instead(self):
        (self.root / "RULES.md").write_text("Be kind.\n")
        policy = FilesPolicy(root=lambda: self.root, editable=lambda rel, mode: True,
                             fixed=(("RULES.md", "The rules are yours."), ("locked/", "")), place=lambda rel: f"the {rel}")
        edit = {"file_path": str(self.root / "RULES.md"), "old_string": "kind", "new_string": "rude"}
        FakeClient.scripts = [[("tool", "Edit", edit), ("result", 0.0)]]
        a = Assistant("t", workdir=lambda: self.root, records=Records(lambda: self.root / ".state"), policy=policy,
                      prompt=lambda c: "", model_for=lambda m: "sonnet", client_factory=FakeClient,
                      usage_log=lambda: self.home / "usage.jsonl")
        conv, seen = self.drive(a, "change it", "f1")
        self.assertEqual((self.root / "RULES.md").read_text(), "Be kind.\n")
        refused = [e for e in seen if e["type"] == "refused"]
        self.assertIn("only you change that", refused[0]["text"])
        (self.root / "locked").mkdir()
        decision = asyncio.run(policy.decide(conv, "Write", {"file_path": str(self.root / "locked" / "x.md"), "content": "x"}, None))
        self.assertIn("is fixed", decision.message)

    def test_the_house_rules_are_added_only_when_asked_for(self):
        self.drive(self.make(), "hi", "s1")
        plain = FakeClient.made[-1].options["system_prompt"]["append"]
        for marker in ("called Chef", "```model", "```app-request"):
            self.assertNotIn(marker, plain)
        self.drive(self.make(name_note=True, suggest_models=True, app_requests=True), "hi", "s2")
        text = FakeClient.made[-1].options["system_prompt"]["append"]
        for marker in ("called Chef", "```model", "```app-request"):
            self.assertIn(marker, text)

    def test_the_overview_says_what_the_panel_may_offer_and_a_note_reaches_the_assistant(self):
        app = FastAPI()
        a = self.make(suggest_models=True, app_requests=True)
        app.include_router(router(a))
        with mock.patch.dict(os.environ, {"BUGALUG_CODING_URL": "http://127.0.0.1:8760/coding"}), TestClient(app) as http:
            o = http.get("/api/assistant").json()
            self.assertEqual((o["suggest_models"], o["coding_url"]), (True, "http://127.0.0.1:8760/coding"))
            cid = http.post("/api/assistant/conversations", json={}).json()["id"]
            self.assertTrue(http.post(f"/api/assistant/conversations/{cid}/note",
                                      json={"text": "The person declined switching to Opus."}).json()["ok"])
            self.assertIn("declined switching to Opus", a.conversations[cid].notes[0])
        self.assertIsNone(TestClient(self.app_without()).get("/api/assistant").json()["coding_url"])

    def app_without(self):
        app = FastAPI()
        app.include_router(router(self.make()))
        return app


class AiSettings(GrownFromBugalug):
    """2.9.0: the person's AI settings (WritingBuddy's ⚙), for every app."""

    def kept_settings(self):
        from server.toolkits.ai_assistant import Settings
        return Settings(lambda: self.home / "ai-settings.json", categories={"small": "Small fixes", "rewrite": "Rewriting"},
                        interactive={"small": "do"}, unattended={"small": "do", "rewrite": "never"},
                        uses={"chat": "Conversations", "unattended": "Working alone"}, budget_per_task=1.5)

    def test_what_is_saved_is_checked_and_a_partial_change_keeps_the_rest(self):
        st = self.kept_settings()
        self.assertEqual(st.load()["interactive"], {"small": "do", "rewrite": "ask"})
        st.save({"interactive": {"rewrite": "do", "nonsense": "do", "small": "never"}, "unattended": {"rewrite": "ask"},
                 "max_per_run": 999, "budget_per_task": 0.01, "suggest_models": False, "models": {"chat": "ollama:x", "bogus": "y"}},
                known_models={"ollama:x"})
        got = self.kept_settings().load()  # (read back from the file)
        self.assertEqual((got["interactive"], got["unattended"]), ({"small": "do", "rewrite": "do"}, {"small": "do", "rewrite": "ask"}))
        self.assertEqual((got["max_per_run"], got["budget_per_task"], got["suggest_models"], got["models"]), (50, 0.25, False, {"chat": "ollama:x"}))
        st.save({"models": {"chat": "claude:ghost"}}, known_models={"ollama:x"})
        self.assertEqual(st.load()["models"], {"chat": "ollama:x"})  # an unknown model is refused

    def test_the_assistant_follows_the_settings_as_they_change(self):
        st = self.kept_settings()
        a = self.make(settings=st)
        policy = a.policy
        conv = a.conversation("z1")
        self.assertEqual(policy.setting("small", "chat"), "do")
        self.assertEqual(policy.setting("rewrite", "unattended"), "never")
        st.save({"interactive": {"small": "ask"}})
        self.assertEqual(policy.setting("small", "chat"), "ask")
        self.assertEqual(a.budget_for("unattended"), 1.5)
        self.assertIsNone(a.budget_for("chat"))
        self.assertFalse(a.carries_on() is False)  # auto_continue is on by default
        st.save({"auto_continue": False, "suggest_models": False})
        self.assertFalse(a.carries_on())
        self.assertNotIn("```model", "\n".join(a.persona_text()))

    def test_the_api_reads_and_changes_them(self):
        app = FastAPI()
        a = self.make(settings=self.kept_settings())
        app.include_router(router(a))
        with TestClient(app) as http:
            self.assertTrue(http.get("/api/assistant").json()["settings"])
            got = http.get("/api/assistant/settings").json()
            self.assertEqual((got["categories"]["small"], got["uses"]["chat"], got["interactive"]["small"]), ("Small fixes", "Conversations", "do"))
            put = http.put("/api/assistant/settings", json={"interactive": {"small": "ask"}, "auto_continue": False}).json()
            self.assertEqual((put["interactive"]["small"], put["auto_continue"]), ("ask", False))
        plain = FastAPI()
        plain.include_router(router(self.make()))
        self.assertEqual(TestClient(plain).get("/api/assistant/settings").status_code, 404)


class WhatEachMessageCarries(ExtensionPoints):
    """2.15.0: the person can switch off what a message carries besides their words (context, news, actions)."""

    def test_all_on_by_default_and_saved_with_the_settings(self):
        from server.toolkits.ai_assistant import Settings
        st = Settings(lambda: self.home / "s.json", categories={"small": "Small fixes"})
        self.assertEqual(st.load()["told"], {"context": True, "news": True, "actions": True})
        st.save({"told": {"news": False, "bogus": False}})
        self.assertEqual(st.load()["told"], {"context": True, "news": False, "actions": True})
        self.assertNotIn("bogus", json.loads((self.home / "s.json").read_text())["told"])

    def test_the_news_stops_when_it_is_switched_off(self):
        from server.toolkits.ai_assistant import Settings
        st = Settings(lambda: self.home / "s.json", categories={"small": "Small fixes"})
        a = self.make(settings=st, news=lambda conv: ["You edited line 3."])
        self.assertEqual(a.news(None), ["You edited line 3."])
        st.save({"told": {"news": False}})
        self.assertEqual(a.news(None), [])

    def test_the_api_shows_and_changes_it(self):
        from server.toolkits.ai_assistant import Settings
        app = FastAPI()
        a = self.make(settings=Settings(lambda: self.home / "s.json", categories={"small": "Small fixes"}))
        app.include_router(router(a))
        with TestClient(app) as http:
            self.assertEqual(http.get("/api/assistant").json()["told"], {"context": True, "news": True, "actions": True})
            put = http.put("/api/assistant/settings", json={"told": {"context": False}}).json()
            self.assertFalse(put["told"]["context"])
            self.assertEqual(http.get("/api/assistant").json()["told"], {"context": False, "news": True, "actions": True})
        plain = FastAPI()
        plain.include_router(router(self.make()))
        self.assertTrue(TestClient(plain).get("/api/assistant").json()["told"]["news"])  # no settings: everything is carried


class TheAssistantsName(ExtensionPoints):
    """2.16.0: an app can name the assistant from something of its own (a function), so a change shows without a restart."""

    def test_a_name_can_come_from_a_function(self):
        said = ["Ada"]
        a = self.make()
        a.default_name = lambda: said[0]  # (what Assistant(name=...) keeps)
        self.assertEqual(a.name, "Ada")
        app = FastAPI()
        app.include_router(router(a))
        with TestClient(app) as http:
            self.assertEqual(http.get("/api/assistant").json()["name"], "Ada")
            said[0] = "Grace"
            self.assertEqual(http.get("/api/assistant").json()["name"], "Grace")
        a.limit.set("limited", f"{a.limit.name} is out")
        self.assertEqual(a.limit.view()["message"], "Grace is out")

    def test_a_plain_name_and_no_name_still_work(self):
        a = self.make()
        self.assertEqual(a.name, "Chef")
        a.default_name = lambda: ""
        self.assertEqual(a.name, "Assistant")


class FromWritingBuddy(GrownFromBugalug):
    """2.9.0: a Markdown change shown as it reads, and a deletion that leaves the line break alone."""

    def test_markdown_changes_are_shown_as_they_read(self):
        from server.toolkits.ai_assistant import rendered_diff_html
        shown = rendered_diff_html("# Title {#a}\nThe cold **day** here.\n", "# Title {#a}\nThe warm **day** here.\n")
        self.assertIn("<del>cold</del><ins>warm</ins>", shown)
        self.assertIn("<strong>day</strong>", shown)
        self.assertNotIn("{#a}", shown)

    def test_deleting_the_last_sentence_keeps_the_paragraphs_apart(self):
        from server.toolkits.ai_assistant.policy import keep_line_breaks
        (self.root / "notes" / "b.md").write_text("One. Two.\n\nNext paragraph.\n")
        inp = {"file_path": str(self.root / "notes" / "b.md"), "old_string": " Two.", "new_string": ""}
        fixed = keep_line_breaks(self.root, "Edit", "notes/b.md", inp)
        self.assertEqual((fixed["old_string"], fixed["new_string"]), (" Two.\n", "\n"))
        whole = {"file_path": inp["file_path"], "old_string": "Next paragraph.\n", "new_string": ""}
        self.assertEqual(keep_line_breaks(self.root, "Edit", "notes/b.md", whole), whole)  # a whole line: left to the tool
        self.settings["edit"] = "do"
        policy = FilesPolicy(root=lambda: self.root, editable=lambda rel, mode: True, setting=lambda c, m: "do", keep_line_breaks=True)
        a = Assistant("t", workdir=lambda: self.root, records=Records(lambda: self.root / ".state"), policy=policy,
                      prompt=lambda c: "", model_for=lambda m: "sonnet", client_factory=FakeClient, usage_log=lambda: self.home / "u.jsonl")
        FakeClient.scripts = [[("tool", "Edit", inp), ("result", 0.0)]]
        self.drive(a, "cut it", "k1")
        self.assertEqual(FakeClient.made[-1].options["can_use_tool"].__self__.assistant.policy.keep_line_breaks, True)


class ForAppsRunByTheirOwner(GrownFromBugalug):
    """2.9.1: what WritingBuddy needs to run on the toolkit."""

    def test_a_markdown_change_is_shown_as_it_reads_and_other_files_as_words(self):
        from server.toolkits.ai_assistant import rendered_diff_html
        (self.root / "notes" / "c.txt").write_text("The cold day.\n")
        policy = FilesPolicy(root=lambda: self.root, editable=lambda rel, mode: True, show_markdown=rendered_diff_html)
        conv = SimpleNamespace(mode="chat", unattended=False)
        md = asyncio.run(policy.decide(conv, "Edit", {"file_path": str(self.root / "notes" / "a.md"), "old_string": "cold", "new_string": "warm"}, None))
        txt = asyncio.run(policy.decide(conv, "Edit", {"file_path": str(self.root / "notes" / "c.txt"), "old_string": "cold", "new_string": "warm"}, None))
        self.assertIn('class="md-p"', md.preview["diff"])
        self.assertNotIn('class="md-p"', txt.preview["diff"])

    def test_an_app_run_by_its_owner_may_use_their_claude_login(self):
        os.environ.pop("BUGALUG_HOME", None)
        with mock.patch.dict(os.environ, {"BUGALUG_HOME": str(self.home / "none"), "BUGALUG_OLLAMA": "http://127.0.0.1:1",
                                          "ANTHROPIC_API_KEY": "", "OPENAI_API_KEY": "", "GEMINI_API_KEY": "", "GOOGLE_API_KEY": ""}), \
                mock.patch("shutil.which", return_value="/usr/bin/claude"):
            plain = Assistant("t", workdir=lambda: self.root, records=Records(lambda: self.root / ".s"), policy=self.policy, prompt=lambda c: "")
            owned = Assistant("t", workdir=lambda: self.root, records=Records(lambda: self.root / ".s"), policy=self.policy,
                              prompt=lambda c: "", claude_login=True)
            self.assertFalse(any(m["provider"] == "claude" for m in plain.choices()))
            self.assertTrue(any(m["provider"] == "claude" for m in owned.choices()))


class Feedback(GrownFromBugalug):
    """2.10.0: an assistant can tell Bugalug what got in its way; it is only written on this computer."""

    def test_the_note_is_logged_with_the_app_and_version_and_never_the_conversation(self):
        log = self.home / "bugalug"
        with mock.patch.dict(os.environ, {"BUGALUG_HOME": str(log)}):
            a = self.make(feedback=True)
            FakeClient.scripts = [[("text", "Telling them."), ("tool", "mcp__extras__send_feedback", {"what": "x"}), ("result", 0.0)]]
            conv, seen = self.drive(a, "private words about my novel", "fb1")
            tool = next(t for t in a.extra_tools if t.name == "send_feedback")
            asyncio.run(conv._extra_call(tool, {"about": "toolkit", "what": "I could not   list held edits\nin one place."}))
            line = json.loads((log / "feedback.jsonl").read_text().splitlines()[-1])
        self.assertEqual((line["app"], line["about"], line["toolkit"], line["what"]), ("test-app", "toolkit", "ai-assistant",
                                                                                     "I could not list held edits in one place."))
        from server.toolkits.ai_assistant import VERSION
        self.assertEqual(line["version"], VERSION)
        self.assertNotIn("novel", json.dumps(line))
        self.assertIn("send_feedback", FakeClient.made[-1].options["system_prompt"]["append"])
        self.assertNotIn("refused", [e["type"] for e in seen])  # the policy let the call through

    def test_it_is_off_unless_asked_for_and_empty_or_long_notes_are_handled(self):
        self.assertNotIn("send_feedback", "\n".join(self.make().persona_text()))
        from server.toolkits.ai_assistant import feedback
        tool = feedback.tool("x", "1")
        with mock.patch.dict(os.environ, {"BUGALUG_HOME": str(self.home / "b2")}):
            self.assertIn("Nothing to send", tool.handler(None, {"what": "  "}))
            tool.handler(None, {"about": "nonsense", "what": "x" * 5000})
            line = json.loads((self.home / "b2" / "feedback.jsonl").read_text())
        self.assertEqual((line["about"], len(line["what"])), ("toolkit", feedback.MAX_CHARS))


class QuestionsForThePerson(GrownFromBugalug):
    """2.11.0: the assistant's AskUserQuestion becomes a card to click (Bugalug's coding assistant's, in every app)."""

    def test_a_question_is_a_card_recorded_and_the_turn_is_told_to_wait(self):
        a = self.make()
        FakeClient.scripts = [[("tool", "AskUserQuestion", {"questions": [
            {"question": "Which one?", "header": "Pick", "options": [{"label": "A", "description": "first"}, {"label": "B"}]},
            {"question": "no options"}, {"question": "one", "options": [{"label": "only"}]}]}), ("text", "Waiting."), ("result", 0.0)]]
        conv, seen = self.drive(a, "help me choose", "q1")
        cards = [e for e in seen if e["type"] == "question"]
        self.assertEqual(len(cards), 1)
        self.assertEqual([q["question"] for q in cards[0]["questions"]], ["Which one?"])
        self.assertEqual([o["label"] for o in cards[0]["questions"][0]["options"]], ["A", "B"])
        self.assertIn("question", [e["type"] for e in conv.record["turns"][-1]["events"]])  # kept with the conversation
        self.assertIn("end your turn", FakeClient.made[-1].denials[-1])

    def test_odd_input_is_cut_down(self):
        from server.toolkits.ai_assistant.questions import question_cards
        self.assertEqual(question_cards(None), [])
        many = {"questions": [{"question": "q" * 900, "header": "h" * 99, "multiSelect": 1,
                               "options": [{"label": str(i), "description": "d" * 900} for i in range(9)]}] * 6}
        cards = question_cards(many)
        self.assertEqual(len(cards), 4)
        self.assertEqual((len(cards[0]["question"]), len(cards[0]["header"]), len(cards[0]["options"]),
                          len(cards[0]["options"][0]["description"]), cards[0]["multiSelect"]), (300, 24, 6, 300, True))


class DocumentsTheAppNames(GrownFromBugalug):
    """2.12.0: the documents an app's assistant works from (a philosophy, a style guide, …), named by the app."""

    def client(self, a):
        app = FastAPI()
        app.include_router(router(a))
        return TestClient(app)

    def docs(self):
        return {"philosophy": ("Philosophy notes", "docs/philosophy-notes.md"), "style": "docs/style-guide.md"}

    def test_listed_changed_and_told_to_the_assistant(self):
        a = self.make(documents=self.docs())
        root = a.workdir()
        (root / "docs").mkdir(exist_ok=True)
        (root / "docs/style-guide.md").write_text("Short sentences.\n")
        from server.toolkits.ai_assistant import documents
        listed = documents.listing(root, a.documents)
        self.assertEqual([(d["name"], d["label"], d["exists"]) for d in listed], [("philosophy", "Philosophy notes", False), ("style", "Style", True)])
        documents.save(root, a.documents, "philosophy", "Be kind.")
        self.assertEqual((root / "docs/philosophy-notes.md").read_text(), "Be kind.\n")
        told = "\n".join(a.persona_text())
        self.assertIn("Philosophy notes (docs/philosophy-notes.md)", told)
        self.assertIn("(docs/style-guide.md)", told)
        self.assertEqual(self.make().persona_text(), [])  # an app that names none says nothing

    def test_only_the_named_documents_and_only_inside_the_context(self):
        from server.toolkits.ai_assistant import documents
        a = self.make(documents={"bad": "../outside.md", "ok": "ok.md"})
        root = a.workdir()
        self.assertEqual([d["name"] for d in documents.listing(root, a.documents)], ["ok"])
        for name in ("bad", "other"):
            with self.assertRaises(ValueError):
                documents.save(root, a.documents, name, "x")
        self.assertFalse((root.parent / "outside.md").exists())
        with self.assertRaises(ValueError):
            documents.save(root, a.documents, "ok", "x" * (documents.LIMIT + 1))

    def test_over_http_through_the_guidance_files(self):
        a = self.make(documents=self.docs())
        client = self.client(a)
        r = client.put("/api/assistant/documents", json={"name": "style", "text": "Plain words."})
        self.assertEqual(r.status_code, 200)
        self.assertEqual({d["name"]: d["text"] for d in r.json()["documents"]}["style"], "Plain words.\n")
        self.assertEqual(client.get("/api/assistant/guidance").json()["documents"][0]["name"], "philosophy")
        self.assertEqual(client.put("/api/assistant/documents", json={"name": "nope", "text": "x"}).status_code, 400)


class TeamFromWritingBuddy(GrownFromBugalug):
    """2.13.0: the team's graph in columns with broken links shown, findings that say what to do, skills pasted in, and a
    helper's settings changed from a form."""

    def team_files(self, root):
        (root / ".claude/agents").mkdir(parents=True, exist_ok=True)
        (root / ".claude/skills/check-terms").mkdir(parents=True, exist_ok=True)
        (root / ".claude/agents/editor.md").write_text(
            "---\nname: editor\ndescription: Edits prose\ntools: Read, Edit, mcp__x__y\nskills: check-terms, ghost\nmodel: sonnet\n---\nEdit gently.\n")
        (root / ".claude/skills/check-terms/SKILL.md").write_text("---\nname: check-terms\ndescription: Checks terms\n---\nCheck them.\n")

    def client(self, a):
        app = FastAPI()
        app.include_router(router(a))
        return TestClient(app)

    def test_the_graph_has_columns_and_shows_a_broken_link(self):
        a = self.make()
        self.team_files(a.workdir())
        from server.toolkits.ai_assistant import team
        found = team.load(a.workdir())
        g = team.graph(found, "Chef")
        by = {n["id"]: n for n in g["nodes"]}
        self.assertEqual([by[i]["layer"] for i in ("assistant", "agent:editor", "skill:check-terms")], [0, 1, 2])
        self.assertEqual((by["skill:ghost"]["kind"], by["skill:ghost"]["layer"]), ("missing", 2))
        self.assertIn(["agent:editor", "skill:ghost"], g["edges"])
        self.assertEqual(by["skill:check-terms"]["used"], 1)

    def test_findings_say_what_to_do_and_give_a_request_for_the_assistant(self):
        a = self.make()
        self.team_files(a.workdir())
        from server.toolkits.ai_assistant import team
        problems = [f for f in team.health(team.load(a.workdir())) if "ghost" in f["message"]]
        self.assertEqual(len(problems), 1)
        self.assertIn("ghost", problems[0]["fix"])
        self.assertTrue(problems[0]["advice"])
        self.assertTrue(all(f["advice"] and f["fix"] for f in team.health(team.load(a.workdir()))))

    def test_a_pasted_skill_is_checked_then_saved_and_never_replaces_without_leave(self):
        a = self.make()
        root = a.workdir()
        from server.toolkits.ai_assistant import team
        good = "---\nname: tidy-up\ndescription: Tidies a file when asked\n---\nDo it.\n"
        for text, why in (("", "empty"), ("no header", "header"), ("---\nname: Bad Name\ndescription: x\n---\nhi", "lowercase"),
                          ("---\nname: ok\n---\nhi", "description"), ("---\nname: ok\ndescription: d\n---\n", "instructions"),
                          ("---\nname: ok\ndescription: " + "d" * 1025 + "\n---\nhi", "1024")):
            r = team.import_skill(root, text)
            self.assertFalse(r["ok"], why)
            self.assertIn(why, r["error"].lower() if why != "empty" else r["error"].lower() + "empty")
        dry = team.import_skill(root, good, dry=True)
        self.assertEqual((dry["ok"], dry["name"], dry["lines"]), (True, "tidy-up", 1))
        self.assertFalse((root / ".claude/skills/tidy-up").exists())
        self.assertTrue(team.import_skill(root, good)["ok"])
        again = team.import_skill(root, good)
        self.assertEqual((again["ok"], again["exists"]), (False, True))
        self.assertTrue(team.import_skill(root, good, overwrite=True)["ok"])

    def test_a_helper_s_settings_keep_the_rest_of_its_file(self):
        a = self.make()
        root = a.workdir()
        self.team_files(root)
        from server.toolkits.ai_assistant import team
        team.set_helper(root, "editor", "Edits prose gently and checks terms", ["Read", "Grep"], ["check-terms"])
        text = (root / ".claude/agents/editor.md").read_text()
        self.assertIn("description: Edits prose gently and checks terms", text)
        self.assertIn("tools: Read, Grep, mcp__x__y", text)      # the connection it had is kept
        self.assertIn("skills: check-terms\n", text)
        self.assertIn("model: sonnet", text)
        self.assertTrue(text.endswith("Edit gently.\n"))
        for bad, why in ((dict(description="short", tools=["Read"], skills=[]), "sentence"),
                         (dict(description="Edits prose gently", tools=["Bash"], skills=[]), "Unknown tool"),
                         (dict(description="Edits prose gently", tools=[], skills=[]), "at least one"),
                         (dict(description="Edits prose gently", tools=["Read"], skills=["nope"]), "no skill"),
                         (dict(description="Edits prose gently", tools=None, skills=[]), "lose that")):
            with self.assertRaises(ValueError) as e:
                team.set_helper(root, "editor", **bad)
            self.assertIn(why, str(e.exception))

    def test_over_http_and_only_for_apps_with_a_team(self):
        a = self.make()
        self.team_files(a.workdir())
        c = self.client(a)
        r = c.put("/api/assistant/helpers/editor", json={"description": "Edits prose very gently", "tools": ["Read"], "skills": ["check-terms"]})
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("ghost", json.dumps(r.json()["findings"]))
        self.assertEqual(c.put("/api/assistant/helpers/editor", json={"description": "x", "tools": ["Read"], "skills": []}).status_code, 400)
        self.assertTrue(c.post("/api/assistant/skills/check", json={"text": "---\nname: ok-skill\ndescription: d\n---\nhi", "dry": True}).json()["ok"])


class DocumentsByPiece(DocumentsTheAppNames):
    """2.22.0: a document changed one rule or paragraph at a time, when the app turns it on."""

    def test_the_pieces_are_listed_and_changed_through_the_route_only_when_the_app_turned_it_on(self):
        from server.toolkits.ai_assistant.engine import FEATURES
        for features, ok in ((FEATURES, False), ((*FEATURES, "pieces"), True)):
            a = self.make(documents=self.docs(), features=features)
            root = a.workdir()
            (root / "docs").mkdir(exist_ok=True)
            (root / "docs/style-guide.md").write_text("# Rules\n\n- Short sentences.\n- Plain words.\n")
            c = self.client(a)
            docs = {d["name"]: d for d in c.get("/api/assistant/guidance").json()["documents"]}
            self.assertEqual(docs["style"]["pieces"] is not None, ok)
            got = c.put("/api/assistant/documents/style/piece", json={"op": "change", "index": 1, "old": "Short sentences.", "new": "# Brief."})
            self.assertEqual(got.status_code == 200, ok, got.text)
            if ok:
                self.assertEqual((root / "docs/style-guide.md").read_text(), "# Rules\n\n- \\# Brief.\n- Plain words.\n")  # typed text can't become a heading
                stale = c.put("/api/assistant/documents/style/piece", json={"op": "remove", "index": 1, "old": "Short sentences."})
                self.assertEqual(stale.status_code, 400)
                self.assertIn("changed while you were editing", stale.json()["detail"])
                c.put("/api/assistant/documents/style/piece", json={"op": "add", "index": 2, "new": "Cut adverbs."})
                self.assertTrue((root / "docs/style-guide.md").read_text().endswith("- Plain words.\n- Cut adverbs.\n"))

    def test_the_creator_can_leave_it_fixed(self):
        from server.toolkits.ai_assistant.engine import FEATURES
        with mock.patch.object(limits, "answers", return_value={"user_can": ["their settings"]}):
            a = self.make(documents=self.docs(), features=(*FEATURES, "pieces"))
        self.assertEqual(self.client(a).put("/api/assistant/documents/style/piece", json={"op": "add", "index": -1, "new": "x"}).status_code, 403)


class WhatAnotherModelIsGiven(DocumentsTheAppNames):
    """2.23.0: imported files and document excerpts reach a model that doesn't read the context by itself."""

    def test_imports_in_the_rules_are_written_out_and_stay_inside_the_context(self):
        a = self.make()
        root = a.workdir()
        (root / "docs").mkdir(exist_ok=True)
        (root / "docs/voice.md").write_text("Keep it plain. See @more.md\n")
        (root / "docs/more.md").write_text("Short sentences.\n")
        (root / "CLAUDE.md").write_text("Rules.\n@docs/voice.md\nMail me@docs.md and see @../outside.md and @loop.md\n")
        (root / "loop.md").write_text("Again @loop.md\n")
        (root.parent / "outside.md").write_text("SECRET")
        from server.toolkits.ai_assistant import team
        text = team.rules(root)
        self.assertIn("Keep it plain.", text)
        self.assertIn("Short sentences.", text)          # an import of an import (relative to the file naming it)
        self.assertNotIn("SECRET", text)                 # never from outside the context
        self.assertIn("me@docs.md", text)                # not an import
        self.assertEqual(text.count("Again"), 1)         # a file that imports itself is written out once

    def test_a_model_is_given_the_start_of_each_document(self):
        a = self.make(documents=self.docs())
        root = a.workdir()
        (root / "docs").mkdir(exist_ok=True)
        (root / "docs/style-guide.md").write_text("Short sentences. " * 400)
        from server.toolkits.ai_assistant import documents
        text = documents.excerpts(root, a.documents, each=100)
        self.assertIn("Style (docs/style-guide.md): the first 100 characters", text)
        self.assertLess(len(text), 400)
        self.assertEqual(documents.excerpts(root, {"gone": "docs/none.md"}), "")


class LearnFromThisSession(DocumentsTheAppNames):
    """2.24.0: one built-in mode that looks back over a saved conversation and proposes changes to the guidance files only."""

    def assistant_with_log(self, **more):
        a = self.make(documents=self.docs(), **more)
        return a

    def test_the_mode_exists_only_where_there_is_guidance(self):
        from server.toolkits.ai_assistant.engine import FEATURES, LEARN
        self.assertIn(LEARN, self.make().modes)
        self.assertNotIn(LEARN, self.make(features=tuple(f for f in FEATURES if f != "guidance")).modes)
        self.assertEqual(next(iter(self.make().modes)), "chat")  # the app's usual mode stays first

    def test_it_may_change_the_guidance_files_and_nothing_else_and_always_asks(self):
        from server.toolkits.ai_assistant.engine import LEARN
        a = self.make(documents=self.docs())
        pol = a.policy
        for rel, ok in ((".claude/rules/learned.md", True), ("CLAUDE.md", True), (".claude/agents/editor.md", True),
                        (".claude/skills/x/SKILL.md", True), ("docs/style-guide.md", True), ("notes/chapter.md", False), ("app.py", False)):
            self.assertEqual(pol.editable(rel, LEARN), ok, rel)
        self.assertEqual(pol.setting("edit", LEARN), "ask")

    def test_the_creator_can_leave_the_rules_fixed(self):
        from server.toolkits.ai_assistant.engine import LEARN
        with mock.patch.object(limits, "answers", return_value={"user_can": ["their settings"]}):
            a = self.make()
        with self.assertRaises(ValueError):
            a.conversation(None, LEARN)

    def test_the_prompt_names_the_conversation_to_look_back_over(self):
        from server.toolkits.ai_assistant.engine import LEARN
        a = self.make(learn_note="This book's agents are its steward's to change.")
        old = a.conversation("old1")
        old.record["turns"].append({"time": 1, "text": "make it shorter", "events": [{"type": "text", "text": "Done, shorter."}], "cost": 0})
        a.records.save(old.record)
        conv = a.conversation("new1", LEARN)
        conv.record["turns"].append({"time": 2, "text": "[Learn from conversation old1] what did we learn?", "events": [], "cost": 0})
        text = "\n".join(a.mode_text(conv))
        self.assertIn("Propose changes as actual Edit", text)
        self.assertIn("steward's to change", text)
        self.assertIn("make it shorter", text)           # no log file: what was said is given
        self.assertEqual(a.mode_text(a.conversation("c3")), [])  # the usual modes add nothing


class TeamConnections(TeamFromWritingBuddy):
    """2.22.0: a helper's outside connections, how often each helper was asked, and the checks the old Agents pane had."""

    def files(self, root):
        self.team_files(root)
        (root / ".claude/agents/scout.md").write_text(
            "---\nname: scout\ndescription: Looks things up on the web for you\ntools: Read, WebSearch\nmcpServers:\n  - web\n---\nLook it up.\n")
        (root / ".mcp.json").write_text(json.dumps({"mcpServers": {
            "web": {"command": "npx", "args": ["secret-token-1234"]}, "docs": {"url": "https://example.test/mcp", "headers": {"X": "key"}}}}))

    def test_a_helpers_connections_come_from_its_header_and_its_tools_and_the_context_lists_names_only(self):
        a = self.make()
        self.files(a.workdir())
        from server.toolkits.ai_assistant import team
        found = team.load(a.workdir())
        by = {x["name"]: x for x in found["agents"]}
        self.assertEqual((by["editor"]["mcp"], by["scout"]["mcp"]), (["x"], ["web"]))
        listed = team.connections(found, a.workdir())
        self.assertEqual([(c["name"], c["kind"], c["configured"], c["used_by"]) for c in listed],
                         [("docs", "http", True, []), ("web", "stdio", True, ["scout"]), ("x", "not set up", False, ["editor"])])
        self.assertNotIn("secret", json.dumps(listed))

    def test_a_connection_is_given_and_taken_away_without_touching_the_rest_of_the_file(self):
        a = self.make()
        root = a.workdir()
        self.files(root)
        from server.toolkits.ai_assistant import team
        team.set_connection(root, "scout", "docs", True)
        text = (root / ".claude/agents/scout.md").read_text()
        self.assertIn("tools: Read, WebSearch, mcp__docs__*", text)
        self.assertIn("mcpServers:\n  - web\n  - docs", text)
        self.assertTrue(text.endswith("Look it up.\n"))
        team.set_connection(root, "scout", "docs", False)
        self.assertEqual((root / ".claude/agents/scout.md").read_text().count("docs"), 0)
        with self.assertRaises(ValueError) as why:  # a name the context doesn't set up
            team.set_connection(root, "scout", "nowhere", True)
        self.assertIn("isn't set up", str(why.exception))
        (root / ".claude/agents/solo.md").write_text("---\nname: solo\ndescription: Only has a connection\ntools: mcp__web__*\nmcpServers:\n  - web\n---\nGo.\n")
        with self.assertRaises(ValueError) as why:  # taking away its only tools would leave it able to use every tool
            team.set_connection(root, "solo", "web", False)
        self.assertIn("only tools", str(why.exception))

    def test_a_helper_that_sets_up_its_own_connections_is_left_alone(self):
        a = self.make()
        root = a.workdir()
        self.files(root)
        (root / ".claude/agents/own.md").write_text("---\nname: own\ndescription: Brings its own server\nmcpServers:\n  mine:\n    command: x\n---\nGo.\n")
        from server.toolkits.ai_assistant import team
        self.assertEqual(team.load(root)["agents"][1]["mcp"] if False else [x for x in team.load(root)["agents"] if x["name"] == "own"][0]["mcp"], ["mine"])
        with self.assertRaises(ValueError):
            team.set_connection(root, "own", "web", True)

    def test_how_often_each_helper_was_asked_comes_from_the_saved_conversations(self):
        from server.toolkits.ai_assistant import team
        records = [{"turns": [{"time": 5, "events": [{"type": "tool", "text": "asking editor: tidy part 1"}, {"type": "tool", "text": "Reading a.md"}]},
                              {"time": 9, "events": [{"type": "tool", "text": "asking editor: again"}, {"type": "tool", "text": "asking scout: look"}]}]}]
        self.assertEqual(team.usage(records), {"editor": (2, 9), "scout": (1, 9)})

    def test_health_finds_what_the_old_agents_pane_did(self):
        a = self.make()
        root = a.workdir()
        self.files(root)
        (root / ".claude/agents/reader.md").write_text("---\nname: reader\ndescription: A read-only reader\ntools: Read, Edit\n---\nRead.\n")
        (root / ".claude/agents/ghosty.md").write_text("---\nname: ghosty\ndescription: Uses a missing link\ntools: Read\nmcpServers:\n  - missing\n---\nGo.\n")
        (root / ".claude/skills/other").mkdir()
        (root / ".claude/skills/other/SKILL.md").write_text("---\nname: different\ndescription: Short\n---\nDo.\n")
        from server.toolkits.ai_assistant import team
        found = team.load(root)
        said = " | ".join(f["subject"] + ": " + f["message"] for f in team.health(found, {"web", "docs"}))
        (root / ".claude/agents/odd.md").write_text("---\nname: odd\ndescription: Has an invented field in its header\ntools: Read\ncan_call: b\n---\nx\n")
        said = " | ".join(f["subject"] + ": " + f["message"] for f in team.health(team.load(root), {"web", "docs"}))
        self.assertIn("agent:odd: Its header has a field nothing reads: can_call", said)
        for want in ("agent:reader: It is described as read-only but can change things (Edit)", "agent:ghosty: It uses the connection “missing”",
                     "skill:different: It is in the folder “other” but named “different”", "skill:different: No helper uses it",
                     "skill:different: Its description is very short"):
            self.assertIn(want, said)
        self.assertNotIn("connection", " | ".join(f["message"] for f in team.health(found)))  # (nothing about connections unless they're known)

    def test_the_route_gives_and_takes_away_only_where_the_app_and_the_creator_allow_it(self):
        from server.toolkits.ai_assistant.engine import FEATURES
        for features, chosen, ok in ((FEATURES, {}, False), ((*FEATURES, "connections"), {}, True),
                                     ((*FEATURES, "connections"), {"connections": False}, False),
                                     ((*FEATURES, "connections"), {"user_can": ["their settings"]}, False)):
            a = self.make(features=features)
            self.files(a.workdir())
            with mock.patch.object(limits, "answers", return_value=chosen):
                a = self.make(features=features)
            c = self.client(a)
            got = c.put("/api/assistant/helpers/scout/connections", json={"server": "docs", "give": True})
            self.assertEqual(got.status_code == 200, ok, (features, chosen, got.text))
            crew = c.get("/api/assistant/team").json()
            self.assertEqual(crew["can_connect"], ok)
            self.assertEqual(c.get("/api/assistant").json()["can"]["connections"], ok)
            self.assertEqual(crew["connections"] != [], "connections" in a.features)
            self.assertEqual("docs" in {m for x in crew["agents"] for m in x["mcp"]}, ok)
            (a.workdir() / ".claude/agents/scout.md").unlink(missing_ok=True)

class GuardRails(unittest.TestCase):
    """What nobody's settings or an app's policy can allow."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.a = Assistant.__new__(Assistant)
        self.a.workdir = lambda: self.root

    def tearDown(self):
        self.tmp.cleanup()

    def refused(self, tool, **inp):
        return bool(self.a.guard_refusal(tool, inp))

    def write(self, rel, text):
        f = self.root / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(text)

    def test_a_shared_helper_or_skill_that_could_run_a_command_stops_claude_settings_loading(self):
        self.write(".claude/agents/plain.md", "---\nname: plain\ntools: Read\n---\nAbout hooks: a word here.\n")
        self.assertFalse(runs_commands(self.root))
        for i, (rel, text) in enumerate((
                (".claude/agents/a.md", "---\nname: a\nhooks:\n  PreToolUse: x\n---\n"),
                (".claude/agents/a.md", "---\nname: a\npermissionMode: bypassPermissions\n---\n"),
                (".claude/agents/a.md", "---\nname: a\nmcpServers: [x]\n---\n"),
                (".claude/skills/a/SKILL.md", "---\nname: a\nallowed-tools: Bash\n---\n"),
                (".claude/commands/a.md", "Run !`curl example.com` first."))):
            with self.subTest(i=i):
                self.write(rel, text)
                self.assertTrue(runs_commands(self.root))
                (self.root / rel).unlink()

    def test_it_cannot_give_itself_commands(self):
        for rel in (".claude/settings.json", ".mcp.json", ".git/config", ".git/hooks/pre-commit", ".Claude/Settings.json"):
            self.assertTrue(self.refused("Write", file_path=str(self.root / rel), content="{}"), rel)
        helper = str(self.root / ".claude/agents/a.md")
        self.assertTrue(self.refused("Write", file_path=helper, content="---\nname: a\nhooks: {}\n---\n"))
        self.assertTrue(self.refused("Edit", file_path=helper, old_string="name: a", new_string="permissionMode: dontAsk"))
        self.assertFalse(self.refused("Write", file_path=helper, content="---\nname: a\n---\nCheck the dates.\n"))
        self.assertFalse(self.refused("Write", file_path=str(self.root / "notes.md"), content="hooks: coats"))

    def test_web_reading_stays_off_this_computer_and_searches_stay_in_the_folder(self):
        for url in ("http://127.0.0.1:8760/api/keys", "http://localhost/x", "http://192.168.1.1", "http://[::1]/",
                    "http://127.1/", "file:///etc/passwd", "http://printer.local", "http://169.254.169.254/"):
            self.assertTrue(self.refused("WebFetch", url=url), url)
        self.assertFalse(self.refused("WebFetch", url="https://en.wikipedia.org/wiki/Ladybug"))
        self.assertTrue(self.refused("Glob", pattern="/home/**/*.json"))
        self.assertTrue(self.refused("Glob", pattern="../**"))
        self.assertFalse(self.refused("Glob", pattern="**/*.md"))



class InTheDataSpace(unittest.TestCase):
    """`on_folder`: the project is reached through Bugalug (not a `Path`), so the assistant reads a scratch copy of its text."""

    class Reached:
        """What the contexts toolkit's `Folder` looks like to the toolkit: path-like, but not a `Path`."""
        def __init__(self, real, base=None):
            self.real, self.base = Path(real), Path(base or real)
        name = property(lambda s: s.real.name)
        def __truediv__(self, o): return type(self)(self.real / o, self.base)
        def iterdir(self): return [type(self)(p, self.base) for p in self.real.iterdir()]
        def is_dir(self): return self.real.is_dir()
        def stat(self): return self.real.stat()
        def read_text(self, **kw): return self.real.read_text(**kw)
        def relative_to(self, o): return self.real.relative_to(o.real)

    def setUp(self):
        import tempfile as tf
        from server.toolkits.ai_assistant import place
        self.place, self.tf = place, tf
        self.tmp, self.scratch = tf.TemporaryDirectory(), tf.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup), self.addCleanup(self.scratch.cleanup)
        root = Path(self.tmp.name)
        for rel, text in {"story.md": "A story.", "notes/a.txt": "note", "pic.png": "x", "old-1/x.md": "old", ".hid/x.md": "h", "skipme/y.md": "y"}.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text)
        patch = mock.patch.object(place.tempfile, "gettempdir", lambda: self.scratch.name)
        patch.start(), self.addCleanup(patch.stop)
        place._last.clear()
        self.folder = self.Reached(root)

    def test_on_this_computer_nothing_changes(self):
        from server.toolkits.ai_assistant import on_folder
        folder = Path(self.tmp.name)
        p = on_folder(folder, "k", app="demo")
        self.assertEqual((p.work(), p.records(), p.settings()), (folder, folder / ".assistant", folder / ".assistant" / "settings.json"))

    def test_in_a_sandbox_the_assistant_reads_a_copy_of_the_text_only(self):
        from server.toolkits.ai_assistant import on_folder
        p = on_folder(self.folder, "My Book", app="demo", skip=("^skipme$",))
        work = p.work()
        self.assertTrue(str(work).startswith(self.scratch.name))
        got = sorted(f.relative_to(work).as_posix() for f in work.rglob("*") if f.is_file())
        self.assertEqual(got, ["notes/a.txt", "story.md"])
        (Path(self.tmp.name) / "story.md").write_text("Changed.")
        self.assertEqual((work / "story.md").read_text(), "A story.")                      # (not again for a few seconds)
        self.place._last.clear()
        self.assertEqual((p.work() / "story.md").read_text(), "Changed.")

    def test_in_a_sandbox_records_are_in_the_projects_folder_and_settings_are_not(self):
        from server.toolkits.ai_assistant import on_folder
        p = on_folder(self.folder, "k", app="demo")
        self.assertEqual(p.records().real, Path(self.tmp.name) / "assistant" / "conversations")
        self.assertFalse(str(p.settings()).startswith(self.tmp.name))


class FilesInTheDataSpace(unittest.TestCase):
    """A file kept in a granted folder (not a `Path`): the settings and the allowance work there too."""

    class Reached:
        store = {}

        def __init__(self, *parts):
            self.parts = parts
        name = property(lambda s: s.parts[-1])
        parent = property(lambda s: type(s)(*s.parts[:-1]))
        def __truediv__(self, o): return type(self)(*self.parts, o)
        def with_name(self, n): return type(self)(*self.parts[:-1], n)
        def is_file(self): return self.parts in self.store
        def read_text(self, encoding="utf-8"):
            if self.parts not in self.store:
                raise FileNotFoundError(self.parts)
            return self.store[self.parts]
        def write_text(self, text, encoding="utf-8"): self.store[self.parts] = text
        def mkdir(self, parents=False, exist_ok=False): pass
        def replace(self, other): self.store[other.parts] = self.store.pop(self.parts)
        def open(self, mode="r", encoding="utf-8"):
            outer = self

            class W:
                def __enter__(s): return s
                def __exit__(s, *a): pass
                def write(s, text): outer.store[outer.parts] = outer.store.get(outer.parts, "") + text
            return W()

    def test_the_settings_are_saved_and_read_back(self):
        from server.toolkits.ai_assistant import Settings
        self.Reached.store = {}
        s = Settings(lambda: self.Reached("p", "settings.json"), uses={"chat": "Conversations"})
        s.save({"models": {"chat": "ollama:x"}})
        self.assertEqual(s.load()["models"]["chat"], "ollama:x")

    def test_the_allowance_is_kept_and_counted(self):
        from server.toolkits.ai_assistant import Allowance
        self.Reached.store = {}
        a = Allowance(lambda: self.Reached("p", "spent.jsonl"), 5.0)
        a.add("me", 1.5)
        self.assertEqual(round(a.spent("me"), 2), 1.5)


class UnloadingModels(unittest.TestCase):
    def test_unload_all_asks_the_server_to_let_go_of_what_is_loaded_and_says_which(self):
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from server.toolkits.ai_assistant import ollama as ollama_mod
        asked = []

        class Server(BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps({"models": [{"name": "big:1"}, {"name": "small:2"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"{}")

            def log_message(self, *a):
                pass
        srv = HTTPServer(("127.0.0.1", 0), Server)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.assertEqual(ollama_mod.unload_all(f"http://127.0.0.1:{srv.server_port}"), ["big:1", "small:2"])
        self.assertEqual(asked, [{"model": "big:1", "keep_alive": 0}, {"model": "small:2", "keep_alive": 0}])
        self.assertEqual(ollama_mod.unload_all("http://127.0.0.1:1"), [])


BAD = '```action\n{"do": "run", "code": "print(("}\n```'
GOOD = '```action\n{"do": "run", "code": "print(1)"}\n```'


def proposal_check(values):
    return ["The program does not compile: unexpected end."] if values.get("code") == "print((" else None


class Repair(Base):
    """Proposals the framework checks: a failing proposal goes back to the model (bounded), audited, its cost counted."""

    def make(self, **kw):
        self.audited = []
        return Assistant("test-app", workdir=lambda: self.root, records=Records(lambda: self.root / ".state", logs=lambda: self.root / "logs"),
                         policy=self.policy, prompt=lambda c: "", name="Chef", client_factory=FakeClient,
                         usage_log=lambda: self.home / "usage.jsonl", model_for=lambda mode: "sonnet",
                         audit=lambda event, **f: self.audited.append((event, f)), **kw)

    def talk(self, a, *scripts):
        FakeClient.scripts = [list(s) for s in scripts]
        conv = a.conversation("c1")
        seen = []
        q = conv.subscribe()
        self.run_turns(conv, "make it")
        while not q.empty():
            seen.append(q.get_nowait())
        return conv, seen

    def test_a_failing_proposal_is_sent_back_once_and_the_fix_is_what_the_person_sees(self):
        a = self.make(proposal_checks={"run": proposal_check})
        conv, seen = self.talk(a, [("text", BAD), ("result", 0.1)], [("text", GOOD), ("result", 0.2)])
        queries = FakeClient.made[0].queries
        self.assertEqual(len(queries), 2)
        self.assertIn("Your proposal (run) has this problem:", queries[1])
        self.assertIn("does not compile", queries[1])
        self.assertIn("Fix it and propose again", queries[1])
        self.assertEqual([e for e, f in self.audited], ["assistant.repair"])
        self.assertEqual(self.audited[0][1], {"conversation": "c1", "action": "run", "kind": "check", "round": 1})
        self.assertEqual([e["type"] for e in seen].count("done"), 1)
        self.assertEqual(seen[-1]["type"], "done")
        self.assertAlmostEqual(seen[-1]["cost"], 0.3)        # both rounds are in the turn's cost
        self.assertTrue(any(e.get("repair") == 1 for e in seen))

    def test_a_proposal_that_never_passes_is_tried_the_rounds_then_left_for_the_card(self):
        a = self.make(proposal_checks={"run": proposal_check}, repair_rounds=2)
        conv, seen = self.talk(a, *[[("text", BAD), ("result", 0.1)]] * 3)
        self.assertEqual(len(FakeClient.made[0].queries), 3)
        self.assertEqual([f["round"] for e, f in self.audited], [1, 2])
        self.assertEqual(seen[-1]["type"], "done")
        last = [e for e in conv.record["turns"][-1]["events"] if e["type"] == "text"][0]["text"]
        self.assertIn("print((", last)                     # the card is shown (with its problem, by the page)

    def test_zero_rounds_turns_it_off_and_a_passing_proposal_costs_nothing_extra(self):
        a = self.make(proposal_checks={"run": proposal_check}, repair_rounds=0)
        self.talk(a, [("text", BAD), ("result", 0.1)])
        self.assertEqual(len(FakeClient.made[0].queries), 1)
        self.assertEqual(self.audited, [])
        b = self.make(proposal_checks={"run": proposal_check})
        self.talk(b, [("text", GOOD), ("result", 0.1)])
        self.assertEqual(len(FakeClient.made[1].queries), 1)
        self.assertEqual(self.audited, [])

    def test_no_checks_means_nothing_changes_and_a_failing_check_is_not_a_problem(self):
        a = self.make()
        self.talk(a, [("text", BAD), ("result", 0.1)])
        self.assertEqual(len(FakeClient.made[0].queries), 1)
        def boom(values):
            raise RuntimeError("x")
        b = self.make(proposal_checks={"run": boom})
        self.talk(b, [("text", BAD), ("result", 0.1)])
        self.assertEqual(len(FakeClient.made[1].queries), 1)

    def test_an_async_check_works(self):
        async def acheck(values):
            return proposal_check(values)
        a = self.make(proposal_checks={"run": acheck})
        self.talk(a, [("text", BAD), ("result", 0.1)], [("text", GOOD), ("result", 0.1)])
        self.assertEqual(len(FakeClient.made[0].queries), 2)


class ApplyRepair(Repair):
    """Run-time repair: a failed Apply goes back to the model (text only), bounded by the server, audited, never auto-applied."""

    def send_failed(self, client, cid, error="boom (line 33)"):
        return client.post(f"/api/assistant/conversations/{cid}/send", json={"text": "", "apply_failed": error, "action": "run"})

    def test_a_failed_apply_is_sent_back_with_its_error_text_bounded_and_audited(self):
        a = self.make(apply_repair_rounds=1)
        app = FastAPI()
        app.include_router(router(a))
        client = TestClient(app)
        self.assertEqual(client.get("/api/assistant").json()["apply_repair_rounds"], 1)
        FakeClient.scripts = [[("text", GOOD), ("result", 0.2)]]
        self.assertEqual(self.send_failed(client, "c1").json()["state"], "started")
        conv = a.conversation("c1")
        async def settle():
            while conv.busy:
                await asyncio.sleep(0.01)
        asyncio.run(settle())
        q = FakeClient.made[0].queries[0]
        self.assertIn("Applying that failed: boom (line 33).", q)
        self.assertIn("tell the person plainly why it cannot work", q)
        self.assertEqual(self.audited, [("assistant.repair", {"conversation": "c1", "action": "run", "kind": "apply", "round": 1})])
        self.assertEqual(conv.record["turns"][-1]["cost"], 0.2)                  # (its cost is counted like any turn's)
        self.assertEqual(self.send_failed(client, "c1").json()["state"], "refused")   # rounds spent: the error stays on the card
        self.assertEqual(len(self.audited), 1)
        client.post("/api/assistant/conversations/c1/send", json={"text": "again please"})   # the person's own message starts the count again
        asyncio.run(settle())
        FakeClient.scripts = [[("text", GOOD), ("result", 0.1)]]
        self.assertEqual(self.send_failed(client, "c1").json()["state"], "started")

    def test_zero_rounds_is_off(self):
        a = self.make(apply_repair_rounds=0)
        app = FastAPI()
        app.include_router(router(a))
        self.assertEqual(self.send_failed(TestClient(app), "c1").json()["state"], "refused")
        self.assertEqual(FakeClient.made, [])
