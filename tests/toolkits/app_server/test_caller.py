"""The caller ticket: Guard keeps X-Bugalug-Caller for the request, and caller_headers() sends it back to the gateway."""
import asyncio
import contextvars
import json
import sys
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from server.toolkits.app_server import caller, caller_headers, create


async def _headers_async():
    return caller_headers()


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
        """Overlapping requests on ONE event loop, driven straight through ASGI (no httpx, so it runs in every environment)."""
        async def call(ticket):
            headers = [(b"host", b"127.0.0.1")] + ([(b"x-bugalug-caller", ticket.encode())] if ticket else [])
            scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET", "scheme": "http", "path": "/api/who",
                     "raw_path": b"/api/who", "query_string": b"pause=0.1", "root_path": "", "headers": headers,
                     "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 80)}
            out = {"body": b"", "status": None}
            sent = False

            async def receive():
                nonlocal sent
                if not sent:
                    sent = True
                    return {"type": "http.request", "body": b"", "more_body": False}
                await asyncio.sleep(3600)

            async def send(message):
                if message["type"] == "http.response.start":
                    out["status"] = message["status"]
                elif message["type"] == "http.response.body":
                    out["body"] += message.get("body", b"")
            await self.app(scope, receive, send)
            self.assertEqual(out["status"], 200, out["body"])         # (a refused request must fail loudly, not as a KeyError)
            return json.loads(out["body"])

        async def go():
            return await asyncio.gather(*[call(t) for t in ("a", "b", "")])
        a, b, none = asyncio.run(go())
        self.assertEqual((a["thread"], b["thread"], none["thread"]), ({"X-Bugalug-Caller": "a"}, {"X-Bugalug-Caller": "b"}, {}))
        self.assertEqual((a["in_context"], b["in_context"], none["in_context"]), ({"X-Bugalug-Caller": "a"}, {"X-Bugalug-Caller": "b"}, {}))

    def test_threads_and_tasks_get_the_context_set_explicitly(self):
        """Never rely on inheritance defaults (free-threaded builds and Thread(context=...) differ from the default): copy it on purpose."""
        token = caller.set_ticket("t-7")
        try:
            got = {}
            t = threading.Thread(target=caller.run_in_context(lambda: got.update(explicit=caller_headers())))
            t.start()
            t.join()
            self.assertEqual(got["explicit"], {"X-Bugalug-Caller": "t-7"})

            async def task():
                return await asyncio.get_running_loop().create_task(asyncio.to_thread(caller_headers))
            self.assertEqual(asyncio.run(task()), {"X-Bugalug-Caller": "t-7"})

            async def clean():          # a task given an explicit EMPTY context does not see the ticket, whatever the version
                return await asyncio.get_running_loop().create_task(_headers_async(), context=contextvars.Context())
            self.assertEqual(asyncio.run(clean()), {})
        finally:
            caller.reset_ticket(token)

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
            if not getattr(sys.flags, "thread_inherit_context", 0):      # (free-threaded builds inherit it; the default builds do not)
                self.assertEqual(got["plain"], {})
            self.assertEqual(got["copied"], {"X-Bugalug-Caller": "t-9"})
        finally:
            caller.reset_ticket(token)


class User(unittest.TestCase):
    """An app that signs people in tells the host who, so their use is counted as theirs."""

    def test_the_signed_in_person_goes_with_the_ticket_and_only_with_one(self):
        self.assertEqual(caller_headers(user="l_x"), {})                         # (no ticket: the owner; nothing is claimed for them)
        token = caller.set_ticket("t-9")
        try:
            self.assertEqual(caller_headers(), {"X-Bugalug-Caller": "t-9"})
            self.assertEqual(caller_headers(user="l_x"), {"X-Bugalug-Caller": "t-9", "X-Bugalug-User": "l_x"})
            who = caller.set_user("l_y")
            try:
                self.assertEqual(caller_headers()["X-Bugalug-User"], "l_y")
                self.assertEqual(caller_headers(user="l_z")["X-Bugalug-User"], "l_z")
            finally:
                caller.reset_user(who)
            self.assertNotIn("X-Bugalug-User", caller_headers())
        finally:
            caller.reset_ticket(token)


class Can(unittest.TestCase):
    """`access.can()` asks the host for the current caller and never assumes anything is allowed."""

    class Reply:
        def __init__(self, body):
            self.body = body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            self.closed = True

        def read(self, n=-1):
            return self.body

    def test_it_asks_for_the_current_caller_and_returns_the_hosts_answer(self):
        from server.toolkits.app_server import access
        seen = []
        answer = {"level": "anonymous", "access": "public", "can": {r: {"allowed": False, "why": "Sign in to make pictures.", "left": None, "unit": "seconds"}
                                                                       for r in access.RESOURCES}}

        def opener(request, timeout):
            seen.append((request.full_url, request.get_method(), dict(request.header_items())))
            return self.Reply(__import__("json").dumps(answer).encode())
        token = caller.set_ticket("t-3")
        try:
            got = access.can(base="http://127.0.0.1:1/t/abc/", opener=opener)
            self.assertEqual(access.may("media", base="http://127.0.0.1:1/t/abc", opener=opener)["why"], "Sign in to make pictures.")
        finally:
            caller.reset_ticket(token)
        self.assertEqual(got, answer)
        self.assertEqual(seen[0][:2], ("http://127.0.0.1:1/t/abc/host/can", "GET"))
        self.assertEqual(seen[0][2]["X-bugalug-caller"], "t-3")

    def test_when_the_host_cannot_be_asked_nothing_is_allowed(self):
        from server.toolkits.app_server import access

        def down(request, timeout):
            raise OSError("no")
        for got in (access.can(base="", opener=down), access.can(base="http://x", opener=down),
                    access.can(base="http://x", opener=lambda r, timeout: self.Reply(b"not json")),
                    access.can(base="http://x", opener=lambda r, timeout: self.Reply(b'{"can": 3}'))):
            self.assertEqual(set(got["can"]), set(access.RESOURCES))
            self.assertFalse(any(r["allowed"] for r in got["can"].values()))
            self.assertTrue(all(r["why"] for r in got["can"].values()))

    def test_a_resource_the_host_did_not_mention_is_not_allowed(self):
        from server.toolkits.app_server import access
        got = access.can(base="http://x", opener=lambda r, timeout: self.Reply(b'{"can": {"ai": {"allowed": true, "why": "", "left": null, "unit": "credits"}}}'))
        self.assertTrue(got["can"]["ai"]["allowed"])
        self.assertFalse(got["can"]["storage"]["allowed"])


class MaySend(unittest.TestCase):
    """`access.may_send("text"|"email")`: {allowed, why} for greying out the buttons; fails closed."""

    def ask(self, kind, answer):
        from server.toolkits.app_server import access
        return access.may_send(kind, base="http://x", opener=lambda r, timeout: Can.Reply(json.dumps(answer).encode()))

    def test_it_reports_the_hosts_answer_for_each_kind(self):
        from server.toolkits.app_server import access
        can = {r: {"allowed": False, "why": "Not available.", "left": None, "unit": ""} for r in access.RESOURCES}
        can["text"] = {"allowed": False, "why": "Sign in to send texts.", "left": None, "unit": "messages"}
        can["email"] = {"allowed": True, "why": "", "left": 3, "unit": "messages"}
        answer = {"level": "user", "access": "public", "can": can}
        self.assertEqual(self.ask("text", answer), {"allowed": False, "why": "Sign in to send texts."})
        self.assertEqual(self.ask("email", answer), {"allowed": True, "why": ""})

    def test_it_fails_closed(self):
        from server.toolkits.app_server import access

        def down(request, timeout):
            raise OSError("no")
        for kind in ("text", "email"):
            got = access.may_send(kind, base="http://x", opener=down)
            self.assertFalse(got["allowed"])
            self.assertTrue(got["why"])
            self.assertFalse(access.may_send(kind, base="")["allowed"])
        self.assertFalse(access.may_send("fax", base="http://x", opener=down)["allowed"])
        self.assertTrue(access.may_send("fax")["why"])
        # a host that says allowed in any way but true, or gives no reason, is still not allowed and still explains itself
        got = self.ask("text", {"can": {"text": {"allowed": "yes"}}})
        self.assertEqual(got, {"allowed": False, "why": "Not available."})
