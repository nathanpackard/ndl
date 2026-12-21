"""In its own VM the app runs the person's Python without a second fence: the VM is the fence, and bubblewrap isn't there."""
import os
import unittest
from unittest import mock

from server import sandbox


class InItsVM(unittest.TestCase):
    def setUp(self):
        sandbox.missing.cache_clear()
        self.addCleanup(sandbox.missing.cache_clear)

    def test_in_a_vm_the_runner_is_started_directly_and_no_bubblewrap_is_asked_for(self):
        with mock.patch.dict(os.environ, {"BUGALUG_SANDBOX": "1"}):
            command = sandbox._command("/runner.py")
        self.assertEqual(command[1], "-I")
        self.assertEqual(command[2], str(sandbox.RUNNER))
        self.assertNotIn("bwrap", " ".join(command))

    def test_in_a_vm_missing_bubblewrap_is_not_a_reason_to_refuse(self):
        with mock.patch.dict(os.environ, {"BUGALUG_SANDBOX": "1"}), mock.patch.object(sandbox.shutil, "which", lambda name: None):
            self.assertIsNone(sandbox.missing())

    def test_outside_a_vm_without_bubblewrap_nothing_is_run(self):
        env = {k: v for k, v in os.environ.items() if k != "BUGALUG_SANDBOX"}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(sandbox.shutil, "which", lambda name: None):
            self.assertIn("bubblewrap", sandbox.missing())


if __name__ == "__main__":
    unittest.main()
