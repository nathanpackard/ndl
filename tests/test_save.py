"""Saving a result into the folder the owner gave the app (`results`), as a new file, never over one."""
import os
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from server import workspace
from server.app import make_app


class FakeFolder:
    """What the Folder client does, kept in memory."""

    def __init__(self, files=None, path=""):
        self.files, self.path = files if files is not None else {}, path

    def __truediv__(self, name):
        return FakeFolder(self.files, name)

    def exists(self):
        return self.path in self.files

    def write_bytes(self, data):
        self.files[self.path] = data


class Saving(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(make_app(None))
        self.folder = FakeFolder()
        export = mock.patch.object(workspace.Workspace, "export", lambda self, kind: b"data-" + kind.encode())
        export.start()
        self.addCleanup(export.stop)

    def granted(self):
        return mock.patch.object(workspace, "results_folder", lambda: self.folder)

    def test_there_is_a_folder_only_when_the_owner_granted_one(self):
        self.assertFalse(self.client.get("/api/volume/folder").json()["available"])
        with self.granted():
            self.assertTrue(self.client.get("/api/volume/folder").json()["available"])

    def test_the_app_is_given_the_folder_by_name_only_when_it_is_in_the_list_the_host_sets(self):
        with mock.patch.dict(os.environ, {"BUGALUG_FOLDERS": ""}):
            self.assertIsNone(workspace.results_folder())
        with mock.patch.dict(os.environ, {"BUGALUG_FOLDERS": "films"}):
            self.assertIsNone(workspace.results_folder())
        with mock.patch.dict(os.environ, {"BUGALUG_FOLDERS": "results,films"}):
            self.assertIsNotNone(workspace.results_folder())

    def test_a_result_is_saved_as_a_new_file_and_never_replaces_one(self):
        with self.granted():
            one = self.client.post("/api/volume/save", params={"format": "npy", "name": "my scan"}).json()
            two = self.client.post("/api/volume/save", params={"format": "npy", "name": "my scan"}).json()
        self.assertEqual((one["name"], two["name"]), ("my_scan.npy", "my_scan-2.npy"))
        self.assertEqual(self.folder.files, {"my_scan.npy": b"data-npy", "my_scan-2.npy": b"data-npy"})

    def test_a_name_cannot_leave_the_folder_or_be_hidden(self):
        for name in ("../../etc/passwd", "/etc/passwd", ".hidden", "a/b"):
            self.assertNotRegex(workspace.free_name(FakeFolder(), name, "png"), r"[/\\]|^\.")

    def test_without_a_folder_it_says_what_to_do(self):
        reply = self.client.post("/api/volume/save", params={"format": "png"})
        self.assertEqual(reply.status_code, 409)
        self.assertIn("coding page", reply.json()["detail"])

    def test_only_the_known_formats_are_saved(self):
        with self.granted():
            self.assertEqual(self.client.post("/api/volume/save", params={"format": "exe"}).status_code, 422)


if __name__ == "__main__":
    unittest.main()
