"""Reading a preset from a running OrcaSlicer, with a stand-in for its preset collection."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from spoolman_for_orcaslicer import app, orca_host
from spoolman_for_orcaslicer.presets import preset_path
from spoolman_for_orcaslicer.sync import Syncer

from .helpers import Base, catalog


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


class SavingTheSelectedPreset(Base):
    """The whole way in OrcaSlicer 2.6, with the preset selected in a filament slot: a value changes in Spoolman, a
    sync loads it, and the user changes another setting and saves (#66)."""

    NAME = "Geeetech PLA Marble"

    def syncer(self):
        in_memory = orca_host.preset_in_memory
        return Syncer(
            self.spoolman, catalog(), self.profiles, self.state, per_spool=False, session="this", in_memory=in_memory
        )

    def imports(self, _name, args):
        """OrcaSlicer updates the saved preset, not the copy selected in the slot."""
        if Path(args["path"]).stem == self.NAME:
            self.saved.values = json.loads(Path(args["path"]).read_text(encoding="utf-8"))

    def saves(self, **changes):
        """OrcaSlicer writes the copy selected in the slot, with every setting it has there."""
        self.selected.values.update(changes)
        self.saved.values = dict(self.selected.values)
        (self.files / f"{self.NAME}.json").write_text(json.dumps(self.saved.values), encoding="utf-8")
        self.syncer().push_saved(self.NAME)

    def test_spoolman_keeps_the_synced_value_and_gets_the_new_edit(self):
        filament = self.spoolman.data[1]["filament"]
        filament["extra"]["orca_hot_plate_temp"] = "63"
        self.saved, self.selected = Loaded(self.NAME), Loaded(self.NAME)
        filaments = SimpleNamespace(
            get_selected_preset=lambda: self.saved, get_edited_preset=lambda: self.selected, find_preset={}.get
        )
        host = SimpleNamespace(
            preset_bundle=lambda: SimpleNamespace(filaments=filaments),
            preset=SimpleNamespace(filament=SimpleNamespace(update=lambda k, v: self.selected.values.update({k: v}))),
            tools=SimpleNamespace(call=self.imports),
        )
        with (
            mock.patch.object(orca_host, "orca", SimpleNamespace(host=host)),
            mock.patch.object(app.Plugin, "storage", self.state.parent),
            mock.patch.object(app.Plugin, "preset_folder", lambda: self.profiles),
            mock.patch.object(app.Plugin, "syncer", self.syncer),
        ):
            self.syncer().sync()
            self.saved.values, self.selected.values = self.profile(self.NAME), self.profile(self.NAME)
            self.syncer().opened()
            filament["extra"]["orca_hot_plate_temp"] = "66"
            report = self.syncer().sync()
            app.load_into_orca(report)
            self.assertEqual(report.loaded, [self.NAME])
            self.saves(nozzle_temperature=["225"])
            self.syncer().sync()
        extra = self.spoolman.data[1]["filament"]["extra"]
        self.assertEqual((extra["orca_hot_plate_temp"], extra["orca_nozzle_temperature"]), ("66", "225"))
