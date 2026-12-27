"""media-studio toolkit: contract tests, run in every app that uses it (against the app's own copy)."""
import http.server
import json
import os
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.toolkits.app_server import limits
from server.toolkits.media_studio import router
from server.toolkits.media_studio.gateway_media import Cancelled, Failed, GatewayMedia, Refused, Unavailable

MODELS = [
    {"model": "pics", "kinds": ["image"], "prompt_needed": True, "prompt_max": 200, "limits": {"width": [64, 1024]}, "lists": [], "inputs": {}, "terms": ""},
    {"model": "movies", "kinds": ["video", "animate"], "prompt_needed": True, "prompt_max": 200, "limits": {"seconds": [1, 10]}, "lists": [],
     "inputs": {}, "terms": ""},
    {"model": "mix", "kinds": ["assemble"], "prompt_needed": False, "prompt_max": 200, "limits": {"volume": [0, 4]}, "lists": ["volume"],
     "inputs": {"video": 1, "audio": [1, 8]}, "terms": ""},
    {"model": "words", "kinds": ["transcribe"], "prompt_needed": False, "prompt_max": 200, "limits": {"format": ["text", "subtitles"]}, "lists": [],
     "inputs": {"audio|video": 1}, "terms": ""},
    {"model": "clone", "kinds": ["speech"], "prompt_needed": True, "prompt_max": 200, "limits": {"seed": [0, 100]}, "lists": [],
     "inputs": {"audio": 1}, "terms": "Only with the person's permission."},
    {"model": "narrator", "kinds": ["speech"], "prompt_needed": True, "prompt_max": 200, "limits": {"voice": ["a", "b"]}, "lists": [], "inputs": {}, "terms": ""},
    {"model": "model3d", "kinds": ["image-3d"], "prompt_needed": False, "prompt_max": 200, "limits": {"voxels": [32, 512]}, "lists": [], "inputs": {"image": 1}, "terms": ""},
]
JOB = {"id": "a" * 32, "state": "queued", "progress": 0, "message": "", "kind": "image", "model": "pics", "made": 1.0, "seconds": 0, "has_result": False}


class Host:
    """A pretend host: records what it was asked."""

    def __init__(self):
        self.asked, self.error = [], None
        self.items = [{"id": "u" * 32, "kind": "image", "bytes": 5, "source": "upload", "made": 1.0},
                      {"id": "j" * 32, "kind": "video", "bytes": 9, "source": "job", "made": 2.0}]

    def _do(self, what, *args):
        self.asked.append((what, *args))
        if self.error:
            raise self.error

    def models(self):
        return MODELS

    def files(self):
        self._do("files")
        return {"artifacts": self.items, "used": 14, "most": 1000}

    def submit(self, request):
        self._do("submit", request)
        return {**JOB, "kind": request["kind"], "model": request["model"]}

    def jobs(self):
        self._do("jobs")
        return [JOB]

    def job(self, job_id):
        self._do("job", job_id)
        return JOB

    def cancel(self, job_id):
        self._do("cancel", job_id)
        return {**JOB, "state": "cancelled"}

    def upload(self, data, content_type):
        self._do("upload", data, content_type)
        return {"id": "n" * 32, "type": "image", "bytes": len(data)}

    def delete(self, file_id):
        self._do("delete", file_id)
        return {"deleted": file_id}

    def voices(self):
        self._do("voices")
        return {"voices": [{"id": "v" * 32, "name": "Ada", "seconds": 8.0, "made": 3.0}], "most": 20}

    def make_voice(self, name, source, agreed):
        self._do("make_voice", name, source, agreed)
        return {"id": "w" * 32, "name": name, "seconds": 8.0, "made": 4.0}

    def delete_voice(self, voice_id):
        self._do("delete_voice", voice_id)
        return {"deleted": voice_id}

    def open_file(self, file_id, byte_range="", part=None):
        self._do("open", file_id, byte_range, part)
        if byte_range:
            return 206, {"content-type": "video/mp4", "content-range": "bytes 0-3/10", "content-length": "4"}, iter([b"abcd"])
        return 200, {"content-type": "video/mp4", "content-length": "10"}, iter([b"abcde", b"fghij"])


class Studio(unittest.TestCase):
    def client(self, host=None, **answers):
        patch = mock.patch.object(limits, "answers", return_value=answers)
        patch.start()
        self.addCleanup(patch.stop)
        self.host = host or Host()
        app = FastAPI()
        app.include_router(router(engine=self.host))
        return TestClient(app)

    def test_with_nothing_answered_everything_is_offered_and_allowed(self):
        got = self.client().get("/api/media").json()
        self.assertEqual([m["model"] for m in got["models"]], ["pics", "movies", "mix", "words", "narrator", "model3d"])         # (not the one that copies a voice)
        self.assertEqual(got["can"], ["delete", "stop", "upload"])
        self.assertEqual((got["used"], got["most"]), (14, 1000))

    def test_no_media_service_offers_nothing_and_says_so_plainly(self):
        app = FastAPI()
        app.include_router(router())
        c = TestClient(app)
        self.assertEqual(c.get("/api/media").json(), {"models": [], "can": [], "used": 0, "most": 0})
        r = c.post("/api/media/jobs", json={"kind": "image", "model": "pics", "prompt": "x"})
        self.assertEqual((r.status_code, r.json()["detail"]), (503, "There is no media service here."))

    def test_the_kinds_the_creator_left_out_are_neither_offered_nor_accepted(self):
        c = self.client(kinds=["pictures"])
        self.assertEqual([m["model"] for m in c.get("/api/media").json()["models"]], ["pics"])
        r = c.post("/api/media/jobs", json={"kind": "video", "model": "movies", "prompt": "x"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual([a for a in self.host.asked if a[0] == "submit"], [])                 # (it never reached the host)
        self.assertEqual(c.post("/api/media/jobs", json={"kind": "image", "model": "pics", "prompt": "x"}).status_code, 200)

    def test_a_model_is_offered_only_for_the_kinds_left_open(self):
        got = self.client(kinds=["pictures", "video"]).get("/api/media").json()["models"]
        self.assertEqual({m["model"]: m["kinds"] for m in got}, {"pics": ["image"], "movies": ["video", "animate"]})
        self.assertEqual([m["model"] for m in self.client(kinds=["words from speech"]).get("/api/media").json()["models"]], ["words"])
        self.assertEqual([m["model"] for m in self.client(kinds=["sound"], voices=True).get("/api/media").json()["models"]], ["clone", "narrator"])
        self.assertEqual([m["model"] for m in self.client(kinds=["video"]).get("/api/media").json()["models"]], ["movies"])

    def test_a_real_3d_model_is_offered_only_when_its_own_answer_is_ticked(self):
        for kinds in (["pictures"], ["depth and 3D from a picture"], ["pictures", "video", "sound"]):
            self.assertNotIn("model3d", [m["model"] for m in self.client(kinds=kinds).get("/api/media").json()["models"]])
        self.assertEqual([m["model"] for m in self.client(kinds=["a real 3D model from a picture"]).get("/api/media").json()["models"]], ["model3d"])
        body = {"kind": "image-3d", "model": "model3d", "inputs": ["u" * 32]}
        self.assertEqual(self.client(kinds=["depth and 3D from a picture"]).post("/api/media/jobs", json=body).status_code, 403)
        self.assertEqual(self.client(kinds=["a real 3D model from a picture"]).post("/api/media/jobs", json=body).status_code, 200)

    def test_what_people_may_do_is_enforced_here_and_left_out_of_the_overview(self):
        c = self.client(user_can=["stop a job"])
        self.assertEqual(c.get("/api/media").json()["can"], ["stop"])
        self.assertEqual(c.post("/api/media/files", content=b"\x89PNG", headers={"content-type": "image/png"}).status_code, 403)
        self.assertEqual(c.post(f"/api/media/files/{'j' * 32}/delete").status_code, 403)
        self.assertEqual(c.post(f"/api/media/jobs/{'a' * 32}/cancel").status_code, 200)
        self.assertEqual([a for a in self.host.asked if a[0] in ("upload", "delete")], [])
        c = self.client(user_can=[])
        self.assertEqual(c.post(f"/api/media/jobs/{'a' * 32}/cancel").status_code, 403)
        self.assertEqual(c.get("/api/media").json()["can"], [])

    def test_a_job_made_from_a_file_people_brought_in_needs_that_to_be_allowed(self):
        body = {"kind": "image-edit", "model": "edit", "prompt": "x", "inputs": ["u" * 32]}
        self.assertEqual(self.client(kinds=["changes to a picture"], user_can=["stop a job"]).post("/api/media/jobs", json=body).status_code, 403)
        c = self.client(kinds=["changes to a picture"])
        self.assertEqual(c.post("/api/media/jobs", json=body).status_code, 200)
        self.assertEqual(c.post("/api/media/jobs", json={**body, "inputs": ["j" * 32]}).status_code, 200)

    def test_the_hosts_plain_words_reach_the_page_and_a_missing_service_is_a_503(self):
        host = Host()
        c = self.client(host)
        host.error = Refused("pics takes no inputs, not 1.")
        r = c.post("/api/media/jobs", json={"kind": "image", "model": "pics", "prompt": "x"})
        self.assertEqual((r.status_code, r.json()["detail"]), (400, "pics takes no inputs, not 1."))
        host.error = Unavailable("The media service couldn't be reached.")
        self.assertEqual(c.get("/api/media/jobs").status_code, 503)

    def test_a_request_is_passed_on_as_it_is_and_never_widened(self):
        c = self.client()
        c.post("/api/media/jobs", json={"kind": "assemble", "model": "mix", "settings": {"volume": [1, 0.5]}, "inputs": ["j" * 32, "u" * 32]})
        sent = [a for a in self.host.asked if a[0] == "submit"][0][1]
        self.assertEqual(sent, {"kind": "assemble", "model": "mix", "prompt": "", "settings": {"volume": [1.0, 0.5]}, "inputs": ["j" * 32, "u" * 32]})
        for bad in ({"kind": "image", "model": "pics", "prompt": "x" * 4001}, {"kind": "image", "model": "pics", "settings": {"a": {"b": 1}}},
                    {"kind": "image", "model": "pics", "inputs": ["x"] * 21}):
            self.assertEqual(c.post("/api/media/jobs", json=bad).status_code, 422)

    def test_a_file_streams_whole_or_by_range_with_the_hosts_headers(self):
        c = self.client()
        r = c.get(f"/api/media/files/{'j' * 32}")
        self.assertEqual((r.status_code, r.content, r.headers["content-type"]), (200, b"abcdefghij", "video/mp4"))
        r = c.get(f"/api/media/files/{'j' * 32}", headers={"Range": "bytes=0-3"})
        self.assertEqual((r.status_code, r.content, r.headers["content-range"]), (206, b"abcd", "bytes 0-3/10"))
        self.assertIn(("open", "j" * 32, "bytes=0-3", None), self.host.asked)

    def test_a_finished_piece_of_a_job_is_given_while_the_job_runs_and_a_job_shows_how_many_there_are(self):
        c = self.client()
        r = c.get(f"/api/media/jobs/{'j' * 32}/parts/2")
        self.assertEqual((r.status_code, r.content), (200, b"abcdefghij"))
        self.assertIn(("open", "j" * 32, "", 2), self.host.asked)
        self.assertEqual(c.get(f"/api/media/jobs/{'j' * 32}/parts/x").status_code, 422)

    def test_an_upload_is_passed_on_and_a_huge_one_is_refused_here(self):
        c = self.client()
        r = c.post("/api/media/files", content=b"\x89PNG....", headers={"content-type": "image/png"})
        self.assertEqual((r.status_code, r.json()["kind"], r.json()["bytes"]), (200, "image", 8))
        self.assertEqual(c.post("/api/media/files", content=bytes(8 * 1024 * 1024 + 1), headers={"content-type": "image/png"}).status_code, 413)

    def test_files_list_and_delete(self):
        c = self.client()
        got = c.get("/api/media/files").json()
        self.assertEqual(([f["id"][0] for f in got["files"]], got["used"]), (["u", "j"], 14))
        self.assertEqual(c.post(f"/api/media/files/{'j' * 32}/delete").json(), {"deleted": "j" * 32})


class Copying(Studio):
    """Copying a voice from a recording: off unless the creator turned it on, and then only with the person's agreement."""

    def test_it_is_off_unless_the_creator_turned_it_on(self):
        c = self.client()
        self.assertNotIn("voices", c.get("/api/media").json()["can"])
        self.assertEqual(c.get("/api/media/voices").status_code, 403)
        self.assertEqual(c.post("/api/media/voices", json={"name": "Ada", "source": "u" * 32, "agreed": True}).status_code, 403)
        self.assertEqual(c.post(f"/api/media/voices/{'v' * 32}/delete").status_code, 403)
        r = c.post("/api/media/jobs", json={"kind": "speech", "model": "clone", "prompt": "Hi.", "inputs": ["v" * 32]})
        self.assertEqual((r.status_code, r.json()["detail"]), (403, "People aren't allowed to copy a voice here."))
        self.assertEqual(self.client(voices=False).get("/api/media/voices").status_code, 403)
        self.assertEqual([a for a in self.host.asked if a[0] in ("voices", "make_voice", "delete_voice", "submit")], [])
        self.assertEqual(c.post("/api/media/jobs", json={"kind": "speech", "model": "narrator", "prompt": "Hi."}).status_code, 200)     # (other speech is fine)

    def test_when_on_voices_are_made_listed_used_and_deleted_and_the_agreement_goes_to_the_host(self):
        c = self.client(voices=True)
        self.assertIn("voices", c.get("/api/media").json()["can"])
        self.assertIn("clone", [m["model"] for m in c.get("/api/media").json()["models"]])
        self.assertEqual([v["name"] for v in c.get("/api/media/voices").json()["voices"]], ["Ada"])
        made = c.post("/api/media/voices", json={"name": "Bea", "source": "u" * 32, "agreed": True}).json()
        self.assertEqual((made["name"], ("make_voice", "Bea", "u" * 32, True) in self.host.asked), ("Bea", True))
        self.assertEqual(c.post("/api/media/jobs", json={"kind": "speech", "model": "clone", "prompt": "Hi.", "inputs": ["v" * 32]}).status_code, 200)
        self.assertEqual(c.post(f"/api/media/voices/{'v' * 32}/delete").json(), {"deleted": "v" * 32})

    def test_a_request_without_the_agreement_is_not_even_taken_and_the_hosts_no_is_said(self):
        c = self.client(voices=True)
        self.assertEqual(c.post("/api/media/voices", json={"name": "Bea", "source": "u" * 32}).status_code, 422)
        self.host.error = Refused("A voice is copied from 6 to 60 seconds of speech; this is 3.")
        r = c.post("/api/media/voices", json={"name": "Bea", "source": "u" * 32, "agreed": True})
        self.assertEqual((r.status_code, r.json()["detail"]), (400, "A voice is copied from 6 to 60 seconds of speech; this is 3."))


class ThroughTheGateway(unittest.TestCase):
    def serve(self):
        seen = self.seen = []

        class H(http.server.BaseHTTPRequestHandler):
            def reply(self, code, body, kind="application/json", extra=None):
                out = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(out)))
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(out)

            def do_GET(self):
                seen.append((self.path, self.headers.get("Range")))
                if "/nothing/" in self.path:
                    return self.reply(404, {"error": "Not found."})
                if self.path.endswith("/models"):
                    return self.reply(200, {"models": MODELS})
                if "/artifacts/" in self.path or "/parts/" in self.path:
                    if self.headers.get("Range") == "bytes=99-":
                        return self.reply(416, {"error": "That range isn't understood."})
                    return self.reply(200, b"0123456789", "video/mp4", {"Accept-Ranges": "bytes"})
                if self.path.endswith("/jobs/missing"):
                    return self.reply(400, {"error": "There's no such job."})
                self.reply(404, {"error": "Not found."})

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                seen.append((self.path, self.headers.get("Content-Type"), body))
                if self.path.endswith("/inputs"):
                    return self.reply(200, {"id": "n" * 32, "type": "image", "bytes": len(body)})
                self.reply(200, JOB)

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_port}/t/TOKEN"

    def test_jobs_files_and_uploads_go_to_the_hosts_media_route(self):
        media = GatewayMedia(self.serve())
        self.assertEqual([m["model"] for m in media.models()], ["pics", "movies", "mix", "words", "clone", "narrator", "model3d"])
        self.assertEqual(media.submit({"kind": "image", "model": "pics", "prompt": "x"})["state"], "queued")
        self.assertEqual(media.upload(b"\x89PNG", "image/png")["bytes"], 4)
        self.assertEqual(self.seen[1][0], "/t/TOKEN/media/jobs")
        self.assertEqual(json.loads(self.seen[1][2])["prompt"], "x")
        self.assertEqual(self.seen[2][:2], ("/t/TOKEN/media/inputs", "image/png"))

    def test_files_in_the_granted_folder_go_in_and_out_by_the_host_not_through_this_program(self):
        class Where:
            def __init__(self, folder, path):
                self.folder, self.path = folder, path
        calls = []

        class Stub(GatewayMedia):
            def __init__(self):
                self.last = None

            def _json(self, method, path, body=None):
                calls.append((method, path, body))
                return {"id": "i" * 32}

            def submit(self, request):
                calls.append(("submit", request["inputs"]))
                return {"id": "j" * 32, "state": "done", "has_result": True}

            def open_file(self, *a, **k):
                raise AssertionError("a finished film must not be downloaded")

            def delete(self, file_id):
                calls.append(("delete", file_id))
        out = Where("films", "grimes/shot-01/video.mp4")
        got = Stub().make({"kind": "video", "model": "movies", "prompt": "x"}, [Where("films", "grimes/shot-01/still.png")], to=out)
        self.assertIs(got, out)
        self.assertEqual(calls[0], ("POST", "/inputs/folder", {"folder": "films", "path": "grimes/shot-01/still.png"}))
        self.assertEqual(calls[1], ("submit", ["i" * 32]))
        self.assertEqual(calls[2], ("POST", f"/jobs/{'j' * 32}/put", {"folder": "films", "path": "grimes/shot-01/video.mp4"}))
        self.assertEqual(sorted(c[1] for c in calls if c[0] == "delete"), sorted(["i" * 32, "j" * 32]))      # (what was held for it is let go)

    def test_a_piece_of_a_job_is_asked_for_by_its_number(self):
        media = GatewayMedia(self.serve())
        status, _, chunks = media.open_file("j" * 32, part=3)
        self.assertEqual((status, b"".join(chunks)), (200, b"0123456789"))
        self.assertTrue(self.seen[-1][0].endswith(f"/jobs/{'j' * 32}/parts/3") or "/artifacts/" in self.seen[-1][0])

    def test_a_file_is_read_in_pieces_and_a_range_is_passed_on(self):
        media = GatewayMedia(self.serve())
        status, headers, chunks = media.open_file("j" * 32, "bytes=0-9")
        self.assertEqual((status, b"".join(chunks), headers["Content-Type"]), (200, b"0123456789", "video/mp4"))
        self.assertEqual(self.seen[-1][1], "bytes=0-9")
        with self.assertRaisesRegex(Refused, "That part of the file isn't there"):
            media.open_file("j" * 32, "bytes=99-")

    def test_the_hosts_words_are_kept_and_nothing_is_added_to_them(self):
        media = GatewayMedia(self.serve())
        with self.assertRaisesRegex(Refused, "^There's no such job.$"):
            media.job("missing")

    def test_no_gateway_means_no_models_and_every_call_says_so(self):
        with mock.patch.dict(os.environ, {"BUGALUG_AI_URL": ""}):
            media = GatewayMedia()
        self.assertEqual(media.models(), [])
        with self.assertRaises(Unavailable):
            media.jobs()

    def test_a_host_without_media_is_not_an_error_for_the_page(self):
        media = GatewayMedia(self.serve() + "/nothing")        # (the host answers 404: no media service)
        self.assertEqual(media.models(), [])
        with self.assertRaises(Unavailable):
            media.files()


class MakingAndWaiting(unittest.TestCase):
    """GatewayMedia.make against a pretend host that queues, runs, finishes (or fails) and keeps files until they are deleted."""

    def host(self, ending="done"):
        seen, state = [], {"polls": 0, "files": {}}

        class H(http.server.BaseHTTPRequestHandler):
            def reply(self, status, body, kind="application/json"):
                data = body if isinstance(body, bytes) else json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                seen.append(("POST", self.path.split("/media")[1], body))
                if self.path.endswith("/inputs"):
                    state["files"][f"in{len(state['files'])}"] = body
                    return self.reply(200, {"id": f"in{len(state['files']) - 1}", "type": "image", "bytes": len(body)})
                if self.path.endswith("/jobs"):
                    return self.reply(200, {"id": "J", "state": "queued", "progress": 0, "message": "Waiting for the graphics card."})
                if self.path.endswith("/delete"):
                    state["files"].pop(self.path.split("/")[-2], None)
                    return self.reply(200, {})
                if self.path.endswith("/cancel"):
                    state["cancelled"] = True
                    return self.reply(200, {})

            def do_GET(self):
                seen.append(("GET", self.path.split("/media")[1], b""))
                if self.path.endswith("/jobs/J"):
                    state["polls"] += 1
                    if state["polls"] < 3:
                        return self.reply(200, {"id": "J", "state": "running", "progress": state["polls"] / 4, "message": "Making it"})
                    if ending == "failed":
                        return self.reply(200, {"id": "J", "state": "failed", "progress": 0.5, "message": "ComfyUI didn't start.", "has_result": False})
                    return self.reply(200, {"id": "J", "state": "done", "progress": 1, "message": "", "has_result": True})
                if self.path.endswith("/artifacts/J"):
                    return self.reply(200, b"RESULT" * 400000, "video/mp4")
                self.reply(404, {"error": "Not found."})

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return GatewayMedia(f"http://127.0.0.1:{srv.server_port}/t/TOKEN"), seen, state

    def test_it_sends_the_inputs_waits_tells_progress_and_writes_the_file_whole(self):
        media, seen, state = self.host()
        told, d = [], Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        (d / "ref.png").write_bytes(b"\x89PNGone")
        out = media.make({"kind": "image-edit", "model": "m", "prompt": "p", "settings": {}}, [d / "ref.png", b"\x89PNGtwo", "already-there"], to=d / "made.mp4",
                         progress=lambda f, m: told.append((f, m)), poll=0.01)
        self.assertEqual((out, out.stat().st_size, [x.name for x in d.iterdir() if x.name.endswith(".part")]), (d / "made.mp4", 2400000, []))
        job = json.loads(next(b for m, p, b in seen if p == "/jobs"))
        self.assertEqual((job["inputs"], job["prompt"]), (["in0", "in1", "already-there"], "p"))
        self.assertEqual([m for f, m in told][:2], ["Waiting for the graphics card.", "Making it"])        # (why it waits, then how it goes)
        self.assertEqual(state["files"], {})                                                                   # (what was sent and what was made are gone from the host)

    def test_without_a_file_it_returns_the_bytes_and_keep_leaves_the_result_for_the_next_step(self):
        media, seen, state = self.host()
        data = media.make({"kind": "image", "model": "m", "prompt": "p", "settings": {}}, poll=0.01, keep=True)
        self.assertEqual((len(data), media.last), (2400000, "J"))
        self.assertNotIn(("POST", "/artifacts/J/delete", b"{}"), seen)

    def test_without_fetch_nothing_is_downloaded_and_the_id_is_returned_for_the_next_job(self):
        media, seen, state = self.host()
        got = media.make({"kind": "video", "model": "m", "prompt": "p", "settings": {}}, [b"\x89PNG"], poll=0.01, fetch=False)
        self.assertEqual((got, media.last), ("J", "J"))
        self.assertFalse([p for m, p, b in seen if p.startswith("/artifacts/J") and not p.endswith("/delete")])      # (the result was not read)
        self.assertNotIn(("POST", "/artifacts/J/delete", b"{}"), seen)
        self.assertEqual(state["files"], {})                                                                       # (what was sent in is gone)

    def test_a_job_that_fails_says_why_in_the_hosts_words_and_cleans_up(self):
        media, seen, state = self.host("failed")
        with self.assertRaisesRegex(Failed, "^ComfyUI didn't start.$"):
            media.make({"kind": "image", "model": "m", "prompt": "p", "settings": {}}, [b"\x89PNG"], poll=0.01)
        self.assertEqual(state["files"], {})
        self.assertIsNone(media.last)

    def test_stopping_cancels_the_job_on_the_host(self):
        media, seen, state = self.host()
        with self.assertRaises(Cancelled):
            media.make({"kind": "image", "model": "m", "prompt": "p", "settings": {}}, poll=0.01, cancelled=lambda: True)
        self.assertTrue(state.get("cancelled"))

    def test_no_media_service_is_said_plainly(self):
        with self.assertRaises(Unavailable):
            GatewayMedia("").make({"kind": "image", "model": "m", "prompt": "p", "settings": {}})
