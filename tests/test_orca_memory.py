"""Reading a preset from a running OrcaSlicer, with a stand-in for its preset collection."""

import unittest
from types import SimpleNamespace
from unittest import mock

from spoolman_for_orcaslicer import orca_host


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
