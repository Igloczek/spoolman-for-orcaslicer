"""What the user sees of a sync, with stand-ins for OrcaSlicer and the syncer."""

import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from spoolman_for_orcaslicer import app
from spoolman_for_orcaslicer.presets import preset_path
from spoolman_for_orcaslicer.sync import Report, Syncer


class SyncReport(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / "state.json"
        self.syncer = Syncer(None, None, Path(tmp.name), self.state, session="run")
        self.message = mock.Mock()
        self.imported = mock.Mock(return_value={})
        self.import_into_orca = app.import_into_orca
        for name, value in (("message", self.message), ("notify", mock.Mock()), ("import_into_orca", self.imported)):
            self.patch(app, name, value)
        self.patch(app.Plugin, "sync_lock", threading.Lock())
        self.patch(app.Plugin, "syncer", lambda: self.syncer)

    def patch(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def sync(self, report, drives=False):
        with (
            mock.patch.object(app, "can_drive_orca", return_value=drives),
            mock.patch.object(self.syncer, "sync", return_value=report),
        ):
            app.sync_now(automatic=True, live=drives)
        return [call.args[0] for call in self.message.call_args_list]

    def test_an_automatic_sync_names_edits_that_did_not_reach_spoolman(self):
        for field in ("kept", "unsure", "overruled"):
            with self.subTest(field=field):
                self.message.reset_mock()
                shown = self.sync(Report(**{field: ["PLA: Flow ratio"]}))
                self.assertEqual(len(shown), 1)
                self.assertIn("PLA: Flow ratio", shown[0])

    def test_an_edit_that_stays_in_its_preset_says_why(self):
        kept, unsure = "Spoolman holds one value for every nozzle type", "can't tell what was changed"
        for field, says, not_says in (("kept", kept, unsure), ("unsure", unsure, kept)):
            report = Report(**{field: ["PLA: Flow ratio"]})
            app.notify.reset_mock()
            app.notify.return_value = True
            with mock.patch.object(self.syncer, "push_saved", return_value=report), self.subTest(field=field):
                app.Plugin.kept_told.clear()
                for _ in range(2):  # told once
                    app.push_saved("PLA")
                app.notify.assert_called_once()
                for text in (app.notify.call_args.args[0], report.summary()):
                    self.assertIn(says, text)
                    self.assertIn("PLA: Flow ratio", text)
                    self.assertNotIn(not_says, text)
                    self.assertEqual("enter the value in Spoolman" in text, field == "unsure")

    def test_a_routine_automatic_sync_is_silent(self):
        for report in (Report(), Report(renamed=["a -> b"]), Report(pushed=["PLA: Flow ratio"])):
            with self.subTest(report=report):
                self.assertEqual(self.sync(report), [])

    def test_a_state_that_cannot_be_saved_keeps_the_report(self):
        failed = "Couldn't save the sync state: read-only"
        for errors in ([], [failed]):
            with self.subTest(errors=errors):
                self.message.reset_mock()
                with mock.patch.object(self.syncer, "save_state", side_effect=OSError("read-only")):
                    shown = self.sync(Report(created=["PLA"], errors=list(errors)), drives=True)
                self.assertEqual(shown, [f"Added:\n  PLA\n\nErrors:\n  {failed}"])

    def test_what_was_imported_is_noted(self):
        folder = self.state.parent
        file = preset_path(folder, "PLA")
        file.parent.mkdir()
        file.write_text(json.dumps({"filament_flow_ratio": ["0.93"]}), encoding="utf-8")
        copies = []
        self.imported.side_effect = self.import_into_orca
        with (
            mock.patch.object(app, "run_command", lambda _name, args: copies.append(Path(args["path"]).read_bytes())),
            mock.patch.object(app.Plugin, "storage", folder),
            mock.patch.object(app.Plugin, "preset_folder", return_value=folder),
            mock.patch.object(app, "open_for_editing", return_value=None),
            mock.patch.object(self.syncer, "loaded") as noted,
        ):
            report = Report(updated=["PLA"], written={"PLA": {"filament_flow_ratio": "0.93"}})
            self.sync(report, drives=True)
        noted.assert_called_once_with({"PLA": {"filament_flow_ratio": ["0.93"]}}, report.written)
        self.assertEqual(copies, [file.read_bytes()])

    def test_the_state_is_written_only_when_something_was_loaded(self):
        self.state.write_text(json.dumps({"1": {"name": "PLA", "sessions": {"run": {"seen": 1, "holds": {"a": 1}}}}}))
        with mock.patch.object(self.syncer, "save_state", wraps=self.syncer.save_state) as save:
            self.sync(Report(), drives=True)
            save.assert_not_called()
            self.sync(Report(updated=["PLA"]), drives=True)
            save.assert_called_once()
        self.assertEqual(self.syncer.state()["1"]["sessions"]["run"]["holds"], {})
