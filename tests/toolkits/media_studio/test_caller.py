"""The caller ticket goes to the gateway on every call the media-studio toolkit makes to it."""
import http.server
import json
import threading
import unittest

from server.toolkits.app_server import caller
from server.toolkits.media_studio.gateway_media import GatewayMedia

REPLY = {"models": [], "id": "j"}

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
    def test_calls_carry_the_ticket(self):
        gw = Gateway(self)
        token = caller.set_ticket("t-5")
        try:
            GatewayMedia(gw.base)._open("GET", "/models").close()
            GatewayMedia(gw.base)._open("POST", "/jobs", b"{}", {"Content-Type": "application/json"}).close()
        finally:
            caller.reset_ticket(token)
        self.assertEqual({t for _, t in gw.seen}, {"t-5"})
        self.assertEqual(len(gw.seen), 2)

    def test_no_ticket_sends_no_header(self):
        gw = Gateway(self)
        GatewayMedia(gw.base)._open("GET", "/models").close()
        self.assertEqual(gw.seen[0][1], None)
