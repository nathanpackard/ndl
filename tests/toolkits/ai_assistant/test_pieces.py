"""pieces.py: a Markdown document changed one piece at a time, never breaking the rest."""
import asyncio
import json
import os
import tempfile
from pathlib import Path
import unittest

from server.toolkits.ai_assistant import loop, models, ollama, pieces as blocks, team

DOC = """---
name: writer
description: Drafts.
---
# Rules

Intro paragraph
over two lines.

- First rule.
- Second rule,
  wrapped.
  - a nested point
- Third rule.

## Code

```
- not a rule
# not a heading
```

| a | b |
|---|---|

<!-- a note -->

Last paragraph.
"""

def kinds(text):
    return [(p["kind"], p["text"]) for p in blocks.parse(text)]

class Parse(unittest.TestCase):
    def test_pieces(self):
        k = kinds(DOC)
        self.assertEqual([x[0] for x in k], ["fixed", "heading", "para", "item", "item", "item", "heading",
                                             "fixed", "fixed", "fixed", "para"])
        self.assertEqual(k[2][1], "Intro paragraph\nover two lines.")
        self.assertEqual(k[4][1], "Second rule,\nwrapped.\n- a nested point")
        self.assertIn("# not a heading", k[7][1])  # code stays one locked piece

    def test_numbered_and_lazy_lines(self):
        k = kinds("1. One\n2. Two\ncontinued\n")
        self.assertEqual(k, [("item", "One"), ("item", "Two\ncontinued")])

def apply(text, *a, **kw):
    out, err = blocks.change(text, *a, **kw)
    assert err is None, err
    return out

class Change(unittest.TestCase):
    def test_changing_one_piece_leaves_the_rest_byte_for_byte(self):
        out = apply(DOC, "change", 3, "First rule.", "The first rule, reworded.")
        self.assertEqual(out, DOC.replace("- First rule.", "- The first rule, reworded."))

    def test_a_multi_line_item_keeps_its_shape(self):
        out = apply(DOC, "change", 4, "Second rule,\nwrapped.\n- a nested point", "Second,\nstill wrapped.\n- a nested point")
        self.assertIn("- Second,\n  still wrapped.\n  - a nested point\n- Third rule.", out)

    def test_typed_markdown_cant_break_the_structure(self):
        out = apply(DOC, "change", 3, "First rule.", "# Not a heading\n---\n- not a new item")
        # (a "- " line inside an item becomes a point under it: still inside the item)
        self.assertIn("- \\# Not a heading\n  \\---\n  - not a new item\n- Second rule,", out)
        self.assertEqual([p["kind"] for p in blocks.parse(out)], [p["kind"] for p in blocks.parse(DOC)])
        para = apply(DOC, "change", 2, "Intro paragraph\nover two lines.", "## sneaky\n- list?\n\n\nfine")
        self.assertIn("\\## sneaky\n\\- list?\nfine\n\n- First rule.", para)
        self.assertEqual(len(blocks.parse(para)), len(blocks.parse(DOC)))

    def test_locked_pieces_and_changes_made_meanwhile_are_refused(self):
        for i in (0, 1, 7, 8, 9):
            self.assertEqual(blocks.change(DOC, "change", i, blocks.parse(DOC)[i]["text"], "x")[1], "That part is kept exactly as it is.")
        out, err = blocks.change(DOC, "change", 3, "What I saw before.", "Mine.")
        self.assertIn("changed while you were editing", err)
        self.assertEqual(out, DOC)
        self.assertIn("Remove", blocks.change(DOC, "change", 3, "First rule.", "  \n")[1])
        self.assertIsNotNone(blocks.change(DOC, "change", 99, "", "x")[1])

    def test_remove(self):
        out = apply(DOC, "remove", 3, "First rule.")
        self.assertEqual(out, DOC.replace("- First rule.\n", ""))
        out = apply(DOC, "remove", 2, "Intro paragraph\nover two lines.")
        self.assertEqual(out, DOC.replace("Intro paragraph\nover two lines.\n\n", ""))
        out = apply(DOC, "remove", 10, "Last paragraph.")
        self.assertTrue(out.endswith("<!-- a note -->\n"))

    def test_add_after_an_item_continues_the_list(self):
        out = apply(DOC, "add", 5, new="Fourth rule.")
        self.assertIn("- Third rule.\n- Fourth rule.\n\n## Code", out)
        self.assertEqual(apply("1. One\n2. Two\n", "add", 1, new="Three"), "1. One\n2. Two\n3. Three\n")

    def test_add_under_a_heading_joins_the_list_that_follows(self):
        text = "## Rules\n\n- Old.\n"
        self.assertEqual(apply(text, "add", 0, new="New first."), "## Rules\n\n- New first.\n- Old.\n")

    def test_add_a_paragraph(self):
        self.assertEqual(apply("# T\n\nOne.\n", "add", 1, new="Two."), "# T\n\nOne.\n\nTwo.\n")
        self.assertEqual(apply("# T\n\nOne.\n", "add", 0, new="Zero.", kind="para"), "# T\n\nZero.\n\nOne.\n")

    def test_add_at_the_top_goes_under_a_header(self):
        out = apply("---\nname: x\n---\nBody.\n", "add", -1, new="First.")
        self.assertEqual(out, "---\nname: x\n---\n\nFirst.\n\nBody.\n")
        self.assertEqual(apply("Body.\n", "add", -1, new="First."), "First.\n\nBody.\n")

    def test_an_empty_document(self):
        self.assertEqual(apply("", "add", -1, new="Hello."), "Hello.\n")
        self.assertEqual(apply("", "add", -1, new="Hello.", kind="item"), "- Hello.\n")


class Renaming(unittest.TestCase):
    def test_a_helper_takes_a_new_name_and_remembers_the_old_one(self):
        with tempfile.TemporaryDirectory() as folder:
            team.save(folder, "agent", "editor", "---\nname: editor\ndescription: Checks the writing carefully.\n---\n\nRead it twice.\n")
            team.save(folder, "agent", "other", "---\nname: other\ndescription: Another helper altogether.\n---\n\nx\n")
            for bad in ("other", "../up", ""):
                with self.assertRaises(ValueError):
                    team.rename_helper(folder, "editor", bad)
            team.rename_helper(folder, "editor", "proofreader")
            self.assertEqual(sorted(x["name"] for x in team.load(folder)["agents"]), ["other", "proofreader"])
            self.assertEqual(team.formerly(folder, "proofreader"), ["editor"])
            self.assertIn("Read it twice.", (Path(folder) / ".claude/agents/proofreader.md").read_text())

if __name__ == "__main__":
    unittest.main()


class ThroughTheGateway(unittest.TestCase):
    """An app holds no AI key: asked through Bugalug's gateway (BUGALUG_AI_URL), which adds it."""

    def setUp(self):
        import http.server
        import threading
        from unittest import mock
        self.seen = []
        self.offered = ["anthropic", "local"]
        outer = self

        class Fake(http.server.BaseHTTPRequestHandler):
            def reply(self, obj):
                out = json.dumps(obj).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def do_GET(self):
                outer.seen.append(("GET", self.path, dict(self.headers)))
                self.reply({"providers": outer.offered} if self.path.endswith("/providers") else {"models": [], "data": []})

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                outer.seen.append(("POST", self.path, dict(self.headers), json.loads(body)))
                if self.path.endswith("/claude/complete"):
                    return self.reply({"content": [{"type": "text", "text": "from the login"},
                                                   {"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "a.md"}, "extra": 1}],
                                       "stop": "tool_use", "usage": {"input_tokens": 7, "output_tokens": 2}})
                self.reply({"content": [{"type": "text", "text": "hi"}], "stop_reason": "end_turn", "usage": {}})

            def log_message(self, *a):
                pass
        self.srv = http.server.HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_port}/t/TOKEN"
        self.env = mock.patch.dict(os.environ, {"BUGALUG_AI_URL": self.base, "ANTHROPIC_API_KEY": "sk-ant-in-env",
                                                "BUGALUG_HOME": tempfile.mkdtemp()})
        self.env.start()
        models._gateway_providers.update(at=0.0, names=())

    def tearDown(self):
        self.env.stop()
        self.srv.shutdown()
        self.srv.server_close()

    def test_providers_are_whatever_the_gateway_has_a_key_for(self):
        self.assertEqual(models.api_key("anthropic"), "gateway")
        self.assertEqual(models.api_key("openai"), "")  # the gateway has none
        self.assertEqual(self.seen[0][1], "/t/TOKEN/providers")

    def test_no_key_from_the_environment_or_a_file_reaches_an_app(self):
        home = Path(os.environ["BUGALUG_HOME"])
        (home / "secrets.json").write_text(json.dumps({"openai": "sk-from-file"}))
        self.assertEqual(models.api_key("openai"), "")
        self.assertNotIn("sk-ant-in-env", json.dumps(self.seen))

    def test_a_model_is_asked_through_the_gateway_with_a_placeholder_not_a_key(self):
        reply = asyncio.run(loop.Anthropic("claude-sonnet-5-5", models.api_key("anthropic")).complete("be brief", [], []))
        self.assertEqual(reply.content[0]["text"], "hi")
        post = next(s for s in self.seen if s[0] == "POST")
        self.assertEqual(post[1], "/t/TOKEN/anthropic/v1/messages")
        self.assertEqual({k.lower(): v for k, v in post[2].items()}.get("x-api-key"), "gateway")

    def test_addresses_are_rewritten_for_each_provider_and_only_those(self):
        e = loop.endpoint
        self.assertEqual(e("anthropic", "https://api.anthropic.com/v1/messages"), self.base + "/anthropic/v1/messages")
        self.assertEqual(e("google", "https://generativelanguage.googleapis.com/v1beta/models?pageSize=200"),
                         self.base + "/google/v1beta/models?pageSize=200")
        self.assertEqual(e("openai", "https://api.openai.com/v1/chat/completions"), self.base + "/openai/v1/chat/completions")
        self.assertEqual(e("openai", "https://other.example/v1"), "https://other.example/v1")  # a compatible service of their own
        self.assertEqual(e("anthropic", "https://api.openai.com/v1/x"), "https://api.openai.com/v1/x")

    def test_models_on_this_computer_go_through_it_too(self):
        self.assertEqual(ollama.server(), self.base + "/local")

    def test_in_a_sandbox_the_owners_claude_login_is_a_model_the_host_answers_and_only_when_the_gateway_offers_it(self):
        os.environ["BUGALUG_SANDBOX"] = "1"
        self.addCleanup(os.environ.pop, "BUGALUG_SANDBOX", None)
        models._gateway_providers.update(at=0.0, names=())
        self.assertFalse(models.owner_login())                                      # the host doesn't offer it
        self.offered = ["anthropic", "claude"]
        models._gateway_providers.update(at=0.0, names=())
        self.assertTrue(models.owner_login())
        ids = [c["id"] for c in models.choices(("claude",), True)]
        self.assertIn("claude:sonnet", ids)
        reply = asyncio.run(models.provider("claude:sonnet").complete("be brief", [{"role": "user", "content": "hi"}],
                                                                       [{"name": "Read", "description": "d", "input_schema": {"type": "object"}}]))
        post = next(s for s in self.seen if s[0] == "POST")
        self.assertEqual(post[1], "/t/TOKEN/claude/complete")
        self.assertEqual(post[3]["model"], "claude:sonnet")
        self.assertEqual(post[3]["tools"][0]["name"], "Read")
        self.assertNotIn("authorization", {k.lower() for k in post[2]})              # no login, no key, nothing from the app
        self.assertEqual(reply.content[0], {"type": "text", "text": "from the login"})
        self.assertEqual(reply.content[1], {"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "a.md"}})
        self.assertEqual(reply.stop, "tool_use")

    def test_outside_a_sandbox_the_login_is_claude_codes_own_and_the_gateway_is_not_asked_for_it(self):
        os.environ.pop("BUGALUG_SANDBOX", None)
        self.offered = ["claude"]
        models._gateway_providers.update(at=0.0, names=())
        self.assertFalse(models.in_sandbox())
        self.assertFalse(models.owner_login())                                      # settings.json says no here

    def test_without_a_gateway_only_the_operators_environment_is_used(self):
        os.environ.pop("BUGALUG_AI_URL")
        home = Path(os.environ["BUGALUG_HOME"])
        (home / "secrets.json").write_text(json.dumps({"openai": "sk-from-file"}))
        self.assertEqual(models.api_key("openai"), "")
        self.assertEqual(models.api_key("anthropic"), "sk-ant-in-env")
