"""ask.py: one question to a model, answered to a schema, with pictures. Against a fake model server."""
import base64
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from server.toolkits.ai_assistant import ask, ollama


class Fake(BaseHTTPRequestHandler):
    seen = []
    answers = []
    tags = [{"name": "plain:1b"}, {"name": "gemma4:26b"}, {"name": "x:cloud"}]
    capabilities = {"plain:1b": ["completion", "tools"], "gemma4:26b": ["completion", "vision", "tools"]}

    def log_message(self, *a):
        pass

    def reply(self, body, status=200):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.reply({"models": self.tags})

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/show":
            return self.reply({"capabilities": self.capabilities.get(body["model"], [])})
        Fake.seen.append(body)
        said = Fake.answers.pop(0) if Fake.answers else '{"ok": true}'
        if said is None:
            return self.reply({"error": "boom"}, 500)
        self.reply({"message": {"role": "assistant", "content": said}})


class Asking(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.env = mock.patch.dict(os.environ, {"BUGALUG_OLLAMA": f"http://127.0.0.1:{cls.server.server_port}", "BUGALUG_AI_URL": ""})
        cls.env.start()

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        Fake.seen, Fake.answers = [], []
        ask._seeing.update({"at": 0.0, "from": None, "models": []})

    def test_a_schema_makes_the_answer_data_and_the_model_leaves_the_card(self):
        schema = {"type": "object", "properties": {"title": {"type": "string"}}}
        Fake.answers = ['{"title": "Kite"}']
        got = ask.ask("Plan.", system="You plan.", schema=schema, model="ollama:plain:1b")
        self.assertEqual(got, {"title": "Kite"})
        sent = Fake.seen[0]
        self.assertEqual((sent["model"], sent["format"], sent["stream"], sent["keep_alive"], sent["think"]), ("plain:1b", schema, False, 0, False))
        self.assertEqual([m["role"] for m in sent["messages"]], ["system", "user"])

    def test_without_a_schema_the_answer_is_text_and_gpt_oss_thinks_a_little(self):
        Fake.answers = ["hello"]
        self.assertEqual(ask.ask("Hi", model="gpt-oss:20b"), "hello")
        self.assertEqual((Fake.seen[0]["think"], "format" in Fake.seen[0], [m["role"] for m in Fake.seen[0]["messages"]]), ("low", False, ["user"]))

    def test_pictures_go_as_base64_and_choose_a_model_that_can_see(self):
        Fake.answers = ["a bird"]
        self.assertEqual(ask.ask("What?", images=[b"\x89PNGdata"]), "a bird")
        sent = Fake.seen[0]
        self.assertEqual(sent["model"], "gemma4:26b")                                     # (not the one that can't see, and not the cloud one)
        self.assertEqual(sent["messages"][-1]["images"], [base64.b64encode(b"\x89PNGdata").decode()])
        self.assertEqual(ask.models(vision=True), ["gemma4:26b"])

    def test_a_picture_that_is_empty_or_too_large_is_refused_before_anything_is_sent(self):
        for bad in (b"", b"x" * (ask.MAX_IMAGE + 1)):
            with self.assertRaises(ask.Unanswered):
                ask.ask("What?", images=[bad], model="gemma4:26b")
        self.assertEqual(Fake.seen, [])

    def test_a_bad_answer_is_tried_again_then_reported_in_plain_words(self):
        schema = {"type": "object"}
        told = []
        Fake.answers = ["not json", '{"a": 1}']
        self.assertEqual(ask.ask("x", schema=schema, model="plain:1b", say=told.append), {"a": 1})
        self.assertEqual((len(Fake.seen), len(told)), (2, 1))
        Fake.seen, Fake.answers = [], ["nope", None]
        with self.assertRaisesRegex(ask.Unanswered, "plain:1b could not answer"):
            ask.ask("x", schema=schema, model="plain:1b")
        self.assertEqual(len(Fake.seen), 2)

    def test_options_go_through_and_pick_names_a_model_or_says_what_is_here(self):
        Fake.answers = ["ok"]
        ask.ask("x", model="plain:1b", options={"temperature": 0})
        self.assertEqual(Fake.seen[0]["options"], {"temperature": 0})
        self.assertEqual((ask.pick(), ask.pick(vision=True), ask.pick("ollama:plain:1b")), ("gemma4:26b", "gemma4:26b", "plain:1b"))
        with self.assertRaisesRegex(ask.Unanswered, "no model called nope here"):
            ask.pick("nope")

    def test_an_online_model_answers_to_a_schema_through_its_provider_and_is_asked_again_when_the_answer_is_not_usable(self):
        from server.toolkits.ai_assistant import loop, models

        class Provider:
            def __init__(self, said):
                self.said, self.seen = list(said), []

            async def complete(self, system, messages, tools):
                self.seen.append((system, messages, tools))
                return loop.Reply([{"type": "text", "text": self.said.pop(0)}])
        schema = {"type": "object", "properties": {"title": {"type": "string"}}, "required": ["title"]}
        provider = Provider(['Sure! not json', '```json\n{"title": "Kite"}\n```'])
        with mock.patch.object(models, "provider", lambda model: provider):
            self.assertEqual(ask.ask("a title", system="You write.", schema=schema, model="claude:sonnet"), {"title": "Kite"})
        self.assertIn('"required": ["title"]', provider.seen[0][0])                         # (the schema goes in the words)
        self.assertEqual(provider.seen[0][2], [])                                            # (no tools)
        self.assertEqual(len(provider.seen), 2)
        self.assertIn("not usable", provider.seen[1][1][-1]["content"][0]["text"])
        with mock.patch.object(models, "provider", lambda model: Provider(['{"other": 1}', '{"other": 1}'])), self.assertRaises(ask.Unanswered):
            ask.ask("x", schema=schema, model="openai:gpt-4o")                               # (a required field missing, twice)
        with self.assertRaisesRegex(ask.Unanswered, "this computer only"):
            ask.ask("what is this?", images=[b"x"], model="claude:sonnet")                  # (pictures never leave this computer)
        self.assertEqual(ask.pick("claude:sonnet"), "claude:sonnet")                        # (named by the app: no look at Ollama)

    def test_the_online_models_a_person_has_are_listed_for_planning_best_first(self):
        from server.toolkits.ai_assistant import models
        offered = [{"id": "claude:haiku"}, {"id": "claude:opus"}, {"id": "claude:sonnet"}, {"id": "google:gemini"}, {"id": "claude:"}]
        with mock.patch.object(models, "choices", lambda **k: offered), mock.patch.object(models, "owner_login", lambda: True):
            self.assertEqual(ask.online(), ["claude:sonnet", "claude:opus", "google:gemini", "claude:haiku"])
        with mock.patch.object(models, "choices", side_effect=OSError("no gateway")):
            self.assertEqual(ask.online(), [])

    def test_with_no_model_it_says_so(self):
        with mock.patch.object(ollama, "installed", lambda: []), self.assertRaisesRegex(ask.Unanswered, "no model here"):
            ask.ask("x")


if __name__ == "__main__":
    unittest.main()
