"""The caller ticket goes to the gateway on every call the ai-assistant toolkit makes to it, never to a provider's own address,
and each overlapping turn keeps its own (the loop hands its calls to threads with asyncio.to_thread, which copies the context)."""
import asyncio
import http.server
import json
import os
import threading
import unittest
from unittest import mock

from server.toolkits.ai_assistant import loop, models
from server.toolkits.app_server import caller


class Gateway:
    def __init__(self, test):
        self.seen = []
        seen = self.seen

        class H(http.server.BaseHTTPRequestHandler):
            def answer(self):
                if self.command == "POST":
                    self.rfile.read(int(self.headers.get("Content-Length") or 0))
                seen.append((self.path, self.headers.get("X-Bugalug-Caller")))
                out = json.dumps({"content": [{"type": "text", "text": "hi"}], "stop": "end_turn", "providers": ["anthropic"],
                                  "data": [], "models": []}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)
            do_GET = do_POST = answer

            def log_message(self, *a):
                pass
        self.srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        test.addCleanup(self.srv.server_close)
        test.addCleanup(self.srv.shutdown)
        self.base = f"http://127.0.0.1:{self.srv.server_port}/t/TOKEN"
        patch = mock.patch.dict(os.environ, {"BUGALUG_AI_URL": self.base})
        patch.start()
        test.addCleanup(patch.stop)


class Ticket(unittest.TestCase):
    def test_a_turn_through_the_gateway_carries_the_ticket(self):
        gw = Gateway(self)

        async def turn(ticket):
            if ticket:
                caller.set_ticket(ticket)
            await loop.ClaudeLogin("sonnet").complete("s", [{"role": "user", "content": "hi"}], [])
            await loop.Anthropic("m", "key").complete("s", [{"role": "user", "content": "hi"}], [])

        async def go():
            await asyncio.gather(*[turn(t) for t in ("t-a", "t-b", "t-c", "")])
        asyncio.run(go())
        got = sorted(t or "" for _, t in gw.seen)
        self.assertEqual(got, sorted(["t-a", "t-b", "t-c", ""] * 2))   # (two calls each)

    def test_overlapping_turns_each_keep_their_own_across_threads(self):
        gw = Gateway(self)

        async def turn(ticket):
            caller.set_ticket(ticket)
            for _ in range(3):
                await loop.ClaudeLogin("sonnet").complete("s", [], [])
                await asyncio.sleep(0.01)
        async def go():
            await asyncio.gather(turn("one"), turn("two"))
        asyncio.run(asyncio.wait_for(go(), 20))
        self.assertEqual(sorted(t for _, t in gw.seen), ["one"] * 3 + ["two"] * 3)

    def test_the_providers_and_model_lists_carry_it_and_a_provider_address_does_not(self):
        gw = Gateway(self)
        token = caller.set_ticket("t-9")
        try:
            models._gateway_providers.update(at=0.0, names=())
            models.gateway_providers()
            loop.list_models("anthropic", "gateway")
            self.assertEqual({t for _, t in gw.seen}, {"t-9"})
            self.assertEqual(len(gw.seen), 2)
            self.assertEqual(loop.gateway_headers("https://api.anthropic.com/v1/messages"), {})      # (never a provider's own address)
            self.assertEqual(loop.gateway_headers("http://127.0.0.1:1/other"), {})
            self.assertEqual(loop.gateway_headers(gw.base + "/anthropic/v1/x"), {"X-Bugalug-Caller": "t-9"})
        finally:
            caller.reset_ticket(token)

    def test_no_ticket_sends_no_header(self):
        gw = Gateway(self)
        asyncio.run(loop.ClaudeLogin("sonnet").complete("s", [], []))
        self.assertEqual([t for _, t in gw.seen], [None])
