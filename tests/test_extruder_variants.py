"""Presets with one value per extruder variant (nozzle type), as OrcaSlicer's library profiles have them.

The fixture is a preset file OrcaSlicer 2.5.4 wrote after only one setting (UNSYNCED) was changed: every
other setting comes back as it was, but as a list. The tests take that one off the synced settings.
"""

import json
from unittest import mock

from spoolman_for_orcaslicer.catalog import Catalog
from spoolman_for_orcaslicer.config import SYNCED
from spoolman_for_orcaslicer.sync import Syncer

from .helpers import Base, FakeSpoolman, filament, spool, system
from .real_spoolman import FIXTURES

ORCA = json.loads((FIXTURES / "orcaslicer-2.5.4-preset.json").read_text(encoding="utf-8"))
UNSYNCED = "slow_down_layer_time"
SIX = 6
SWITCHES = ("enable_pressure_advance", "filament_wipe", "filament_retract_when_changing_layer")


class ExtruderVariants(Base):
    """Two spools of one filament. `saved_by` is how an edit reaches Spoolman: on saving, or at a sync."""

    def setUp(self):
        super().setUp()
        without = mock.patch.dict(SYNCED)
        without.start()
        self.addCleanup(without.stop)
        SYNCED.pop(UNSYNCED, None)
        self.profile_values = dict(ORCA["profile"])
        self.spoolman = FakeSpoolman([])
        white = filament(1, "SUNLU", "PLA Matte White", "PLA")
        white["settings_extruder_temp"] = white["settings_bed_temp"] = None
        self.spoolman.data = [
            {**spool(1, 1, remaining=812.4), "filament": white},
            {**spool(4, 1, remaining=300.0), "filament": json.loads(json.dumps(white))},
        ]
        self.edited, self.sibling = "SUNLU PLA Matte White · 300 g", "SUNLU PLA Matte White · 800 g"

    def syncer(self):
        entry, config = system("Generic PLA @System", "Generic", "PLA")
        catalog = Catalog([entry], lambda _name: {**config, **self.profile_values})
        return Syncer(self.spoolman, catalog, self.profiles, self.state, per_spool=True)

    def orca_saves(self, **edits):
        """The file OrcaSlicer writes for the edited spool's preset."""
        path = self.files / f"{self.edited}.json"
        path.write_text(json.dumps({**ORCA["saved"], **edits}), encoding="utf-8")

    def on_save(self):
        return self.syncer().push_saved(self.edited)

    def at_sync(self):
        return self.syncer().sync()

    def extra(self):
        return self.spoolman.data[0]["filament"]["extra"]

    def for_both_ways(self, check):
        for way in (self.on_save, self.at_sync):
            with self.subTest(way=way.__name__):
                self.tearDown()
                self.setUp()
                self.syncer().sync()
                check(way)

    def test_a_save_pushes_nothing_the_user_did_not_change(self):
        def check(way):
            sibling = self.profile(self.sibling)
            self.orca_saves()
            report = way()
            self.assertEqual((self.spoolman.patches, report.pushed), ([], []))
            self.assertEqual(report.kept, [])
            self.syncer().sync()
            self.assertEqual(self.spoolman.patches, [])
            self.assertEqual(self.profile(self.sibling), sibling)
            self.assertEqual(self.profile(self.edited)[UNSYNCED], ["12"])

        self.for_both_ways(check)

    def test_edited_values_stay_in_the_preset_with_a_message(self):
        flow = ["0.95", *["0.98"] * 5]
        wipe = ["1"] * SIX

        def check(way):
            self.orca_saves(filament_flow_ratio=flow, filament_wipe=wipe)
            report = way()
            self.assertEqual(self.spoolman.patches, [])
            self.assertEqual(report.kept, [f"{self.edited}: Flow ratio, Wipe while retracting"])
            self.assertIn("Flow ratio", report.summary())
            for _ in range(2):
                self.syncer().sync()
                self.assertEqual(self.spoolman.patches, [])
                self.assertEqual(self.profile(self.edited)["filament_flow_ratio"], flow)
                self.assertEqual(self.profile(self.edited)["filament_wipe"], wipe)
                self.assertEqual(self.profile(self.sibling)["filament_wipe"], self.profile_values["filament_wipe"])

        self.for_both_ways(check)

    def test_a_value_changed_in_spoolman_survives_a_save_from_memory(self):
        def check(way):
            for data in self.spoolman.data:
                data["filament"]["extra"]["orca_filament_flow_ratio"] = "0.93"
            self.syncer().sync()
            self.orca_saves()  # OrcaSlicer wasn't restarted: it writes the 0.98 it still has in memory
            way()
            self.syncer().sync()
            self.assertEqual(self.extra(), {"orca_filament_flow_ratio": "0.93"})
            self.assertEqual(self.profile(self.sibling)["filament_flow_ratio"], ["0.93"])

        self.for_both_ways(check)

    def test_an_edited_preset_takes_spoolmans_value_once_every_variant_has_it(self):
        self.syncer().sync()
        self.orca_saves(filament_flow_ratio=["0.95", *["0.98"] * 5])
        for data in self.spoolman.data:
            data["filament"]["extra"]["orca_filament_flow_ratio"] = "0.93"
        self.syncer().sync()
        self.assertEqual(self.profile(self.edited)["filament_flow_ratio"][0], "0.95")
        self.orca_saves(filament_flow_ratio=["0.93"] * SIX)
        self.assertEqual(self.syncer().sync().kept, [])
        for data in self.spoolman.data:
            data["filament"]["extra"]["orca_filament_flow_ratio"] = "0.91"
        self.syncer().sync()
        self.assertEqual(self.profile(self.edited)["filament_flow_ratio"], ["0.91"])

    def after_an_earlier_version(self):
        """What 0.2.2 left behind: Spoolman holds an "off" nobody chose."""
        for data in self.spoolman.data:
            data["filament"]["extra"].update({f"orca_{k}": "false" for k in SWITCHES})
        self.syncer().sync()

    def test_a_wrong_off_does_not_reach_a_preset_that_still_has_the_value(self):
        for merges in (False, True):
            with self.subTest(merges=merges):
                self.tearDown()
                self.setUp()
                self.spoolman.merges = merges
                self.after_an_earlier_version()
                self.orca_saves(enable_pressure_advance=["1"] * SIX)
                for _ in range(3):
                    self.syncer().sync()
                    preset = self.profile(self.edited)
                    self.assertEqual(preset["enable_pressure_advance"], ["1"] * SIX)
                    self.assertEqual(preset["filament_wipe"], ["nil"] * SIX)
                    self.assertEqual(self.extra(), {f"orca_{k}": "false" for k in SWITCHES})

    def test_a_wrong_off_already_in_every_preset_is_left_for_the_user(self):
        self.after_an_earlier_version()
        self.assertFalse(self.syncer().sync().changed)
        self.assertEqual(self.extra(), {f"orca_{k}": "false" for k in SWITCHES})
        # The changelog's way out: delete the field in Spoolman, then sync.
        for key in SWITCHES:
            del self.spoolman.field_defs[f"orca_{key}"]
            for data in self.spoolman.data:
                data["filament"]["extra"].pop(f"orca_{key}", None)
        self.assertEqual(sorted(self.syncer().sync().fields_added), sorted(f"orca_{k}" for k in SWITCHES))
        for name in (self.edited, self.sibling):
            for key in SWITCHES:
                self.assertEqual(self.profile(name)[key], self.profile_values[key])
