"""embed.py: embeddings asked of Bugalug's gateway, by capability, in groups the host accepts, with its refusals in plain words. A fake gateway."""
import base64
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

from server.toolkits.ai_assistant import embed


class Fake(BaseHTTPRequestHandler):
    seen = []
    fail = None            # (status, body)
    engine = "nomic-embed-text:latest"

    def log_message(self, *a):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        Fake.seen.append((self.path, body, self.headers.get("X-Bugalug-Caller")))
        status, out = Fake.fail or (200, None)
        if out is None:
            items = body.get("input") or body.get("texts") or body.get("images")
            out = {"model": body["model"], "engine": Fake.engine, "dimensions": 2, "embeddings": [[float(i), 1.0] for i, _ in enumerate(items)],
                   "usage": {"input_tokens": len(items), "output_tokens": 0}}
        data = json.dumps(out).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class Embedding(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), Fake)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.env = mock.patch.dict(os.environ, {"BUGALUG_AI_URL": f"http://127.0.0.1:{cls.server.server_port}/t/TOKEN"})
        cls.env.start()

    @classmethod
    def tearDownClass(cls):
        cls.env.stop()
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        Fake.seen, Fake.fail = [], None

    def test_texts_are_asked_by_capability_and_come_back_in_order_with_the_model_that_made_them(self):
        got = embed.embed(["a", "b", "c"])
        self.assertEqual((got.engine, got.dimensions, got.tokens, len(got.vectors)), ("nomic-embed-text:latest", 2, 3, 3))
        self.assertEqual(Fake.seen[0][:2], ("/t/TOKEN/embeddings/text", {"model": "embed-text", "input": ["a", "b", "c"]}))
        self.assertEqual(embed.embed("one").vectors, [[0.0, 1.0]])

    def test_a_long_list_goes_in_groups_the_host_accepts_and_the_vectors_stay_in_order(self):
        got = embed.embed([f"t{i}" for i in range(150)])
        self.assertEqual([len(b["input"]) for _, b, _ in Fake.seen], [64, 64, 22])
        self.assertEqual(len(got.vectors), 150)
        Fake.seen = []
        embed.embed(["x" * 300_000, "y" * 300_000])
        self.assertEqual(len(Fake.seen), 2)                                       # (by size too)

    def test_pictures_go_as_base64_and_words_can_be_made_into_the_pictures_space(self):
        embed.embed_images([b"\x89PNGdata"])
        self.assertEqual(Fake.seen[0][:2], ("/t/TOKEN/embeddings/image", {"model": "embed-image", "images": [base64.b64encode(b"\x89PNGdata").decode()]}))
        embed.embed_images(texts=["a red kite"])
        self.assertEqual(Fake.seen[1][1], {"model": "embed-image", "texts": ["a red kite"]})
        for bad in (dict(), dict(images=[b"x"], texts=["y"])):
            with self.assertRaises(embed.Unembedded) as e:
                embed.embed_images(**bad)
            self.assertEqual(e.exception.code, "invalid")

    def test_the_hosts_refusals_arrive_in_its_words_with_a_closed_code(self):
        for status, code, message in ((503, "no_model", "No model on this computer can make picture embeddings yet."),
                                      (429, "busy", "The model on this computer is busy."), (413, "too_large", "At most 64 texts."),
                                      (429, None, "You're out of it.")):
            Fake.fail = (status, {"error": {"type": "gateway", "message": message, **({"code": code} if code else {})}})
            with self.assertRaises(embed.Unembedded) as e:
                embed.embed(["x"])
            self.assertEqual((e.exception.code, e.exception.message), (code or "limit", message))

    def test_bad_input_and_no_gateway_are_said_plainly_and_nothing_is_sent(self):
        for bad in ([], [1], None):
            with self.assertRaises(embed.Unembedded):
                embed.embed(bad)
        with mock.patch.dict(os.environ, {"BUGALUG_AI_URL": ""}):
            with self.assertRaises(embed.Unembedded) as e:
                embed.embed("x")
        self.assertEqual(e.exception.code, "no_gateway")
        self.assertEqual(Fake.seen, [])

    def test_an_unreachable_host_or_a_changed_model_midway_is_an_error_not_wrong_vectors(self):
        with mock.patch.dict(os.environ, {"BUGALUG_AI_URL": "http://127.0.0.1:9/t/TOKEN"}):
            with self.assertRaises(embed.Unembedded) as e:
                embed.embed("x")
        self.assertEqual(e.exception.code, "failed")
        answers = iter(["m1", "m2"])
        real = embed._post
        with mock.patch.object(embed, "_post", lambda p, b, t: {**real(p, b, t), "engine": next(answers)}):
            with self.assertRaisesRegex(embed.Unembedded, "changed"):
                embed.embed([f"t{i}" for i in range(100)])


if __name__ == "__main__":
    unittest.main()
