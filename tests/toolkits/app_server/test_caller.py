"""The caller ticket: Guard keeps X-Bugalug-Caller for the request, and caller_headers() sends it back to the gateway."""
import asyncio
import contextvars
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from server.toolkits.app_server import caller, caller_headers, create


class Ticket(unittest.TestCase):
    def setUp(self):
        self.app = create("T")

        @self.app.get("/api/who")
        async def who(pause: float = 0) -> dict:
            first = caller_headers()
            await asyncio.sleep(pause)                                   # (other requests run meanwhile)
            via_thread = await asyncio.to_thread(caller_headers)         # to_thread copies the context
            lost = await asyncio.get_running_loop().run_in_executor(None, caller_headers)   # run_in_executor does not
            kept = await asyncio.get_running_loop().run_in_executor(None, caller.run_in_context(caller_headers))
            return {"first": first, "after": caller_headers(), "thread": via_thread, "executor": lost, "in_context": kept}

        @self.app.get("/api/plain")
        def plain() -> dict:                                             # (a plain def runs in FastAPI's thread pool)
            return caller_headers()

    def test_no_ticket_is_no_header(self):
        r = TestClient(self.app).get("/api/who").json()
        self.assertEqual(r, {k: {} for k in r})
        self.assertEqual(caller_headers(), {})

    def test_the_ticket_follows_the_request_and_its_threads(self):
        r = TestClient(self.app).get("/api/who", headers={"X-Bugalug-Caller": "t-1"}).json()
        want = {"X-Bugalug-Caller": "t-1"}
        self.assertEqual((r["first"], r["after"], r["thread"], r["in_context"]), (want, want, want, want))
        self.assertEqual(r["executor"], {})                              # (why the clients use to_thread)
        self.assertEqual(TestClient(self.app).get("/api/plain", headers={"X-Bugalug-Caller": "t-2"}).json(), {"X-Bugalug-Caller": "t-2"})
        self.assertEqual(caller_headers(), {})                           # (nothing left behind afterwards)

    def test_overlapping_requests_keep_their_own(self):
        client = TestClient(self.app)

        def ask(ticket):
            return client.get("/api/who?pause=0.2", headers={"X-Bugalug-Caller": ticket}).json()
        with ThreadPoolExecutor(6) as pool:
            tickets = [f"t-{i}" for i in range(6)]
            answers = list(pool.map(ask, tickets))
        for ticket, a in zip(tickets, answers):
            want = {"X-Bugalug-Caller": ticket}
            self.assertEqual((a["first"], a["after"], a["thread"], a["in_context"]), (want,) * 4)

    def test_two_requests_in_one_loop(self):
        async def go():
            import httpx
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url="http://testserver") as c:
                return await asyncio.gather(*[c.get("/api/who?pause=0.1", headers={"X-Bugalug-Caller": t}) for t in ("a", "b", "")])
        try:
            a, b, none = [r.json() for r in asyncio.run(go())]
        except ImportError:
            self.skipTest("no httpx")
        self.assertEqual((a["thread"], b["thread"], none["thread"]), ({"X-Bugalug-Caller": "a"}, {"X-Bugalug-Caller": "b"}, {}))

    def test_a_plain_thread_needs_the_context_copied(self):
        token = caller.set_ticket("t-9")
        try:
            got = {}
            ctx = contextvars.copy_context()
            threading.Thread(target=lambda: got.update(plain=caller_headers())).start()
            t = threading.Thread(target=lambda: got.update(copied=ctx.run(caller_headers)))
            t.start()
            t.join()
            time.sleep(0.1)
            self.assertEqual(got["plain"], {})
            self.assertEqual(got["copied"], {"X-Bugalug-Caller": "t-9"})
        finally:
            caller.reset_ticket(token)
