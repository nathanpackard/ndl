"""Making an image from words: what ndl offers of the media-studio toolkit, with a pretend host (no model runs)."""
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from server.app import make_app
from server.toolkits.app_server import limits

ROOT = Path(__file__).resolve().parents[1]
MODELS = [
    {"model": "pics", "kinds": ["image", "image-edit"], "prompt_needed": True, "prompt_max": 200, "limits": {"width": [64, 1024]}, "lists": [],
     "inputs": {"image": 1}, "terms": ""},
    {"model": "movies", "kinds": ["video"], "prompt_needed": True, "prompt_max": 200, "limits": {}, "lists": [], "inputs": {}, "terms": ""},
]
JOB = {"id": "a" * 32, "state": "queued", "progress": 0, "message": "", "kind": "image", "model": "pics", "made": 1.0, "seconds": 0, "has_result": False}


class Host:
    def __init__(self, models=MODELS):
        self.listed, self.asked = models, []

    def models(self):
        return self.listed

    def files(self):
        return {"artifacts": [], "used": 0, "most": 1000}

    def submit(self, request):
        self.asked.append(request)
        return {**JOB, "kind": request["kind"], "model": request["model"]}

    def upload(self, data, content_type):
        self.asked.append(("upload", len(data), content_type))
        return {"id": "u" * 32, "type": "image", "bytes": len(data)}


class Media(unittest.TestCase):
    def client(self, host):
        answers = json.loads((ROOT / "bugalug.json").read_text())["toolkits"]["media-studio"]["answers"]
        patch = mock.patch.object(limits, "answers", return_value=answers)
        patch.start()
        self.addCleanup(patch.stop)
        return TestClient(make_app(media=host))

    def test_the_app_declares_pictures_video_depth_a_real_3d_model_but_no_voices(self):
        answers = json.loads((ROOT / "bugalug.json").read_text())["toolkits"]["media-studio"]["answers"]
        kinds = answers["kinds"]
        self.assertEqual(kinds[:5], ["pictures", "changes to a picture", "video", "putting clips together", "depth and 3D from a picture"])
        self.assertLessEqual(set(kinds[5:]), {"a real 3D model from a picture"})      # (the creator may allow the real 3D model, or not)
        self.assertIs(answers["voices"], False)

    def test_the_models_for_the_declared_kinds_are_offered(self):
        client = self.client(Host())
        got = client.get("/api/media").json()
        self.assertEqual([m["model"] for m in got["models"]], ["pics", "movies"])
        self.assertEqual(got["models"][0]["kinds"], ["image", "image-edit"])

    def test_no_models_on_the_computer_says_so_with_an_empty_list(self):
        self.assertEqual(self.client(Host([])).get("/api/media").json()["models"], [])

    def test_without_a_media_service_the_page_is_told_plainly(self):
        # no host given means the real one, which finds its service through BUGALUG_AI_URL: take that away
        # (the machine running the tests may have one, with real models)
        env = mock.patch.dict("os.environ")
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("BUGALUG_AI_URL", None)
        client = self.client(None)
        self.assertEqual(client.get("/api/media").json()["models"], [])
        reply = client.post("/api/media/jobs", json={"kind": "image", "model": "pics", "prompt": "a cat"})
        self.assertEqual(reply.status_code, 503)

    def test_an_image_job_is_passed_to_the_host_and_a_kind_not_declared_is_refused(self):
        host = Host()
        client = self.client(host)
        reply = client.post("/api/media/jobs", json={"kind": "image", "model": "pics", "prompt": "a cat"})
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(host.asked[-1]["prompt"], "a cat")
        self.assertEqual(client.post("/api/media/jobs", json={"kind": "speech", "model": "voices", "prompt": "x"}).status_code, 403)

    def test_a_picture_to_edit_is_brought_in_through_the_toolkit(self):
        host = Host()
        reply = self.client(host).post("/api/media/files", content=b"\x89PNG", headers={"content-type": "image/png"})
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(host.asked[-1], ("upload", 4, "image/png"))


class WhoMayMakePictures(unittest.TestCase):
    """The app asks the host (`access.may("media")`) whether this person may make pictures, and says why not in the host's words."""

    def ask(self, entry):
        with mock.patch("server.app.access.can", return_value={"can": {"media": entry}}):
            return TestClient(make_app(media=Host())).get("/api/media-access").json()

    def test_allowed(self):
        self.assertEqual(self.ask({"allowed": True, "why": ""}), {"allowed": True, "why": ""})

    def test_a_visitor_is_told_why_not(self):
        self.assertEqual(self.ask({"allowed": False, "why": "Sign in to make pictures."}), {"allowed": False, "why": "Sign in to make pictures."})

    def test_a_host_that_cannot_be_asked_means_no(self):
        got = TestClient(make_app(media=Host())).get("/api/media-access").json()   # (no gateway here: access reports everything closed)
        self.assertFalse(got["allowed"])
        self.assertTrue(got["why"])
