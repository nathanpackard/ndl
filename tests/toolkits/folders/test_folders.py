"""folders toolkit: the app-side `Folder`, a path inside a granted folder, against a stand-in for Bugalug's folder service (the host's own side is
tested in Bugalug's `tests/test_folders.py`). Scratch only: nothing here touches a real folder."""
import base64
import unittest

from server.toolkits.folders import Folder, FolderError, Stat, granted


class Service:
    """What the host answers, in memory: a granted folder with a few files."""

    def __init__(self):
        self.files, self.dirs, self.calls, self.trash = {"story.md": b"Once.\n"}, {""}, [], []

    def __call__(self, op, body):
        self.calls.append((op, body["folder"], body["path"]))
        if body["folder"] != "films" or ".." in body["path"].split("/"):
            raise FolderError("That isn't in the folder you were given.")
        path = body["path"]
        if op == "stat":
            if path in self.files:
                return {"type": "file", "size": len(self.files[path]), "mtime": 1.0}
            if path in self.dirs:
                return {"type": "dir", "size": 0, "mtime": 1.0}
            raise FolderError("Not found.")
        if op == "read":
            data = self.files[path][body.get("offset", 0):]
            return {"content": base64.b64encode(data).decode(), "size": len(self.files[path]), "eof": True}
        if op == "write":
            self.files[path] = base64.b64decode(body["content"])
            return {}
        if op == "mkdir":
            self.dirs.add(path)
            return {}
        if op == "delete":
            self.trash.append(self.files.pop(path))
            return {"trash": f"t{len(self.trash)}"}
        raise FolderError(f"unexpected {op}")


class Behaves(unittest.TestCase):
    def test_it_is_a_path_inside_the_granted_folder(self):
        films = Folder("films", call=Service())
        p = films / "grimes" / "notes.md"
        self.assertEqual((p.name, p.suffix, p.stem, str(p)), ("notes.md", ".md", "notes", "films:/grimes/notes.md"))
        self.assertEqual(p.parent, films / "grimes")
        self.assertEqual(p.relative_to(films).as_posix(), "grimes/notes.md")
        self.assertEqual((films / "a" / ".." / "b").parts, ("a", "..", "b"))       # (never resolved here: the host refuses it)

    def test_reading_writing_and_deleting_go_through_the_service_and_deleting_goes_to_the_trash(self):
        service = Service()
        films = Folder("films", call=service)
        self.assertEqual((films / "story.md").read_text(), "Once.\n")
        (films / "new.md").write_text("Twice.\n")
        self.assertEqual(service.files["new.md"], b"Twice.\n")
        self.assertTrue((films / "new.md").is_file())
        self.assertFalse((films / "gone.md").exists())
        self.assertEqual((films / "new.md").unlink(), "t1")
        self.assertNotIn("new.md", service.files)
        self.assertIsInstance((films / "story.md").stat(), Stat)

    def test_what_the_host_refuses_is_words_and_no_path_of_this_computer_is_ever_made(self):
        films = Folder("films", call=Service())
        with self.assertRaisesRegex(FolderError, "isn't in the folder"):
            (films / ".." / "etc").read_text()
        with self.assertRaisesRegex(FolderError, "isn't in the folder"):
            Folder("other", call=Service()).read_text()
        self.assertFalse(hasattr(films, "__fspath__"))        # (not a path of this computer: nothing can open it behind Bugalug's back)

    def test_granted_says_whether_the_app_has_a_gateway(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"BUGALUG_AI_URL": ""}):
            self.assertFalse(granted())
        with mock.patch.dict(os.environ, {"BUGALUG_AI_URL": "http://127.0.0.1:1/t/x"}):
            self.assertTrue(granted())


if __name__ == "__main__":
    unittest.main()
