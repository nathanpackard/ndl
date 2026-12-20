"""Starting the app mustn't depend on the web page building: what can't be built falls back to the plain page."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import webbuild


class Building(unittest.TestCase):
    def setUp(self):
        self.web = Path(tempfile.mkdtemp())
        (self.web / "src").mkdir()
        (self.web / "src" / "a.ts").write_text("1")
        for name in ("index.html", "package.json", "vite.config.ts"):
            (self.web / name).write_text("{}")
        patches = [mock.patch.object(webbuild, "WEB", self.web), mock.patch.object(webbuild, "STAMP", self.web / "dist" / ".built"),
                   mock.patch.object(webbuild.shutil, "which", return_value="npm")]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def build(self, strict=False, **how):
        calls = []

        def fake(command, cwd=None, check=False):
            calls.append(command[1])
            failed = (command[1] == "install" and how.get("install_fails")) or (command[1] == "run" and how.get("build_fails"))
            if failed and check:
                raise subprocess.CalledProcessError(1, command)
            if command[1] == "run" and not failed:
                (self.web / "dist").mkdir(exist_ok=True)
                (self.web / "dist" / "index.html").write_text("page")
            return subprocess.CompletedProcess(command, 1 if failed else 0)

        if how.get("vite_installed", True):
            (self.web / "node_modules" / ".bin").mkdir(parents=True, exist_ok=True)
            (self.web / "node_modules" / ".bin" / "vite").write_text("")
        with mock.patch.object(webbuild.subprocess, "run", fake):
            return webbuild.build(strict=strict), calls

    def test_builds_once_per_change(self):
        self.assertEqual(self.build(), (True, ["install", "run"]))
        self.assertEqual(self.build(), (True, []))  # nothing changed: nothing to do
        (self.web / "src" / "a.ts").write_text("2")
        self.assertEqual(self.build(), (True, ["install", "run"]))

    def test_a_package_that_cant_be_fetched_doesnt_stop_the_build(self):
        self.assertEqual(self.build(install_fails=True), (True, ["install", "run"]))

    def test_a_failed_build_falls_back_to_the_plain_page(self):
        self.assertEqual(self.build(build_fails=True), (False, ["install", "run"]))
        self.assertFalse((self.web / "dist" / ".built").exists())

    def test_nothing_installed_and_no_network_falls_back_too(self):
        self.assertEqual(self.build(install_fails=True, vite_installed=False), (False, ["install"]))

    def test_the_check_wants_to_hear_about_failures(self):
        with self.assertRaises(subprocess.CalledProcessError):
            self.build(strict=True, build_fails=True)


if __name__ == "__main__":
    unittest.main()
