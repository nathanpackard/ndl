"""The volume operations, their limits, and ndl's filters through the Python bindings."""
import struct
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from fastapi.testclient import TestClient

import enginebuild
from server import engine, sandbox
from server.app import make_app


class Volume(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(make_app(None))

    def step(self, **body):
        return self.client.post("/api/volume/step", json=body)

    def test_a_sphere_in_the_viewers_format(self):
        self.assertEqual(self.step(op="sphere", size=20, noise=0).json()["shape"], [20, 20, 20])
        data = self.client.get("/api/volume/data").content
        self.assertEqual(data[:7], b"NDLV\x01\x00\x03")
        self.assertEqual(struct.unpack("<3I", data[7:19]), (20, 20, 20))
        self.assertEqual(len(data), 19 + 20 ** 3)

    def test_values_outside_the_limits_are_refused(self):
        for body in ({"op": "sphere", "size": 4000}, {"op": "median_filter", "radius": 50},
                     {"op": "gaussian_blur", "sigma": 0}, {"op": "run_code"}):
            self.assertEqual(self.step(**body).status_code, 422, body)

    def test_without_the_bindings_filters_say_why(self):
        with mock.patch.object(engine, "ndl", None):
            reply = self.step(op="gaussian_blur")
        self.assertEqual(reply.status_code, 503)
        self.assertIn("couldn't be built", reply.json()["detail"])


@unittest.skipIf(sandbox.missing(), "this computer can't sandbox code")
class Code(unittest.TestCase):
    """Python the person applies: it works on the volume, and can reach nothing else."""

    def setUp(self):
        self.client = TestClient(make_app(None))

    def run_code(self, code):
        return self.client.post("/api/volume/step", json={"op": "python", "title": "test", "code": code})

    def test_it_makes_a_4d_volume_the_viewer_can_show(self):
        reply = self.run_code("result = np.zeros((5, 6, 7, 8), bool)\nresult[2] = True\nprint('made', volume.ndim)")
        self.assertEqual(reply.status_code, 200, reply.text)
        info = reply.json()
        self.assertEqual((info["shape"], info["max"], info["output"].strip()), ([5, 6, 7, 8], 255, "made 3"))
        data = self.client.get("/api/volume/data").content
        self.assertEqual((data[6], struct.unpack("<4I", data[7:23])), (4, (8, 7, 6, 5)))

    def test_printing_alone_leaves_the_volume(self):
        before = self.client.get("/api/volume").json()
        after = self.run_code("print(volume.shape)").json()
        self.assertEqual((after["shape"], after["history"]), (before["shape"], before["history"]))
        self.assertIn("(64, 64, 64)", after["output"])

    def test_mistakes_are_explained(self):
        for code, say in (("x = 1\nx()", "line 2"), ("result = 'no'", "ValueError"), ("result = np.zeros(3)", "2D, 3D or 4D"),
                          ("import os\nos._exit(1)", "without an answer")):
            reply = self.run_code(code)
            self.assertEqual(reply.status_code, 400, code)
            self.assertIn(say, reply.json()["detail"])

    def test_it_can_reach_nothing(self):
        mine = Path(__file__).resolve()
        reply = self.run_code(f"""
import os, socket
print(os.path.exists({str(mine)!r}), os.path.exists({str(Path.home() / ".bashrc")!r}), sorted(os.environ))
try:
    socket.create_connection(("1.1.1.1", 80), timeout=2)
except OSError:
    print("no network")
""")
        printed = reply.json()["output"]
        self.assertIn("False False", printed)
        self.assertIn("no network", printed)
        self.assertNotIn("HOME", printed)

    def test_it_is_stopped(self):
        with self.assertRaisesRegex(ValueError, "stopped after 2"):
            sandbox.run("while True: pass", np.zeros((2, 2), np.uint8), seconds=2)

    def test_without_a_sandbox_nothing_runs(self):
        with mock.patch.object(sandbox, "missing", return_value="no bubblewrap"):
            reply = self.run_code("print(1)")
        self.assertEqual(reply.status_code, 503)


class Built(unittest.TestCase):
    @unittest.skipIf(enginebuild.missing(), "this computer can't build the bindings")
    def test_what_can_be_built_loads(self):
        self.assertIsNotNone(engine.ndl)


@unittest.skipIf(engine.ndl is None, "ndl's bindings aren't built on this computer")
class Bindings(unittest.TestCase):
    def test_blur_keeps_the_axes_in_place(self):
        for dtype in (np.uint8, np.float32):
            image = np.zeros((5, 9, 13), dtype)  # no two sides alike, so swapped axes would show
            image[1, 6, 10] = 200
            out = engine.ndl.gaussian_blur(image, 0.7)
            self.assertEqual((out.shape, out.dtype), (image.shape, image.dtype))
            self.assertEqual(np.unravel_index(out.argmax(), out.shape), (1, 6, 10))
            self.assertLess(out.max(), 200)
            self.assertEqual(image.sum(), 200)  # the input is untouched

    def test_median_removes_a_lone_speck(self):
        image = np.full((7, 8), 10, np.uint8)
        image[3, 4] = 255
        self.assertTrue((engine.ndl.median_filter(image, 1) == 10).all())

    def test_threshold(self):
        image = np.array([[1, 100], [101, 200]], np.uint8)
        self.assertEqual(engine.ndl.threshold(image, 100).tolist(), [[0, 0], [255, 255]])

    def test_only_2d_to_4d(self):
        with self.assertRaises(ValueError):
            engine.ndl.threshold(np.zeros(4, np.uint8), 1)

    def test_four_dimensions(self):
        image = np.zeros((4, 5, 6, 7), np.uint8)
        image[1, 2, 3, 4] = 200
        out = engine.ndl.gaussian_blur(image, 0.7)
        self.assertEqual((out.shape, np.unravel_index(out.argmax(), out.shape)), (image.shape, (1, 2, 3, 4)))

    def test_filters_run_from_the_app(self):
        client = TestClient(make_app(None))
        client.post("/api/volume/step", json={"op": "sphere", "size": 24, "noise": 40})
        for body in ({"op": "gaussian_blur", "sigma": 1}, {"op": "median_filter", "radius": 1},
                     {"op": "threshold", "value": 115}):
            reply = client.post("/api/volume/step", json=body)
            self.assertEqual(reply.status_code, 200, reply.text)
        info = reply.json()
        self.assertEqual((info["min"], info["max"], len(info["history"])), (0, 255, 4))


if __name__ == "__main__":
    unittest.main()
