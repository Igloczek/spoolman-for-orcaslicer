"""The lock that keeps two OrcaSlicer windows apart."""

import errno
import importlib.util
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from spoolman_for_orcaslicer.lock import one_window

from . import SRC

HOLD = """
import sys
from pathlib import Path
import tests
from spoolman_for_orcaslicer.lock import one_window
with one_window(Path(sys.argv[1]), print):
    print("held", flush=True)
    sys.stdin.read()
"""


class Lock(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "plugin_data" / "state.lock"

    def test_another_process_waits_until_the_first_is_done_or_killed(self):
        for end in ("done", "killed"):
            with self.subTest(end=end):
                root = Path(__file__).resolve().parents[1]
                window = subprocess.Popen(
                    [sys.executable, "-c", HOLD, str(self.path)],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    cwd=root,
                )
                self.assertEqual(window.stdout.readline().strip(), b"held")
                waits, entered = threading.Event(), threading.Event()

                def enter(waits=waits, entered=entered):
                    with one_window(self.path, waits.set):
                        entered.set()

                thread = threading.Thread(target=enter)
                with mock.patch.object(sys.modules[one_window.__module__], "LONG_WAIT_SECONDS", 0.05):
                    thread.start()
                    self.assertTrue(waits.wait(10))
                self.assertFalse(entered.is_set())
                window.stdin.close() if end == "done" else window.kill()
                self.assertTrue(entered.wait(10))
                thread.join()
                window.wait()
                window.stdout.close()
                window.stdin.close()

    def test_a_long_wait_is_told_once(self):
        told = []
        module = sys.modules[one_window.__module__]

        def wait():
            with one_window(self.path, lambda: told.append(1)):
                pass

        thread = threading.Thread(target=wait)
        with mock.patch.object(module, "LONG_WAIT_SECONDS", 0.05), one_window(self.path, self.fail):
            thread.start()
            thread.join(0.5)
        thread.join()
        self.assertEqual(told, [1])

    def test_free_again_after_an_error(self):
        for _ in range(2):
            with self.assertRaises(ValueError), one_window(self.path, self.fail):
                raise ValueError

    @unittest.skipIf(os.name == "nt", "flock")
    def test_a_drive_that_cannot_lock(self):
        entered = False
        with (
            mock.patch("fcntl.flock", side_effect=OSError(errno.ENOLCK, "No locks available")),
            one_window(self.path, self.fail),
        ):
            entered = True
        self.assertTrue(entered)

    def test_a_lock_file_that_cannot_be_opened(self):
        entered = False
        with mock.patch.object(Path, "open", side_effect=PermissionError("denied")), one_window(self.path, self.fail):
            entered = True
        self.assertTrue(entered)

    def test_windows(self):
        """msvcrt refuses a byte another process has locked with EACCES."""
        refused = PermissionError(errno.EACCES, "Permission denied")
        msvcrt = mock.Mock(LK_NBLCK=2, locking=mock.Mock(side_effect=[refused, None]))
        name = "spoolman_for_orcaslicer.lock_on_windows"
        spec = importlib.util.spec_from_file_location(name, SRC / "spoolman_for_orcaslicer" / "lock.py")
        module = importlib.util.module_from_spec(spec)
        with mock.patch.dict(sys.modules, msvcrt=msvcrt), mock.patch("os.name", "nt"):
            spec.loader.exec_module(module)
            with module.one_window(self.path, self.fail):
                self.assertEqual([call.args[1:] for call in msvcrt.locking.call_args_list], [(2, 1)] * 2)
