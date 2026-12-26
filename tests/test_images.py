"""Several open images: the list, the current one, closing, a second image chosen by id, and what is gone."""
import io
import unittest

import numpy as np
from fastapi.testclient import TestClient

from server import engine, sandbox
from server.app import make_app
from tests import current_data
from server.workspace import MOST_IMAGES


def npy(a):
    out = io.BytesIO()
    np.save(out, a)
    return out.getvalue()


class Images(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(make_app())

    def listing(self):
        return self.client.get("/api/images").json()

    def sphere(self, size=16):
        reply = self.client.post("/api/volume/step", json={"op": "sphere", "size": size, "noise": 0})
        self.assertEqual(reply.status_code, 200, reply.text)
        return reply.json()

    def ids(self):
        return [i["id"] for i in self.listing()["images"]]

    def test_it_starts_with_one_image_which_is_current(self):
        got = self.listing()
        self.assertEqual(len(got["images"]), 1)
        self.assertEqual(got["current"], got["images"][0]["id"])
        self.assertTrue(got["images"][0]["current"])
        self.assertEqual(got["images"][0]["dtype"], "uint8")

    def test_making_an_image_adds_one_and_makes_it_current(self):
        first = self.ids()[0]
        info = self.sphere(20)
        got = self.listing()
        self.assertEqual(len(got["images"]), 2)
        self.assertEqual(got["current"], info["id"])
        self.assertNotEqual(info["id"], first)
        self.assertEqual(self.client.get("/api/volume").json()["shape"], [20, 20, 20])  # the menus act on the current one
        self.client.post(f"/api/images/{first}/current")
        self.assertEqual(self.client.get("/api/volume").json()["shape"], [64, 64, 64])

    def test_each_image_is_read_by_its_id(self):
        first = self.ids()[0]
        self.sphere(20)
        old = self.client.get(f"/api/images/{first}/data").content
        now = current_data(self.client)
        self.assertEqual(len(old), 19 + 64 ** 3)
        self.assertEqual(len(now), 19 + 20 ** 3)
        self.assertEqual(self.client.get("/api/images/nope/data").status_code, 404)

    def test_switching_the_current_image(self):
        first = self.ids()[0]
        self.sphere(20)
        got = self.client.post(f"/api/images/{first}/current").json()
        self.assertEqual(got["current"], first)
        self.assertEqual(self.client.get("/api/volume").json()["shape"], [64, 64, 64])
        self.assertEqual(self.client.post("/api/images/nope/current").status_code, 404)

    def test_closing_the_current_image_picks_another(self):
        first = self.ids()[0]
        second = self.sphere(20)["id"]
        third = self.sphere(24)["id"]
        got = self.client.post(f"/api/images/{third}/close").json()
        self.assertEqual(got["current"], second)  # the one before it
        got = self.client.post(f"/api/images/{first}/current").json()
        got = self.client.post(f"/api/images/{first}/close").json()
        self.assertEqual(got["current"], second)  # the first has none before it: the next
        self.assertEqual(self.ids(), [second])

    def test_closing_another_image_leaves_the_current_one(self):
        first = self.ids()[0]
        second = self.sphere(20)["id"]
        got = self.client.post(f"/api/images/{first}/close").json()
        self.assertEqual(got["current"], second)
        self.assertEqual(self.ids(), [second])

    def test_the_last_image_is_not_closed(self):
        reply = self.client.post(f"/api/images/{self.ids()[0]}/close")
        self.assertEqual(reply.status_code, 400)
        self.assertIn("only open image", reply.json()["detail"])
        self.assertEqual(len(self.ids()), 1)

    def test_rename_and_duplicate(self):
        first = self.ids()[0]
        got = self.client.post(f"/api/images/{first}/rename", json={"name": "  my   ball "}).json()
        self.assertEqual(got["images"][0]["name"], "my ball")
        self.assertEqual(self.client.post(f"/api/images/{first}/rename", json={"name": "  "}).status_code, 400)
        got = self.client.post(f"/api/images/{first}/duplicate").json()
        self.assertEqual([i["name"] for i in got["images"]], ["my ball", "my ball copy"])
        self.assertEqual(got["current"], got["images"][1]["id"])  # the copy is current
        self.assertEqual(got["images"][1]["shape"], got["images"][0]["shape"])

    def test_there_is_a_limit_to_how_many_are_open(self):
        for _ in range(MOST_IMAGES - 1):
            self.sphere()
        reply = self.client.post("/api/volume/step", json={"op": "sphere", "size": 16})
        self.assertEqual(reply.status_code, 400)
        self.assertIn("close one first", reply.json()["detail"])

    def test_the_old_second_image_way_is_gone(self):
        self.assertIn(self.client.post("/api/volume/reference").status_code, (404, 405))
        paths = self.client.get("/openapi.json").json()["paths"]
        self.assertNotIn("/api/volume/reference", paths)
        self.assertNotIn("reference", self.client.get("/api/volume").json())

    def test_a_function_that_compares_needs_a_second_image_by_id(self):
        first = self.ids()[0]
        self.sphere(20)
        step = {"op": "run", "name": "joint_histogram"}
        for body, words in (({}, "which image is the second"), ({"second": "nope"}, "no such image")):
            reply = self.client.post("/api/volume/step", json={**step, **body})
            self.assertIn(reply.status_code, (400, 404), reply.text)
            self.assertIn(words, reply.json()["detail"])
        current = self.listing()["current"]
        reply = self.client.post("/api/volume/step", json={**step, "second": current})
        self.assertEqual(reply.status_code, 400)
        self.assertIn("different", reply.json()["detail"])
        self.assertTrue(first)

    def test_which_functions_ask_for_a_second_image(self):
        if engine.ndl is None:
            self.skipTest("needs ndl's bindings")
        groups = self.client.get("/api/volume/operations").json()
        asking = sorted(o["name"] for g in groups for o in g["operations"] if o["reference"])
        self.assertEqual(asking, ["joint_histogram", "lucas_kanade_flow", "match_descriptors", "sift_flow"])


@unittest.skipIf(sandbox.missing() or engine.ndl is None, "needs the sandbox and ndl's bindings")
class WithTheSandbox(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(make_app())

    def test_a_3d_picture_from_the_media_service_opens_as_a_colour_volume(self):
        # media-studio's image-volume result: uint8 (depth, height, width, 3), axis 0 depth: ndl's own colour-volume convention, so it opens as it is
        volume = np.zeros((5, 6, 8, 3), np.uint8)
        volume[2, 3, 4] = (255, 0, 0)
        info = self.load("robot 3d.npy", npy(volume))
        self.assertEqual((info["shape"], info["color"]), ([5, 6, 8, 3], True))
        sent = current_data(self.client)
        self.assertEqual(sent[:4], b"NDLV")
        self.assertEqual(np.frombuffer(sent[-volume.size:], np.uint8).reshape(volume.shape).tolist(), volume.tolist())  # the same memory order (depth slowest, colour fastest): no conversion needed

    def load(self, name, body, **query):
        reply = self.client.post("/api/volume/load", params={"name": name, **query}, content=body)
        self.assertEqual(reply.status_code, 200, reply.text)
        return reply.json()

    def ids(self):
        return [i["id"] for i in self.client.get("/api/images").json()["images"]]

    def test_opening_adds_an_image_named_for_the_file(self):
        before = self.ids()
        info = self.load("scan.npy", npy(np.full((6, 8), 7, np.int16)))
        self.assertEqual(len(self.ids()), len(before) + 1)
        self.assertEqual((info["name"], info["shape"], info["current"]), ("scan.npy", [6, 8], True))

    def test_slices_stack_onto_the_image_just_opened(self):
        one = npy(np.full((6, 8), 7, np.int16))
        self.load("a.npy", one)
        count = len(self.ids())
        info = self.load("b.npy", one, append=True)
        self.assertEqual(info["shape"], [2, 6, 8])
        self.assertEqual(len(self.ids()), count)
        self.assertEqual(self.client.post("/api/volume/undo").json()["shape"], [6, 8])

    def test_each_image_keeps_its_own_undo_and_history(self):
        a = self.load("a.npy", npy(np.arange(48, dtype=np.float32).reshape(6, 8)))["id"]
        b = self.load("b.npy", npy(np.zeros((6, 8), np.float32)))["id"]
        self.client.post("/api/volume/step", json={"op": "python", "title": "up", "code": "result = volume + 1"})
        listing = {i["id"]: i for i in self.client.get("/api/images").json()["images"]}
        self.assertTrue(listing[b]["undo"])
        self.assertFalse(listing[a]["undo"])
        history = lambda id: (self.client.post(f"/api/images/{id}/current"), self.client.get("/api/volume").json()["history"])[1]
        self.assertEqual(history(a), ["opened a.npy"])
        self.assertEqual(history(b), ["opened b.npy", "Python: up"])
        self.client.post(f"/api/images/{a}/current")
        self.client.post("/api/volume/undo")  # nothing to go back to in a
        self.assertEqual(history(b), ["opened b.npy", "Python: up"])
        self.client.post("/api/volume/undo")
        self.assertEqual(history(b), ["opened b.npy"])

    def test_the_test_only_routes_are_gone(self):
        paths = self.client.get("/openapi.json").json()["paths"]
        for gone in ("/api/images/{id}", "/api/images/{id}/undo", "/api/volume/data"):
            self.assertNotIn(gone, paths)

    def test_a_change_bumps_the_revision_so_the_page_fetches_again(self):
        info = self.load("a.npy", npy(np.zeros((6, 8), np.float32)))
        again = self.client.post("/api/volume/step", json={"op": "python", "title": "t", "code": "result = volume + 1"}).json()
        self.assertGreater(again["revision"], info["revision"])

    def test_a_comparing_function_uses_the_image_chosen(self):
        a = self.load("a.npy", npy(np.arange(64, dtype=np.float32).reshape(8, 8)))["id"]
        self.load("b.npy", npy(np.zeros((8, 8), np.float32)))
        self.load("c.npy", npy(np.zeros((8, 8), np.float32)))
        reply = self.client.post("/api/volume/step", json={"op": "python", "title": "x", "code": "result = volume + reference", "second": a})
        self.assertEqual(reply.status_code, 200, reply.text)
        data = current_data(self.client)
        self.assertEqual(np.frombuffer(data[7 + 8:], np.float32).reshape(8, 8)[1, 1], 9.0)

    def test_export_acts_on_the_current_image(self):
        self.load("a.npy", npy(np.zeros((6, 8), np.float32)))
        reply = self.client.get("/api/volume/export", params={"format": "npy"})
        self.assertEqual(np.load(io.BytesIO(reply.content)).shape, (6, 8))


if __name__ == "__main__":
    unittest.main()
