"""The caller ticket goes to the gateway on every call the contexts toolkit makes to it, and nowhere else."""
import http.server
import json
import threading
import unittest

from server.toolkits.app_server import caller
from server.toolkits.contexts import folder_client, host_client

REPLY = {"path": "/p", "title": "T", "entries": [], "contexts": []}

class Gateway:
    """A stand-in gateway that notes the ticket header of each call it gets."""

    def __init__(self, test):
        self.seen = []
        seen = self.seen

        class H(http.server.BaseHTTPRequestHandler):
            def answer(self):
                if self.command == "POST":
                    self.rfile.read(int(self.headers.get("Content-Length") or 0))
                seen.append((self.path, self.headers.get("X-Bugalug-Caller")))
                out = json.dumps(REPLY).encode()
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


class Ticket(unittest.TestCase):
    def test_host_and_folder_calls_carry_the_ticket(self):
        gw = Gateway(self)
        token = caller.set_ticket("t-7")
        try:
            host_client._ask("version", {"name": "x"}, gw.base, 5, "a version")
            host_client.host_list(gw.base)
            folder_client._post(gw.base, "list", {"folder": "f"})
            status, headers, chunks = folder_client.Folder("f", "a.txt").stream(base=gw.base)
            b"".join(chunks)
        finally:
            caller.reset_ticket(token)
        self.assertEqual(len(gw.seen), 4)
        self.assertEqual({t for _, t in gw.seen}, {"t-7"})

    def test_no_ticket_sends_no_header(self):
        gw = Gateway(self)
        host_client._ask("version", {"name": "x"}, gw.base, 5, "a version")
        folder_client._post(gw.base, "list", {"folder": "f"})
        self.assertEqual({t for _, t in gw.seen}, {None})
