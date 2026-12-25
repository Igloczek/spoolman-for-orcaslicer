"""Reading a preset from a running OrcaSlicer, with a stand-in for its preset collection."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from spoolman_for_orcaslicer import app, orca_host
from spoolman_for_orcaslicer.presets import preset_path


class Preset:
    def __init__(self, name, flow):
        self.name, self.flow = name, flow

    def config_value(self, key):
        return self.flow if key == "filament_flow_ratio" else None


class PresetInMemory(unittest.TestCase):
    def test_unsaved_changes_are_not_in_memory(self):
        """OrcaSlicer's find_preset returns the selected preset with its unsaved changes."""
        found = {"selected": Preset("selected", "0.95"), "other": Preset("other", "0.97")}
        filaments = SimpleNamespace(get_selected_preset=lambda: Preset("selected", "0.98"), find_preset=found.get)
        host = SimpleNamespace(preset_bundle=lambda: SimpleNamespace(filaments=filaments))
        with mock.patch.object(orca_host, "orca", SimpleNamespace(host=host)):
            for name, flow in (("selected", "0.98"), ("other", "0.97")):
                self.assertEqual(orca_host.preset_in_memory(name)["filament_flow_ratio"], flow)
            self.assertIsNone(orca_host.preset_in_memory("not loaded"))


class Loaded:
    def __init__(self, name, **values):
        self.name, self.values = name, values

    def config_value(self, key):
        return self.values.get(key)


class LoadingAnOpenPreset(unittest.TestCase):
    """OrcaSlicer 2.6 keeps a copy of the preset open for editing. An import changes only the saved one."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.saved = Loaded(
            "PLA",
            hot_plate_temp="63",
            filament_flow_ratio="0.98",
            filament_cost="20",
            default_filament_colour="#111111",
        )
        self.selected = Loaded("PLA", **{**self.saved.values, "filament_flow_ratio": "0.95"})  # not saved yet
        self.update = mock.Mock(side_effect=self.selected.values.__setitem__)
        filaments = SimpleNamespace(
            get_selected_preset=lambda: self.saved, get_edited_preset=lambda: self.selected, find_preset={}.get
        )
        bundle = SimpleNamespace(filaments=filaments)
        host = SimpleNamespace(
            preset_bundle=lambda: bundle,
            preset=SimpleNamespace(filament=SimpleNamespace(update=self.update)),
            tools=SimpleNamespace(call=self.call),
        )
        for target, name, value in (
            (orca_host, "orca", SimpleNamespace(host=host)),
            (app.Plugin, "storage", self.folder),
            (app.Plugin, "preset_folder", lambda: self.folder),
        ):
            patcher = mock.patch.object(target, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        path = preset_path(self.folder, "PLA")
        path.parent.mkdir()
        path.write_text(
            json.dumps({"hot_plate_temp": "66", "filament_flow_ratio": "0.90", "default_filament_colour": "#222222"}),
            encoding="utf-8",
        )

    def call(self, name, args):
        self.assertEqual(name, "preset_import")
        self.saved.values.update(json.loads(Path(args["path"]).read_text(encoding="utf-8")))

    def test_it_gets_the_new_values_and_keeps_unsaved_edits(self):
        app.import_into_orca("PLA")
        self.assertEqual(
            self.selected.values,
            {
                "hot_plate_temp": "66",
                "filament_flow_ratio": "0.95",
                "filament_cost": "20",
                "default_filament_colour": "#222222",
            },
        )

    def test_one_that_cannot_be_updated_counts_as_not_loaded(self):
        self.update.side_effect = RuntimeError("no such setting")
        report = app.Report(updated=["PLA"])
        with mock.patch.object(app.Plugin, "syncer") as syncer:
            app.load_into_orca(report)
        syncer.assert_not_called()  # the sync has noted the old values of this OrcaSlicer: they stay noted
        self.assertTrue(report.needs_restart)

    def test_one_the_import_already_updated_is_left_alone(self):
        self.selected = self.saved
        app.import_into_orca("PLA")
        self.update.assert_not_called()

    def test_another_open_preset_is_left_alone(self):
        self.selected.name = "PETG"
        app.import_into_orca("PLA")
        self.update.assert_not_called()
