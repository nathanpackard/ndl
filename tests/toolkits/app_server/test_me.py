"""`me.usage()` and `me.keeps()` ask the host for the current caller's own numbers, and the router passes them through typed."""
import io
import json
import unittest
import urllib.error

from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.toolkits.app_server import caller, me
from server.toolkits.app_server.me_router import me_router

USAGE = {"level": "member", "plan": None, "resources": [{"resource": "email", "label": "Emails", "unit": "count", "limit": 50, "per": "month", "used": 3, "left": 47,
                                                                                                                                  "period": "this month", "resets_at": 1769904000.0, "reset": "resets 1 February", "no_reset": False, "words": "this month, resets 1 February",
                                                                                                                                  "line": "Emails: 47 of 50 left this month, resets 1 February."}]}
KEEPS = {"rows": [{"key": "folder:docs", "label": "docs", "kind": "folder", "items": 2, "bytes": 1024, "complete": True, "note": ""}], "more": 0}


class Reply:
    def __init__(self, body):
        self.body = json.dumps(body).encode() if not isinstance(body, bytes) else body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass

    def read(self, n=-1):
        return self.body


class Client(unittest.TestCase):
    def test_it_posts_an_empty_body_with_the_callers_ticket_and_no_person_field(self):
        seen = []

        def opener(request, timeout):
            seen.append((request.full_url, request.get_method(), request.data, dict(request.header_items())))
            return Reply(USAGE if request.full_url.endswith("usage") else KEEPS)
        token = caller.set_ticket("t-9")
        try:
            self.assertEqual(me.usage(base="http://127.0.0.1:1/t/abc/", opener=opener), USAGE)
            self.assertEqual(me.keeps(base="http://127.0.0.1:1/t/abc", opener=opener), KEEPS)
        finally:
            caller.reset_ticket(token)
        self.assertEqual([s[:3] for s in seen], [("http://127.0.0.1:1/t/abc/host/me/usage", "POST", b"{}"), ("http://127.0.0.1:1/t/abc/host/me/keeps", "POST", b"{}")])
        self.assertEqual(seen[0][3]["X-bugalug-caller"], "t-9")

    def test_a_refusal_keeps_its_words_and_an_unreachable_host_says_so(self):
        def refused(request, timeout):
            raise urllib.error.HTTPError(request.full_url, 403, "no", {}, io.BytesIO(json.dumps({"error": {"type": "gateway", "message": "Sign in to see what you have used."}}).encode()))

        def down(request, timeout):
            raise OSError("no")
        with self.assertRaises(me.Unavailable) as e:
            me.usage(base="http://x", opener=refused)
        self.assertEqual((e.exception.status, e.exception.message), (403, "Sign in to see what you have used."))
        for call, opener in ((me.usage, down), (me.keeps, lambda r, timeout: Reply(b"not json")), (me.keeps, lambda r, timeout: Reply({"rows": 3}))):
            with self.assertRaises(me.Unavailable) as e:
                call(base="http://x", opener=opener)
            self.assertEqual(e.exception.status, 503)
        with self.assertRaises(me.Unavailable):
            me.usage(base="")


class Router(unittest.TestCase):
    def setUp(self):
        self.app = FastAPI()
        self.app.include_router(me_router())
        self.real = (me.usage, me.keeps)
        self.addCleanup(lambda: (setattr(me, "usage", self.real[0]), setattr(me, "keeps", self.real[1])))

    def test_the_hosts_answers_pass_through_typed(self):
        me.usage, me.keeps = (lambda: USAGE), (lambda: KEEPS)
        c = TestClient(self.app)
        self.assertEqual(c.get("/api/me/usage").json(), USAGE | {"plan": None})
        self.assertEqual(c.get("/api/me/keeps").json(), KEEPS)

    def test_a_refusal_is_the_hosts_refusal(self):
        def no():
            raise me.Unavailable("Sign in to see what you have used.", 403)
        me.usage = no
        r = TestClient(self.app).get("/api/me/usage")
        self.assertEqual((r.status_code, r.json()["detail"]), (403, "Sign in to see what you have used."))

    def test_an_answer_that_is_not_the_shape_is_a_503_not_a_guess(self):
        me.keeps = lambda: {"rows": [{"key": 1}], "more": 0}
        self.assertEqual(TestClient(self.app).get("/api/me/keeps").status_code, 503)

    def test_the_openapi_names_both_routes(self):
        self.assertEqual({p for p in self.app.openapi()["paths"]}, {"/api/me/usage", "/api/me/keeps"})


if __name__ == "__main__":
    unittest.main()
