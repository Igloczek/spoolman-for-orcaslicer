"""The booking step as OrcaSlicer runs it: any exception out of execute() fails the user's export.

plugin.py defines its capabilities only when the `orca` module exists, so each test runs it in a new
process with a stand-in. The stand-in shows our side only; it doesn't replace a check in OrcaSlicer."""

import io
import json
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from spoolman_for_orcaslicer.booking import book_print
from spoolman_for_orcaslicer.config import DEFAULTS
from spoolman_for_orcaslicer.log import log
from spoolman_for_orcaslicer.spoolman import Spoolman, SpoolmanError

from .test_spoolman import RawServer, json_answer

ROOT = Path(__file__).resolve().parents[1]
RUN_STEP = """
import json, sys, types
from pathlib import Path

class Result:
    success = staticmethod(lambda text="": ("success", text))
    skipped = staticmethod(lambda text="": ("skipped", text))

storage, gcode = sys.argv[1:]
space = types.SimpleNamespace
orca = types.ModuleType("orca")
orca.script = space(ScriptPluginCapabilityBase=object)
orca.slicing = space(SlicingPipelineCapabilityBase=object, Step=space(psGCodePostProcess=1))
orca.base, orca.plugin, orca.ExecutionResult = object, lambda cls: cls, Result
# The level's name as in OrcaSlicer 2.5.0 to 2.6 nightlies (PluginHostUi.cpp).
ui = space(NotificationLevel=space(RegularNotificationLevel="regular"))
ui.push_notification = lambda level, text: print("NOTIFICATION", level, text)
orca.host = space(plugin=space(storage=lambda: storage), ui=ui)
sys.modules["orca"] = orca

import tests
from spoolman_for_orcaslicer.plugin import ActiveSpoolStep

options = {"filament_ids": "SPOOLMAN_S16", "filament_colour": "#FF0000"}
ctx = space(step=1, gcode_path=gcode, config_value=options.get)
print(json.dumps(ActiveSpoolStep().execute(ctx)))
"""
GCODE = "; filament start gcode\nG1 X1\n; filament used [g] = 12.5\n"
SPOOLS = json_answer(b'[{"id": 16, "filament": {"id": 7, "name": "Red"}}]')


class BookingStep(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.gcode = self.root / "print.gcode"
        self.gcode.write_text(GCODE, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def execute(self, url, booking, **settings):
        settings = {"spoolman_url": url, "booking": booking, **settings}
        (self.root / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
        done = subprocess.run(
            [sys.executable, "-c", RUN_STEP, str(self.root), str(self.gcode)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(done.returncode, 0, f"the export failed: {done.stderr[-300:]}")
        self.assertNotIn("s3cret", done.stdout + done.stderr)
        self.printed = done.stdout
        return json.loads(done.stdout.splitlines()[-1])

    def assert_skipped(self, url, reason="", **settings):
        for booking in ("printer", "estimate"):
            with self.subTest(booking=booking, url=url):
                status, text = self.execute(url, booking, **settings)
                self.assertEqual(status, "skipped")
                self.assertRegex(text, "active spool not set|not booked")
                self.assertIn(reason, text)

    def test_sets_the_active_spool(self):
        with RawServer(SPOOLS) as server:
            self.assertEqual(
                self.execute(f"127.0.0.1:{server.port}", "printer"), ["success", "Active spool set (T0: spool 16)"]
            )
        self.assertIn("SET_ACTIVE_SPOOL ID=16", self.gcode.read_text(encoding="utf-8"))

    def test_books_the_estimate_once(self):
        # booked.json holding something else than an object counts as empty.
        (self.root / "booked.json").write_text("[1]", encoding="utf-8")
        with RawServer(SPOOLS) as server:
            url = f"127.0.0.1:{server.port}"
            self.assertEqual(self.execute(url, "estimate"), ["success", "Booked 12.5 g to spool 16"])
            self.assertIn("NOTIFICATION regular Spoolman: booked 12.5 g to spool 16", self.printed)
            self.assertEqual(self.execute(url, "estimate")[0], "skipped")
            self.assertEqual(sum(r.startswith("PUT /api/v1/spool/16/use ") for r in server.requests), 1)

    def test_a_bad_address_does_not_fail_the_export(self):
        self.assert_skipped("http://me:s3cret#x@spoolman.test", reason="# as %23")
        self.assert_skipped("http://[::1")

    def test_a_hostile_answer_does_not_fail_the_export(self):
        for answer in (b"not HTTP\r\n", json_answer(b"7"), json_answer(b"[" * 200_000)):
            with RawServer(answer) as server:
                self.assert_skipped(f"http://me:s3cret@127.0.0.1:{server.port}")

    def test_a_missing_gcode_file_does_not_fail_the_export(self):
        self.gcode.unlink()
        self.assert_skipped("http://spoolman.test")

    def test_settings_of_the_wrong_type_do_not_fail_the_export(self):
        self.assert_skipped(7)
        self.assertEqual(self.execute("http://spoolman.test", "printer", active_spool_macro=7)[0], "skipped")

    def test_storage_that_cannot_be_used_does_not_fail_the_export(self):
        done = subprocess.run(
            [sys.executable, "-c", RUN_STEP.replace("lambda: storage", "lambda: 1 / 0"), str(self.root), "x"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stderr[-300:])
        self.assertIn("unexpected ZeroDivisionError", done.stdout)


class BookPrint(unittest.TestCase):
    """The same step without OrcaSlicer around it: what it books, says and logs."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.gcode = self.root / "print.gcode"
        self.gcode.write_text(GCODE, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def book(self, booking, answer=SPOOLS, ids=("SPOOLMAN_S16",), **settings):
        out = io.StringIO()
        with RawServer(answer) as server, redirect_stdout(out):
            url = f"http://me:s3cret@127.0.0.1:{server.port}"
            settings = {**DEFAULTS, "spoolman_url": url, "booking": booking, **settings}
            result = book_print(settings, self.gcode, list(ids), [], self.root / "booked.json")
        self.assertNotIn("s3cret", out.getvalue() + result.text)
        return result, out.getvalue()

    def test_printer_mode(self):
        result, logged = self.book("printer")
        self.assertEqual((result.done, result.text, result.notice), (True, "Active spool set (T0: spool 16)", ""))
        self.assertIn("active spool set in print.gcode: T0: spool 16", logged)
        self.assertEqual(self.book("printer", ids=["GFL99"])[0].text.split()[:3], ["no", "Spoolman", "preset"])

    def test_estimate_mode(self):
        result, _ = self.book("estimate")
        self.assertEqual((result.done, result.notice), (True, "Spoolman: booked 12.5 g to spool 16"))
        self.assertFalse(self.book("estimate")[0].done)  # booked already

    def test_a_booking_that_stops_halfway_is_told_to_the_user(self):
        lost = mock.patch.object(Spoolman, "use", side_effect=SpoolmanError("timed out"))
        with lost:
            result, logged = self.book("estimate")
        self.assertFalse(result.done)
        self.assertTrue(result.text.startswith("filament use not booked in full: timed out. Check spool 16"))
        self.assertEqual(result.notice, f"Spoolman: {result.text}")
        self.assertIn(result.text, logged)
        self.assertFalse(self.book("estimate")[0].done)  # it may be booked: not again

    def test_failures_are_one_logged_reason(self):
        for booking, what in (("printer", "active spool not set"), ("estimate", "filament use not booked")):
            for reason, settings in (
                ("unexpected answer", {}),
                ("# as %23", {"spoolman_url": "http://me:s3cret#x@spoolman.test"}),
                ("unexpected AttributeError", {"spoolman_url": 7}),
            ):
                with self.subTest(booking=booking, reason=reason):
                    result, logged = self.book(booking, answer=json_answer(b"7"), **settings)
                    self.assertFalse(result.done)
                    self.assertTrue(result.text.startswith(what))
                    self.assertIn(reason, result.text)
                    self.assertIn(result.text, logged)

    def test_logging_never_raises(self):
        stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        with redirect_stdout(stream):
            log("a → b · c")
        self.assertIn(b"a \\u2192 b \xb7 c", stream.buffer.getvalue())
        stream.close()
        with redirect_stdout(stream):
            log("nobody reads this")
        with redirect_stdout(None):
            log("nor this")


if __name__ == "__main__":
    unittest.main()
