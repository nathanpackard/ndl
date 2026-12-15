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

    def test_every_function_is_listed_once_with_its_signature(self):
        listed = [name for names in engine.ndl.groups.values() for name in names]
        public = [name for name in dir(engine.ndl) if not name.startswith("_") and name != "groups"]
        self.assertEqual(sorted(listed), sorted(public))
        for name in public:
            self.assertTrue(getattr(engine.ndl, name).__doc__.startswith(f"{name}("), name)
        self.assertEqual(list(engine.EXAMPLES), list(engine.ndl.groups))

    def test_every_function_runs(self):
        """Each one, in 2D and where it applies 3D and 4D, so none is only compiled and never tried."""
        n = engine.ndl
        rng = np.random.default_rng(3)
        for shape in ((12, 10), (8, 12, 10), (6, 7, 8, 9)):
            a = rng.integers(0, 256, shape).astype(np.uint8)
            for dtype in (np.uint8, np.float32, np.float64):
                b = a.astype(dtype)
                for out in (n.gaussian_blur(b, 1), n.box_blur(b, 1), n.median_filter(b), n.percentile_filter(b, 90),
                            n.erode(b), n.dilate(b, shape="cross"), n.morphological_open(b), n.morphological_close(b),
                            n.invert(b), n.histogram_equalize(b), n.fftshift(b)):
                    self.assertEqual((out.shape, out.dtype), (shape, b.dtype))
                self.assertIsInstance(n.otsu_threshold(b), float)
                self.assertIsInstance(n.two_means_threshold(b), float)
            self.assertEqual(n.convolve(a, np.ones((3,) * a.ndim)).shape, shape)
            self.assertEqual(n.gradient(a).shape, shape + (a.ndim,))
            self.assertEqual(n.downsample(a, 2).shape, tuple((s + 1) // 2 for s in shape))
            self.assertEqual(n.downsample(a, 2, channel_axis=-1).shape[-1], shape[-1])
            for out in (n.to_displayable(a), n.distance_transform(a > 9), n.distance_transform_signed(a > 128),
                        n.summed_area_table(a), n.sample_image(a, np.eye(a.ndim + 1))):
                self.assertEqual(out.shape, shape)
            np.testing.assert_allclose(n.sample_image(a, np.eye(a.ndim + 1)), a)
            np.testing.assert_allclose(n.ifftn(n.fftn(a)).real, a, atol=1e-6)
            self.assertEqual(n.rectangle_sum(n.summed_area_table(a), [0] * a.ndim, [s - 1 for s in shape]), a.sum())
            where = np.array([[1] * a.ndim, [2] * a.ndim])
            np.testing.assert_allclose(n.sample(a, where), a[tuple(where.T)])
            self.assertAlmostEqual(n.scatter_add(np.zeros(shape), where, [2, 3]).sum(), 5)
            self.assertEqual(n.histogram(a, 16)[0].sum(), a.size)
            self.assertEqual(n.joint_histogram(a, a, 4, 5).sum(), a.size)
            self.assertAlmostEqual(n.percentile(a, 50), np.percentile(a, 50))
            keys = n.detect_keypoints(a, contrast=1)  # its blurs are wider than these images
            d = n.compute_descriptors(a, keys, cells=2)
            self.assertEqual(len(d), len(keys))
            n.match_descriptors(d, d)
            flow = n.lucas_kanade_flow(a, a)
            self.assertEqual(flow.shape, shape + (a.ndim,))
            self.assertEqual(n.sift_flow(a, a, cells=2)[0].shape, shape + (a.ndim,))
            if a.ndim < 4:
                self.assertEqual(n.flow_magnitude(flow).shape, shape)

    def test_pictures_and_projection(self):
        n = engine.ndl
        flow = np.zeros((20, 30, 2))
        flow[..., 0] = 1
        self.assertEqual(n.flow_to_color(flow).shape, (20, 30, 3))
        self.assertEqual(n.flow_to_arrows(flow, np.zeros((20, 30, 3), np.uint8)).shape, (20, 30, 3))
        self.assertEqual(n.bar_chart([1, 2, 4], 30, 20).shape, (20, 30))
        self.assertEqual(n.heatmap(flow[..., 0]).shape, (20, 30))
        self.assertEqual(n.reduce_channels(flow, "magnitude").shape, (20, 30))
        np.testing.assert_allclose(n.polynomial_fit([0, 1, 2], [1, 3, 5])[0], [1, 2])

        for d, detector in ((2, [24]), (3, [20, 24])):
            volume = np.zeros((16,) * d)
            volume[(slice(5, 11),) * d] = 1
            turn = np.eye(d)
            parallel = n.make_parallel_projection_matrix(turn, [4] * (d - 1))
            cone = n.make_cone_beam_projection_matrix([8] * (d - 1) + [-60], turn, 60)
            geometry = np.stack([parallel, cone])
            sinogram = n.forward_project(volume, geometry, detector)
            self.assertEqual(sinogram.shape, tuple(detector) + (2,))
            self.assertGreater(sinogram.max(), 0)
            self.assertEqual(n.back_project(sinogram, geometry, volume.shape).shape, volume.shape)
            self.assertEqual(n.max_density_bound(sinogram, geometry, volume.shape).shape, volume.shape)

    def test_windows_wider_than_the_image_fold_back_into_it(self):
        n = engine.ndl
        line = np.array([[10, 20, 30]], np.float64)
        for border, numpy_mode in (("reflect", "symmetric"), ("wrap", "wrap"), ("clamp", "edge")):
            padded = np.pad(line, ((8, 8), (8, 8)), numpy_mode)
            wide = np.ones((17, 17))
            expected = [padded[0:17, x:x + 17].sum() for x in range(3)]
            np.testing.assert_allclose(n.convolve(line, wide, border=border), [expected])
        self.assertEqual(n.sample(line, [[0, 100]], method="nearest", border="wrap")[0], 20)

    def test_mistakes_raise_instead_of_ending_the_process(self):
        n = engine.ndl
        image = np.zeros((8, 8), np.uint8)
        for call in (lambda: n.gaussian_blur(image, -1), lambda: n.median_filter(image, 0),
                     lambda: n.convolve(image, np.ones(3)), lambda: n.sample(image, [[1, 2, 3]]),
                     lambda: n.erode(image, kernel=np.zeros((3, 3), np.uint8)), lambda: n.downsample(image, 1),
                     lambda: n.lucas_kanade_flow(image, image[:4]), lambda: n.reduce_channels(image, "no"),
                     lambda: n.gaussian_blur(image, 1, border="no"), lambda: n.fftn(np.zeros((5000, 2)))):
            with self.assertRaises(ValueError):
                call()
        with self.assertRaises(TypeError):
            n.gaussian_blur(image.astype(np.int64), 1)

    def test_a_color_volume_is_filtered_channel_by_channel(self):
        client = TestClient(make_app(None))
        reply = client.post("/api/volume/step", json={"op": "python", "title": "red",
                            "code": "result = np.zeros((9, 9, 3), np.uint8)\nresult[..., 0] = 200"})
        if sandbox.missing():
            self.skipTest("this computer can't sandbox code")
        self.assertTrue(reply.json()["color"])
        client.post("/api/volume/step", json={"op": "gaussian_blur", "sigma": 2})
        data = client.get("/api/volume/data").content
        self.assertEqual(set(data[-3:]), {200, 0})

    def test_the_options_are_served(self):
        reply = TestClient(make_app(None)).get("/api/volume/options").json()
        self.assertIn("Visualize", [g["title"] for g in reply["groups"]])
        self.assertTrue(reply["viewer"])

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
