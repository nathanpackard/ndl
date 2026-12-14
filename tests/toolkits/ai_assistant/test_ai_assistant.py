"""ai-assistant toolkit: contract tests, run in every app that uses it. A scripted stand-in for the Claude
client replays what the AI says and does (with the SDK's own message types, and asking permission the
way the real client does), so every path is tested without spending an AI call."""
import asyncio
import json
import os
import tempfile
import unittest
from unittest import mock
from pathlib import Path
from types import SimpleNamespace

from claude_agent_sdk import (AssistantMessage, PermissionResultAllow, RateLimitEvent, ResultMessage, TextBlock,
                              ToolResultBlock, ToolUseBlock, UserMessage)
from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.toolkits.ai_assistant import Assistant, FilesPolicy, Records, loop, router, team
from server.toolkits.app_server import limits


class FakeClient:
    """Plays one scripted turn per query: ("text", s), ("tool", name, input), ("result", cost),
    ("limit", status), ("wait", seconds)."""
    scripts = []
    made = []

    def __init__(self, options):
        self.options, self.queries, self.models = options, [], []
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
                if ok and name in ("Edit", "Write"):
                    p = Path(inp["file_path"])
                    if name == "Write":
                        p.parent.mkdir(parents=True, exist_ok=True)
                        p.write_text(inp["content"])
                    else:
                        p.write_text(p.read_text().replace(inp["old_string"], inp["new_string"], 1))
                yield UserMessage(content=[ToolResultBlock(tid, "done" if ok else getattr(result, "message", ""), not ok)])
            elif kind == "limit":
                info = SimpleNamespace(status=step[1], rate_limit_type="five_hour", resets_at=None, utilization=0.9)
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
        self.assertEqual([m["role"] for m in model.asked[-1][1]], ["user", "assistant", "user"])  # it's told what was said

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

    def test_what_an_app_leaves_out_is_not_offered(self):
        model = FakeModel([said("ok")])
        self.send(self.assistant(model, features=()), "hello")
        system, _, tools = model.asked[0]
        self.assertEqual(tools, [])
        self.assertNotIn("```choices", system)
        self.assertNotIn("Checks the writing", system)
        with self.assertRaises(ValueError):
            self.assistant(model, features=("dancing",))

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


class SharedContexts(Base):
    def test_a_context_that_could_run_commands_is_loaded_without_its_settings(self):
        self.run_turns(self.a.conversation("c1"), "hello")
        self.assertEqual(FakeClient.made[-1].options["setting_sources"], ["project"])
        (self.root / ".claude").mkdir()
        (self.root / ".claude" / "settings.json").write_text('{"hooks": {}}')
        self.run_turns(self.a.conversation("c2"), "hello")
        self.assertEqual(FakeClient.made[-1].options["setting_sources"], [])

