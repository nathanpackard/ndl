"""The volume operations, their limits, and ndl's filters through the Python bindings."""
import io
import shutil
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from fastapi.testclient import TestClient

import enginebuild
from server import engine, sandbox
from server.app import make_app
from tests import current_data


class Volume(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(make_app())

    def step(self, **body):
        return self.client.post("/api/volume/step", json=body)

    def test_a_sphere_in_the_viewers_format(self):
        self.assertEqual(self.step(op="sphere", size=20, noise=0).json()["shape"], [20, 20, 20])
        data = current_data(self.client)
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


@unittest.skipIf(sandbox.missing() or engine.ndl is None, "needs the sandbox and ndl's bindings")
class Portal(unittest.TestCase):
    """Opening files, running ndl's functions, and taking the result away."""

    def setUp(self):
        self.client = TestClient(make_app())

    def run_step(self, **body):
        reply = self.client.post("/api/volume/step", json=body)
        self.assertEqual(reply.status_code, 200, f"{body}: {reply.text}")
        return reply.json()

    def python(self, code):
        return self.run_step(op="python", title="t", code=code)

    def load(self, name, body, **query):
        reply = self.client.post("/api/volume/load", params={"name": name, **query}, content=body)
        self.assertEqual(reply.status_code, 200, f"{name}: {reply.text}")
        for image in self.client.get("/api/images").json()["images"]:  # one image at a time here, as these tests were written
            if not image["current"]:
                self.client.post(f"/api/images/{image['id']}/close")
        return reply.json()

    def export(self, kind):
        reply = self.client.get("/api/volume/export", params={"format": kind})
        self.assertEqual(reply.status_code, 200, f"{kind}: {reply.text[:500]}")
        return reply.content

    def volume(self):
        data = current_data(self.client)
        kinds = {0: np.uint8, 2: np.uint16, 3: np.int16, 5: np.int32, 6: np.float32, 7: np.float64}
        shape = struct.unpack(f"<{data[6]}I", data[7:7 + 4 * data[6]])[::-1]
        return np.frombuffer(data[7 + 4 * data[6]:], kinds[data[5]]).reshape(shape)

    def test_every_function_can_be_run_from_the_page(self):
        groups = self.client.get("/api/volume/operations").json()
        names = [o["name"] for g in groups for o in g["operations"]]
        self.assertEqual(sorted(names), sorted(n for g in engine.ndl.groups.values() for n in g))
        square = ("a = np.zeros((64, 64), np.uint8)\na[16:40, 20:44] = 200\n"
                  "a += np.random.default_rng(1).integers(0, 9, a.shape).astype(np.uint8)\nresult = a")
        flow = ("result = np.zeros((40, 50, 2), np.float32)\nresult[..., 0] = 1")
        for name in names:
            with self.subTest(name):
                color = "result = np.full((30, 40, 3), 90, np.uint8)"
                self.python(flow if name.startswith("flow_") else color if name == "reduce_channels" else square)
                first = self.client.get("/api/images").json()["current"]
                second = self.client.post(f"/api/images/{first}/duplicate").json()["current"]  # a copy to compare with, and now current
                if name in ("back_project", "max_density_bound"):
                    self.run_step(op="run", name="forward_project", values={"views": "20"})
                self.run_step(op="run", name=name, second=first)
                self.client.post(f"/api/images/{first}/close")

    def test_a_scan_is_rebuilt_from_its_sinogram(self):
        self.python("z, y, x = np.mgrid[:4, :64, :64]\nresult = ((x - 40) ** 2 + (y - 30) ** 2 < 100) * np.float32(1)")
        self.run_step(op="run", name="forward_project", values={"views": "90"})
        self.run_step(op="run", name="back_project")
        rebuilt = self.volume()
        side = rebuilt.shape[-1]
        inside = rebuilt[1, side // 2 - 2, side // 2 + 8]  # where the disc is
        self.assertGreater(inside, 0.6)
        self.assertLess(abs(rebuilt[1, side // 2 + 15, side // 2 - 15]), 0.2)

    def test_settings_are_checked(self):
        for values in ({"sigma": "lots"}, {"border": "nowhere"}):
            reply = self.client.post("/api/volume/step", json={"op": "run", "name": "gaussian_blur", "values": values})
            self.assertEqual(reply.status_code, 400, reply.text)
        self.assertEqual(self.client.post("/api/volume/step", json={"op": "run", "name": "no"}).status_code, 400)
        reply = self.client.post("/api/volume/step", json={"op": "run", "name": "lucas_kanade_flow"})
        self.assertIn("second image", reply.json()["detail"])

    def test_files_keep_their_type_and_values_through_a_round_trip(self):
        for dtype in ("uint8", "int16", "uint16", "int32", "float32", "float64"):
            a = (np.arange(3 * 5 * 7).reshape(3, 5, 7) - (0 if dtype.startswith("u") else 40)).astype(dtype)
            self.load("a.raw", a.tobytes(), shape="3,5,7", dtype=dtype)
            np.testing.assert_array_equal(self.volume(), a)
            for kind in ("npy", "nrrd", "raw"):
                saved = self.export(kind)
                self.load(f"a.{kind}", saved, **({"shape": "3,5,7", "dtype": dtype} if kind == "raw" else {}))
                self.assertEqual(self.volume().dtype.name, dtype, kind)
                np.testing.assert_array_equal(self.volume(), a, kind)

    def test_pictures_round_trip_gray_and_color(self):
        gray = np.arange(20 * 24).reshape(20, 24).astype(np.uint8)
        color = np.stack([gray, gray[::-1], 255 - gray], axis=-1)
        for a in (gray, color):
            buffer = io.BytesIO()
            np.save(buffer, a)
            for kind in ("png", "bmp"):
                self.load("a.npy", buffer.getvalue())
                self.load(f"a.{kind}", self.export(kind))
                np.testing.assert_array_equal(self.volume(), a, kind)

    def test_jpeg_gray_and_color(self):
        def table(kind):  # one code of one bit, for the symbol 0
            return b"\xff\xc4\x00\x14" + bytes([kind]) + b"\x01" + bytes(15) + b"\x00"

        # a 1-component (gray) 8x8 JPEG, flat mid-gray, written out by hand
        gray = b"".join([b"\xff\xd8", b"\xff\xdb\x00\x43\x00" + b"\x01" * 64,
                         b"\xff\xc0\x00\x0b\x08\x00\x08\x00\x08\x01\x01\x11\x00", table(0x00), table(0x10),
                         b"\xff\xda\x00\x08\x01\x01\x00\x00\x3f\x00", b"\x3f", b"\xff\xd9"])
        info = self.load("gray.jpg", gray)
        self.assertEqual(info["shape"], [8, 8])
        self.assertEqual(set(self.volume().ravel()), {128})
        if shutil.which("ffmpeg") is None:
            return
        with tempfile.TemporaryDirectory() as folder:
            out = Path(folder) / "red.jpg"
            subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=32x24", "-frames:v", "1", str(out)], check=True)
            info = self.load("red.jpg", out.read_bytes())
        self.assertEqual(info["shape"], [24, 32, 3])
        self.assertGreater(self.volume()[..., 0].mean(), 200)  # red first
        self.assertLess(self.volume()[..., 2].mean(), 60)

    def test_slices_stack_and_undo_goes_back(self):
        one = io.BytesIO()
        np.save(one, np.full((6, 8), 7, np.int16))
        self.load("1.npy", one.getvalue())
        info = self.load("2.npy", one.getvalue(), append=True)
        self.assertEqual(info["shape"], [2, 6, 8])
        self.assertEqual(self.client.post("/api/volume/undo").json()["shape"], [6, 8])

    @unittest.skipIf(shutil.which("ffmpeg") is None, "ffmpeg isn't installed")
    def test_video_is_written_and_read(self):
        self.python("result = np.zeros((6, 32, 48, 3), np.uint8)\nresult[..., 0] = 200")
        info = self.load("a.mp4", self.export("mp4"))
        self.assertEqual((info["shape"], info["color"]), ([6, 32, 48, 3], True))
        red = self.volume()[..., 0].mean()
        self.assertGreater(red, 150)

    def test_dicom_slices_are_read_with_their_rescale(self):
        def element(group, number, vr, value):
            value += b"\0" * (len(value) % 2)
            length = b"\0\0" + struct.pack("<I", len(value)) if vr in ("OB", "OW") else struct.pack("<H", len(value))
            return struct.pack("<HH", group, number) + vr.encode() + length + value

        stored = (np.arange(12 * 10, dtype=np.int16) - 20).reshape(10, 12)
        short = lambda n: struct.pack("<H", n)
        uid = element(2, 0x10, "UI", b"1.2.840.10008.1.2.1")
        body = b"".join([
            bytes(128), b"DICM", element(2, 0, "UL", struct.pack("<I", len(uid))), uid,
            element(0x28, 2, "US", short(1)), element(0x28, 0x10, "US", short(10)), element(0x28, 0x11, "US", short(12)),
            element(0x28, 0x100, "US", short(16)), element(0x28, 0x101, "US", short(16)),
            element(0x28, 0x102, "US", short(15)), element(0x28, 0x103, "US", short(1)),
            element(0x28, 0x1052, "DS", b"-1000"), element(0x28, 0x1053, "DS", b"2"),
            element(0x7FE0, 0x10, "OW", stored.tobytes()),
        ])
        info = self.load("scan.dcm", body)
        self.assertEqual((info["shape"], info["dtype"]), ([10, 12], "float32"))
        np.testing.assert_array_equal(self.volume(), stored * 2.0 - 1000)

    def test_a_broken_file_is_explained(self):
        for name in ("a.png", "a.nrrd", "a.dcm", "a.npy", "a.txt"):
            reply = self.client.post("/api/volume/load", params={"name": name}, content=b"not a picture")
            self.assertEqual(reply.status_code, 400, name)


@unittest.skipIf(sandbox.missing(), "this computer can't sandbox code")
class Code(unittest.TestCase):
    """Python the person applies: it works on the volume, and can reach nothing else."""

    def setUp(self):
        self.client = TestClient(make_app())

    def run_code(self, code):
        return self.client.post("/api/volume/step", json={"op": "python", "title": "test", "code": code})

    def test_it_makes_a_4d_volume_the_viewer_can_show(self):
        reply = self.run_code("result = np.zeros((5, 6, 7, 8), bool)\nresult[2] = True\nprint('made', volume.ndim)")
        self.assertEqual(reply.status_code, 200, reply.text)
        info = reply.json()
        self.assertEqual((info["shape"], info["max"], info["output"].strip()), ([5, 6, 7, 8], 255, "made 3"))
        data = current_data(self.client)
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

    @unittest.skipIf(sandbox.in_vm(), "in a VM the VM is the fence (Bugalug's own tests prove that one)")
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

    @unittest.skipIf(enginebuild.missing(), "this computer can't build the bindings")
    def test_harmless_imports_work_and_others_are_refused_plainly(self):
        reply = self.run_code("import numpy as np\nimport ndl\nfrom ndl import gaussian_blur\nresult = gaussian_blur(volume, 1.0)")
        self.assertEqual(reply.status_code, 200, reply.text)
        reply = self.run_code("import scipy\nresult = volume")
        self.assertEqual(reply.status_code, 400)
        self.assertIn("`scipy` isn't available here", reply.text)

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
        client = TestClient(make_app())
        reply = client.post("/api/volume/step", json={"op": "python", "title": "red",
                            "code": "result = np.zeros((9, 9, 3), np.uint8)\nresult[..., 0] = 200"})
        if sandbox.missing():
            self.skipTest("this computer can't sandbox code")
        self.assertTrue(reply.json()["color"])
        client.post("/api/volume/step", json={"op": "gaussian_blur", "sigma": 2})
        data = current_data(client)
        self.assertEqual(set(data[-3:]), {200, 0})

    def test_the_options_are_served(self):
        reply = TestClient(make_app()).get("/api/volume/options").json()
        self.assertIn("Visualize", [g["title"] for g in reply["groups"]])
        self.assertTrue(reply["viewer"])

    def test_filters_run_from_the_app(self):
        client = TestClient(make_app())
        client.post("/api/volume/step", json={"op": "sphere", "size": 24, "noise": 40})
        for body in ({"op": "gaussian_blur", "sigma": 1}, {"op": "median_filter", "radius": 1},
                     {"op": "threshold", "value": 115}):
            reply = client.post("/api/volume/step", json=body)
            self.assertEqual(reply.status_code, 200, reply.text)
        info = reply.json()
        self.assertEqual((info["min"], info["max"], len(info["history"])), (0, 255, 4))


if __name__ == "__main__":
    unittest.main()
