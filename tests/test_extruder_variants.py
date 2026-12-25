"""Presets with one value per extruder variant (nozzle type), as OrcaSlicer's library profiles have them.

The fixture is a preset file OrcaSlicer 2.5.4 wrote after only one setting, which has no Spoolman field,
was changed: every other setting comes back as it was, but as a list.
"""

import contextlib
import copy
import itertools
import json
import os
import random
import sys
import threading
import time
from unittest import mock

from spoolman_for_orcaslicer.catalog import Catalog
from spoolman_for_orcaslicer.lock import one_window
from spoolman_for_orcaslicer.spoolman import SpoolmanError
from spoolman_for_orcaslicer.sync import Syncer
from spoolman_for_orcaslicer.values import same_setting

from .helpers import Base, FakeSpoolman, filament, spool, system
from .real_spoolman import FIXTURES

ORCA = json.loads((FIXTURES / "orcaslicer-2.5.4-preset.json").read_text(encoding="utf-8"))
SIX = 6
SEEDS = range(*map(int, os.environ.get("SEEDS", "0-40").split("-")))
SWITCHES = ("enable_pressure_advance", "filament_wipe", "filament_retract_when_changing_layer")


class VariantsBase(Base):
    """Two spools of one filament."""

    def setUp(self):
        super().setUp()
        self.edited, self.sibling = "SUNLU PLA Matte White · 300 g", "SUNLU PLA Matte White · 800 g"
        self.profile_values = dict(ORCA["profile"])
        self.loaded = {self.edited: ORCA["saved"]}
        self.spoolman = FakeSpoolman([])
        white = filament(1, "SUNLU", "PLA Matte White", "PLA")
        white["settings_extruder_temp"] = white["settings_bed_temp"] = None
        self.spoolman.data = [
            {**spool(1, 1, remaining=812.4), "filament": white},
            {**spool(4, 1, remaining=300.0), "filament": json.loads(json.dumps(white))},
        ]

    def syncer(self):
        entry, config = system("Generic PLA @System", "Generic", "PLA")
        del config["filament_start_gcode"]  # the fixture leaves G-code out
        catalog = Catalog([entry], lambda _name: {**config, **self.profile_values})
        return Syncer(self.spoolman, catalog, self.profiles, self.state, per_spool=True, in_memory=self.loaded.get)

    def orca_saves(self, **edits):
        """The file OrcaSlicer writes for the edited spool's preset."""
        path = self.files / f"{self.edited}.json"
        self.loaded[self.edited] = {**ORCA["saved"], **edits}
        path.write_text(json.dumps(self.loaded[self.edited]), encoding="utf-8")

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

    def forget_new_state(self):
        """The sync state as versions without "file" and "sessions" wrote it."""
        state = json.loads(self.state.read_text(encoding="utf-8"))
        for entry in state.values():
            for key in ("file", "sessions", "own"):
                del entry[key]
        self.state.write_text(json.dumps(state), encoding="utf-8")


class ExtruderVariants(VariantsBase):
    """A preset file OrcaSlicer 2.5.4 really wrote. Each case runs with the save seen, and at a sync."""

    def test_a_save_pushes_nothing_the_user_did_not_change(self):
        def check(way):
            sibling = self.profile(self.sibling)
            self.orca_saves()
            report = way()
            self.assertEqual((self.spoolman.patches, report.pushed), ([], []))
            self.assertEqual(report.kept, [])
            self.assertFalse(self.syncer().sync().changed)
            self.assertEqual(self.spoolman.patches, [])
            self.assertEqual(self.profile(self.sibling), sibling)
            self.assertEqual(self.profile(self.edited)["slow_down_layer_time"], ["12"])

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

    def after_an_earlier_version(self):
        """What 0.2.2 left behind: Spoolman holds an "off" nobody chose."""
        for data in self.spoolman.data:
            data["filament"]["extra"].update({f"orca_{k}": "false" for k in SWITCHES})
        self.syncer().sync()
        self.forget_new_state()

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
                self.assertTrue(same_setting(self.profile(name)[key], self.profile_values[key]))


FLOW, SPEED = "filament_flow_ratio", "filament_max_volumetric_speed"


class OrcaSlicer:
    """What matters of OrcaSlicer: it loads presets once, then writes every setting from memory."""

    started = 0

    def __init__(self, test):
        self.test = test
        self.restart()

    def restart(self):
        self.start()
        self.syncer().opened()

    def start(self):
        """Started, but the plugin only looks at the presets 5 seconds later."""
        OrcaSlicer.started += 1
        self.session = f"run {OrcaSlicer.started}"
        self.load()

    def syncer(self):
        syncer = self.test.syncer()
        syncer.session, syncer.in_memory = self.session, self.in_memory
        return syncer

    def sync(self):
        return self.syncer().sync()

    def load(self):
        self.memory = {}
        for path in sorted(self.test.files.glob("*.json")):
            preset = json.loads(path.read_text(encoding="utf-8"))
            for key in (FLOW, SPEED):
                value = preset[key]
                value = value if isinstance(value, list) else value.split(",")
                preset[key] = value * SIX if len(value) == 1 else value
            self.memory[path.stem] = preset

    def in_memory(self, name):
        return copy.deepcopy(self.memory.get(name))

    def edit(self, name, key, value, *variants):
        values = self.memory[name][key]
        self.memory[name][key] = [value if i in (variants or range(SIX)) else v for i, v in enumerate(values)]

    def save(self, name, notify=True):
        (self.test.files / f"{name}.json").write_text(json.dumps(self.memory[name]), encoding="utf-8")
        return self.syncer().push_saved(name) if notify else None


class VariantEdits(VariantsBase):
    """Edits of settings with a value per extruder variant, with OrcaSlicer's memory in the picture."""

    def setUp(self):
        super().setUp()
        self.profile_values[SPEED] = "12,21,40,12,21,30"
        self.orca = None
        super().syncer().sync()
        self.orca = OrcaSlicer(self)

    def syncer(self):
        syncer = super().syncer()
        if self.orca:
            syncer.session, syncer.in_memory = self.orca.session, self.orca.in_memory
        return syncer

    def in_spoolman(self, key=FLOW):
        values = {data["filament"]["extra"].get(f"orca_{key}") for data in self.spoolman.data}
        self.assertEqual(len(values), 1)
        return values.pop()

    def set_in_spoolman(self, value, key=FLOW):
        for data in self.spoolman.data:
            data["filament"]["extra"].pop(f"orca_{key}", None)
            if value is not None:
                data["filament"]["extra"][f"orca_{key}"] = value

    def assert_file(self, name, value, key=FLOW):
        self.assertTrue(same_setting(self.profile(name)[key], value), (name, self.profile(name)[key], value))

    def test_an_edit_of_one_variant_reaches_the_other_spool(self):
        for notify in (True, False):
            with self.subTest(notify=notify):
                self.tearDown()
                self.setUp()
                self.orca.edit(self.edited, FLOW, "0.95", 0)
                self.orca.save(self.edited, notify)
                report = self.syncer().sync()
                self.assertEqual(self.in_spoolman(), "0.95")
                self.assertEqual(report.updated, [self.sibling])
                self.assert_file(self.edited, ["0.95", *["0.98"] * 5])
                self.assert_file(self.sibling, "0.95")
                self.assertEqual(len(self.spoolman.patches), 1)
                self.assertFalse(self.syncer().sync().changed)

    def test_a_save_from_memory_never_undoes_a_change_in_spoolman(self):
        for notify in (True, False):
            for own in (False, True):
                with self.subTest(notify=notify, own=own):
                    self.tearDown()
                    self.setUp()
                    if own:
                        self.orca.edit(self.edited, FLOW, "0.95", 0)
                        self.orca.save(self.edited)
                    self.set_in_spoolman("0.93")
                    self.syncer().sync()
                    self.assert_file(self.edited, "0.93")
                    self.spoolman.patches.clear()
                    for _ in range(3):
                        for name in (self.edited, self.sibling):
                            self.orca.save(name, notify)
                            self.syncer().sync()
                            self.assertEqual((self.in_spoolman(), self.spoolman.patches), ("0.93", []))
                            self.assert_file(self.edited, "0.93")
                            self.assert_file(self.sibling, "0.93")

    def test_a_setting_with_one_value_is_safe_too(self):
        self.set_in_spoolman("55", "hot_plate_temp")
        self.syncer().sync()
        self.orca.restart()
        self.set_in_spoolman("62", "hot_plate_temp")
        self.syncer().sync()
        for _ in range(2):
            self.assertEqual(self.orca.save(self.sibling).pushed, [])
            self.assertEqual(self.profile(self.sibling)["hot_plate_temp"], ["62"])

    def test_a_save_from_memory_is_put_right_before_the_next_start(self):
        self.set_in_spoolman("0.93")
        self.syncer().sync()
        self.orca.save(self.edited)
        self.assert_file(self.edited, "0.93")
        self.orca.restart()
        self.assertFalse(self.syncer().sync().changed)
        self.assertEqual(self.in_spoolman(), "0.93")

    def test_a_save_the_plugin_missed_is_no_edit_after_a_restart(self):
        self.set_in_spoolman("0.93")
        self.syncer().sync()
        self.orca.save(self.edited, notify=False)
        self.orca.restart()  # and now it has loaded the old value again
        for _ in range(2):
            self.syncer().sync()
            self.orca.save(self.edited)
            self.assertEqual((self.in_spoolman(), self.spoolman.patches), ("0.93", []))
            self.assert_file(self.edited, "0.93")

    def test_an_edit_on_top_of_old_memory(self):
        self.set_in_spoolman("0.93")
        self.syncer().sync()
        self.orca.edit(self.edited, FLOW, "0.95", 1)
        self.orca.save(self.edited)
        self.assertEqual(self.in_spoolman(), "0.95")

    def test_after_a_restart_the_old_value_is_an_edit_again(self):
        self.set_in_spoolman("0.93")
        self.syncer().sync()
        self.orca.restart()
        for sync_first in (True, False):
            with self.subTest(sync_first=sync_first):
                self.set_in_spoolman("0.93")
                self.syncer().sync()
                self.orca.restart()
                if sync_first:
                    self.syncer().sync()
                self.orca.edit(self.edited, FLOW, "0.98")
                self.orca.save(self.edited)
                self.assertEqual(self.in_spoolman(), "0.98")

    def test_a_preset_loaded_while_running_is_no_old_memory(self):
        self.set_in_spoolman("0.93")
        written = self.syncer().sync().written
        self.orca.load()
        self.syncer().loaded({self.edited: self.profile(self.edited)}, written)
        self.orca.edit(self.edited, FLOW, "0.98")
        self.orca.save(self.edited)
        self.assertEqual(self.in_spoolman(), "0.98")

    def test_the_same_variant_again_then_another_one(self):
        for value in ("0.95", "0.94"):
            self.orca.edit(self.edited, FLOW, value, 0)
            self.orca.save(self.edited)
            self.syncer().sync()
            self.assertEqual(self.in_spoolman(), value)
        self.orca.edit(self.edited, FLOW, "0.97", 1)
        report = self.orca.save(self.edited)
        self.assertEqual(report.kept, [f"{self.edited}: Flow ratio"])
        self.syncer().sync()
        self.assertEqual(self.in_spoolman(), "0.94")
        self.assert_file(self.edited, ["0.94", "0.97", *["0.98"] * 4])
        self.assert_file(self.sibling, "0.94")
        self.set_in_spoolman("0.9")
        self.syncer().sync()
        self.assert_file(self.edited, ["0.94", "0.97", *["0.98"] * 4])

    def test_spoolman_overrules_a_shared_edit(self):
        self.orca.edit(self.edited, FLOW, "0.95", 0)
        self.orca.save(self.edited)
        self.syncer().sync()
        self.set_in_spoolman("0.91")
        self.syncer().sync()
        self.assert_file(self.edited, "0.91")

    def test_back_to_the_profiles_values_clears_the_field(self):
        profile = self.profile_values[SPEED]
        self.orca.edit(self.edited, SPEED, "15", 0)
        self.orca.save(self.edited)
        self.syncer().sync()
        self.assertEqual(self.in_spoolman(SPEED), "15.0")
        self.assert_file(self.sibling, "15", SPEED)
        self.orca.edit(self.edited, SPEED, "12", 0)
        self.orca.save(self.edited)
        self.syncer().sync()
        self.assertIsNone(self.in_spoolman(SPEED))
        for name in (self.edited, self.sibling):
            self.assert_file(name, profile, SPEED)

    def test_two_spools_edited_before_one_sync(self):
        self.orca.edit(self.sibling, FLOW, "0.94", 0)
        self.orca.edit(self.edited, FLOW, "0.95", 0)
        for name in (self.sibling, self.edited):
            self.orca.save(name, notify=False)
        report = self.syncer().sync()
        self.assertEqual(report.overruled, [f"{self.sibling}: Flow ratio"])
        self.assertEqual(self.in_spoolman(), "0.95")
        self.assert_file(self.sibling, "0.95")
        self.assertFalse(self.syncer().sync().changed)

    def test_clearing_one_variant_clears_the_field(self):
        wipe = "filament_wipe"
        for merges in (False, True):
            with self.subTest(merges=merges):
                self.tearDown()
                self.setUp()
                self.spoolman.merges = merges
                self.set_in_spoolman("true", wipe)
                self.syncer().sync()
                self.orca.restart()
                self.orca.memory[self.edited][wipe] = ["nil", *["1"] * 5]
                self.orca.save(self.edited)
                self.syncer().sync()
                self.assertIsNone(self.in_spoolman(wipe))
                self.assert_file(self.sibling, "nil", wipe)
                self.assertFalse(self.syncer().sync().changed)

    def test_another_number_of_variants_in_the_profile(self):
        self.orca.edit(self.edited, FLOW, "0.95", 0)
        self.orca.save(self.edited)
        self.profile_values[FLOW] = "0.98,0.98"
        self.syncer().sync()
        self.assert_file(self.edited, ["0.95", "0.95"])

    def test_a_failed_push_is_tried_again_by_the_next_sync(self):
        self.orca.edit(self.edited, FLOW, "0.95", 0)
        down = mock.patch.object(FakeSpoolman, "set_filament_extra", side_effect=SpoolmanError("down"))
        with down, self.assertRaises(SpoolmanError):
            self.orca.save(self.edited)
        self.syncer().sync()
        self.assertEqual(self.in_spoolman(), "0.95")

    def test_the_first_sync_after_an_earlier_version(self):
        old = ["0.93"] * SIX
        for saved, spoolman, pushed in (
            (["0.95", *["0.98"] * 5], None, None),  # perhaps an edit, perhaps not
            (old, "0.91", "0.91"),  # may come from memory: Spoolman's value stays
            (["0.98"] * SIX, "0.91", "0.91"),
            (["0.95", *["0.98"] * 5], "0.91", "0.91"),
        ):
            with self.subTest(saved=saved, spoolman=spoolman):
                self.tearDown()
                self.setUp()
                self.set_in_spoolman(spoolman)
                self.syncer().sync()
                self.forget_new_state()
                self.orca.memory[self.edited][FLOW] = saved
                self.orca.save(self.edited, notify=False)
                self.orca.restart()
                for _ in range(2):
                    self.syncer().sync()
                    self.assertEqual(self.in_spoolman(), pushed)
                    self.assert_file(self.edited, saved)
                    self.orca.save(self.edited)
                self.assert_file(self.sibling, pushed or "0.98")

    def test_an_upgraded_list_gives_way_to_the_next_change_in_spoolman(self):
        self.set_in_spoolman("0.93")
        self.syncer().sync()
        self.forget_new_state()
        self.orca.save(self.edited, notify=False)  # 0.98 for every variant
        self.orca.restart()
        self.assertEqual(self.syncer().sync().unsure, [f"{self.edited}: Flow ratio"])
        self.assertEqual(self.syncer().sync().unsure, [])
        self.assert_file(self.edited, "0.98")
        self.set_in_spoolman("0.9")
        self.syncer().sync()
        self.assert_file(self.edited, "0.9")

    def test_one_variant_edited_on_an_upgraded_list(self):
        self.set_in_spoolman("0.93")
        self.syncer().sync()
        self.forget_new_state()
        self.orca.save(self.edited, notify=False)
        self.orca.restart()
        self.syncer().sync()
        self.orca.edit(self.edited, FLOW, "0.95", 0)
        self.orca.save(self.edited)
        self.assertEqual(self.in_spoolman(), "0.95")

    def test_a_save_lost_when_closing_then_one_before_the_first_sync(self):
        for noted in (True, False):
            with self.subTest(noted=noted):
                self.tearDown()
                self.setUp()
                self.set_in_spoolman("0.93")
                self.syncer().sync()
                self.orca.save(self.edited, notify=False)
                if noted:
                    self.orca.restart()
                else:  # saved before the plugin looked at the presets
                    self.orca.session = "just started"
                for _ in range(2):
                    self.orca.save(self.edited)
                    self.assertEqual((self.in_spoolman(), self.spoolman.patches), ("0.93", []))
                    self.assert_file(self.edited, "0.93")

    def test_an_edit_lost_when_closing_is_sent_after_the_start(self):
        self.orca.edit(self.edited, FLOW, "0.95", 0)
        self.orca.save(self.edited, notify=False)
        self.orca.restart()
        self.orca.save(self.edited)
        self.assertEqual(self.in_spoolman(), "0.95")

    def test_two_windows(self):
        self.set_in_spoolman("0.93")
        self.orca.sync()
        second = OrcaSlicer(self)
        second.sync()
        for _ in range(2):
            self.orca.save(self.edited)
            self.assertEqual((self.in_spoolman(), self.spoolman.patches), ("0.93", []))
        second.edit(self.edited, FLOW, "0.95", 0)
        second.save(self.edited)
        for window in (self.orca, second):
            window.sync()
            window.save(self.edited)
            window.save(self.sibling)
            self.assertEqual(self.in_spoolman(), "0.95")

    def test_a_spool_that_comes_back_from_the_archive(self):
        self.spoolman.data[1]["archived"] = True
        for _ in range(3):
            self.syncer().sync()
        self.assertFalse((self.files / f"{self.edited}.json").exists())
        self.spoolman.data[1]["archived"] = False
        self.set_in_spoolman("0.93")
        self.syncer().sync()
        self.orca.save(self.edited)
        self.assertEqual((self.in_spoolman(), self.spoolman.patches), ("0.93", []))
        self.assert_file(self.edited, "0.93")

    def test_a_sync_between_a_save_and_its_event(self):
        self.set_in_spoolman("0.93")
        self.orca.save(self.edited, notify=False)
        self.syncer().sync()
        self.syncer().push_saved(self.edited)
        for _ in range(2):
            self.orca.save(self.edited)
            self.assertEqual((self.in_spoolman(), self.spoolman.patches), ("0.93", []))

    def test_an_edit_saved_while_a_sync_runs_is_sent_by_the_next_save(self):
        def spools():
            self.orca.edit(self.edited, FLOW, "0.95")
            self.orca.save(self.edited, notify=False)
            return FakeSpoolman.spools(self.spoolman)

        with mock.patch.object(self.spoolman, "spools", spools):
            self.syncer().sync()
        self.syncer().push_saved(self.edited)
        self.orca.save(self.edited)
        self.assertEqual(self.in_spoolman(), "0.95")

    def test_an_edit_saved_while_a_sync_writes_is_sent_by_the_next_save(self):
        self.syncer().sync()
        self.orca.edit(self.edited, FLOW, "0.95")
        self.syncer().push_saved(self.edited)  # the file is still the sync's
        self.assertEqual(self.spoolman.patches, [])
        self.orca.save(self.edited)
        self.assertEqual(self.in_spoolman(), "0.95")

    def test_windows_opened_together(self):
        self.set_in_spoolman("0.93")
        second = OrcaSlicer(self)
        self.orca.sync()
        second.save(self.edited)
        self.assertEqual((self.in_spoolman(), self.spoolman.patches), ("0.93", []))

    def test_a_window_the_state_does_not_know_sends_nothing(self):
        self.orca.edit(self.edited, FLOW, "0.95")
        self.orca.session = "just started"
        report = self.orca.save(self.edited)
        self.assertEqual((report.unsure, report.kept, self.spoolman.patches), ([f"{self.edited}: Flow ratio"], [], []))
        self.orca.edit(self.edited, FLOW, "0.96")
        self.orca.save(self.edited)
        self.assertEqual(self.in_spoolman(), "0.96")

    def window_that_missed_a_sync(self):
        """A second window that loaded 0.97 just before the first one's sync brought 0.93."""
        self.set_in_spoolman("0.97")
        self.orca.sync()
        with mock.patch.object(Syncer, "opened"):  # the plugin looks 5 seconds after the start
            second = OrcaSlicer(self)
        self.set_in_spoolman("0.93")
        self.orca.sync()
        return second

    def test_a_sync_from_a_window_the_state_does_not_know_sends_nothing(self):
        second = self.window_that_missed_a_sync()
        second.save(self.edited, notify=False)
        report = second.sync()
        self.assertEqual((report.unsure, report.kept, self.spoolman.patches), ([f"{self.edited}: Flow ratio"], [], []))
        self.assert_file(self.sibling, "0.93")

    def test_a_sync_before_the_plugin_looked_at_a_window(self):
        second = self.window_that_missed_a_sync()
        second.syncer().opened()
        for _ in range(2):
            second.save(self.edited)
            self.assertEqual((self.in_spoolman(), self.spoolman.patches), ("0.93", []))
            self.assert_file(self.edited, "0.93")

    def test_an_edit_that_means_something_else_in_another_window_stays(self):
        """The first window's sync finds the second one's save before the second one's plugin does."""
        self.set_in_spoolman("0.93")
        self.orca.sync()
        second = OrcaSlicer(self)
        second.edit(self.edited, FLOW, "0.98", 0)
        second.save(self.edited, notify=False)
        report = self.orca.sync()
        self.assertEqual((report.unsure, report.kept, self.spoolman.patches), ([f"{self.edited}: Flow ratio"], [], []))
        self.assert_file(self.edited, ["0.98", *["0.93"] * 5])

    def test_a_sync_leaves_the_save_of_a_window_nobody_knows(self):
        second = self.window_that_missed_a_sync()
        second.save(self.edited, notify=False)
        report = self.orca.sync()
        self.assertEqual((report.unsure, report.kept, self.spoolman.patches), ([f"{self.edited}: Flow ratio"], [], []))
        self.assert_file(self.sibling, "0.93")

    def test_a_sync_leaves_several_new_values_from_another_window(self):
        """0.93 is new to the window that wrote it, but not to the one that syncs."""
        self.set_in_spoolman("0.93")
        self.orca.sync()
        second = OrcaSlicer(self)
        self.orca.edit(self.edited, FLOW, "0.93")
        self.orca.edit(self.edited, FLOW, "0.95", 0)
        self.orca.save(self.edited, notify=False)
        report = second.sync()
        self.assertEqual((report.unsure, report.kept, self.spoolman.patches), ([f"{self.edited}: Flow ratio"], [], []))

    def test_an_edit_on_old_memory_while_the_preset_has_its_own_list(self):
        self.set_in_spoolman("0.93")
        self.orca.sync()  # it keeps 0.98 in memory
        second = OrcaSlicer(self)
        second.edit(self.edited, FLOW, "0.95", 0)
        second.save(self.edited)
        self.assertEqual(self.in_spoolman(), "0.95")
        self.orca.edit(self.edited, FLOW, "0.93", 0)
        self.orca.save(self.edited)
        self.assertEqual(self.in_spoolman(), "0.93")

    def test_a_late_event_does_not_send_what_another_window_wrote(self):
        """The preset's name went to another spool, and that one was edited, before the event came."""
        self.set_in_spoolman("0.93")
        self.orca.sync()
        second = OrcaSlicer(self)
        second.edit(self.edited, FLOW, "0.98", 0)
        second.save(self.edited, notify=False)
        report = self.orca.syncer().push_saved(self.edited)
        self.assertEqual((report.unsure, report.kept, self.spoolman.patches), ([f"{self.edited}: Flow ratio"], [], []))

    def test_a_list_that_has_to_wait_survives_a_sync_that_breaks_off(self):
        tuned = ["0.95", "0.97", *["0.98"] * 4]
        self.orca.memory[self.edited][FLOW] = tuned
        self.orca.save(self.edited, notify=False)
        many, self.profile_values[FLOW] = self.profile_values[FLOW], "0.98"
        with (
            mock.patch.object(sys.modules[Syncer.__module__], "remove_preset"),
            mock.patch.object(sys.modules[Syncer.__module__], "save_preset", side_effect=self.write_then_die),
            self.assertRaises(KeyboardInterrupt),
        ):
            self.syncer().sync()
        self.profile_values[FLOW] = many
        self.orca.restart()
        self.syncer().sync()
        self.assert_file(self.edited, tuned)

    def write_then_die(self, path, preset):
        path.write_text(json.dumps(preset), encoding="utf-8")
        if path.stem == self.edited:
            raise KeyboardInterrupt

    def test_an_edit_lost_when_closing_that_could_mean_two_values_stays(self):
        """0.98 on top of 0.93, or 0.93 on top of the 0.98 the first window still has?"""
        self.set_in_spoolman("0.93")
        self.orca.sync()
        second = OrcaSlicer(self)
        second.edit(self.edited, FLOW, "0.98", 0)
        second.save(self.edited, notify=False)
        second.restart()
        report = second.sync()
        self.assertEqual((report.unsure, report.kept), ([f"{self.edited}: Flow ratio"], []))
        self.assertEqual((self.in_spoolman(), self.spoolman.patches), ("0.93", []))
        self.set_in_spoolman("0.91")
        second.sync()
        self.assert_file(self.edited, "0.91")

    def test_an_edit_the_plugin_is_not_sure_of_gives_way_to_spoolman(self):
        """Also to a change made between the save and the next sync."""
        self.orca.edit(self.edited, FLOW, "0.95")
        self.orca.session = "just started"
        self.assertEqual(self.orca.save(self.edited).unsure, [f"{self.edited}: Flow ratio"])
        self.set_in_spoolman("0.91")
        self.orca.sync()
        self.assert_file(self.edited, "0.91")

    def test_an_edit_to_a_value_another_window_still_has(self):
        self.set_in_spoolman("0.93")
        self.orca.sync()  # it keeps 0.98 in memory
        second = OrcaSlicer(self)
        second.edit(self.edited, FLOW, "0.98")
        second.save(self.edited, notify=False)
        second.sync()
        self.assertEqual(self.in_spoolman(), "0.98")
        self.assert_file(self.edited, "0.98")

    def test_an_edit_lost_when_closing_is_sent_despite_older_windows(self):
        self.set_in_spoolman("0.93")
        self.orca.sync()
        second = OrcaSlicer(self)
        second.edit(self.edited, FLOW, "0.95", 0)
        second.save(self.edited, notify=False)
        second.restart()
        second.sync()
        self.assertEqual(self.in_spoolman(), "0.95")

    def test_a_preset_name_taken_over_by_another_spool(self):
        self.spoolman.data[1]["archived"] = True
        self.spoolman.data.append({**json.loads(json.dumps(self.spoolman.data[1])), "id": 9, "archived": False})
        self.set_in_spoolman("0.93")
        self.syncer().sync()
        self.orca.save(self.edited)
        self.assertEqual((self.in_spoolman(), self.spoolman.patches), ("0.93", []))

    def test_lost_or_unreadable_state_pushes_nothing(self):
        for content in (None, "{", "[]"):
            with self.subTest(content=content):
                self.tearDown()
                self.setUp()
                self.set_in_spoolman("0.93")
                self.syncer().sync()
                self.state.unlink()
                if content:
                    self.state.write_text(content, encoding="utf-8")
                for _ in range(2):
                    self.orca.save(self.edited)
                    self.syncer().sync()
                    self.assertEqual((self.in_spoolman(), self.spoolman.patches), ("0.93", []))

    def test_the_plugin_updated_while_orcaslicer_runs(self):
        self.set_in_spoolman("0.93")
        self.syncer().sync()
        self.forget_new_state()
        for first in (self.syncer().sync, lambda: None):
            first()
            for _ in range(2):
                self.orca.save(self.edited)
                self.syncer().sync()
                self.assertEqual((self.in_spoolman(), self.spoolman.patches), ("0.93", []))

    def test_an_older_version_in_between(self):
        """0.2.x pushes on a save and updates only "built"; its sync drops what it doesn't know."""
        plate = "hot_plate_temp"
        self.orca.memory[self.edited][plate] = ["62"]
        self.orca.save(self.edited, notify=False)
        state = json.loads(self.state.read_text(encoding="utf-8"))
        state["spool:4"]["built"][plate] = ["62"]
        self.state.write_text(json.dumps(state), encoding="utf-8")
        self.set_in_spoolman("65", plate)
        self.syncer().sync()
        self.assertEqual((self.in_spoolman(plate), self.spoolman.patches), ("65", []))
        self.assertEqual(self.profile(self.edited)[plate], ["65"])

    def test_a_closed_orcaslicer_is_forgotten(self):
        self.syncer().sync()
        with mock.patch("time.time", return_value=time.time() + 31 * 86400):
            self.orca.restart()
            self.syncer().sync()
        state = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertEqual({len(entry["sessions"]) for entry in state.values()}, {1})

    def test_values_per_variant_survive_a_printer_without_variants(self):
        tuned = ["0.95", "0.97", *["0.98"] * 4]
        self.orca.memory[self.edited][FLOW] = tuned
        self.orca.save(self.edited)
        self.profile_values[FLOW] = "0.98"
        self.syncer().sync()
        self.assert_file(self.edited, "0.98")
        self.profile_values[FLOW] = ",".join(["0.98"] * SIX)
        self.orca.restart()
        self.syncer().sync()
        self.assert_file(self.edited, tuned)

    def stop_sync(self, orca, writes, after=True, error=KeyboardInterrupt, **syncer):
        """A sync that stops at a write (1 is the first save of the state), after it or instead of it."""
        module, left = sys.modules[Syncer.__module__], [writes]

        def stops(write):
            def wrapped(*args):
                left[0] -= 1
                if left[0] == 0 and not after:
                    raise error
                write(*args)
                if left[0] == 0:
                    raise error

            return wrapped

        live = syncer.pop("live", False)
        stopped = orca.syncer()
        vars(stopped).update(syncer)
        stopped.save_state = stops(stopped.save_state)
        try:
            with mock.patch.object(module, "save_preset", stops(module.save_preset)):
                return stopped.sync(live)
        except KeyboardInterrupt:
            return None

    def for_each_stop(self, check):
        for after in (True, False):
            for write in range(1 if after else 2, 5):
                with self.subTest(write=write, after=after):
                    self.tearDown()
                    self.setUp()
                    check(write, after)

    def test_a_stopped_sync_is_no_edit_of_the_profile(self):
        """Another printer's profile has one speed."""

        def check(write, after):
            self.profile_values[SPEED] = "15"
            self.stop_sync(self.orca, write, after)
            self.orca.restart()
            for _ in range(2):
                self.orca.sync()
                self.orca.save(self.edited)
                self.assertEqual((self.in_spoolman(SPEED), self.spoolman.patches), (None, []))

        self.for_each_stop(check)

    def test_a_stopped_sync_brings_no_old_value_back(self):
        def check(write, after):
            self.set_in_spoolman("0.95")
            self.orca.sync()
            self.orca.restart()
            self.set_in_spoolman("0.93")
            self.stop_sync(self.orca, write, after)
            self.set_in_spoolman("0.90")
            self.orca.restart()
            for _ in range(2):
                self.orca.save(self.edited)
                self.orca.sync()
                self.assertEqual((self.in_spoolman(), self.spoolman.patches), ("0.90", []))
                self.assert_file(self.edited, "0.90")

        self.for_each_stop(check)

    def test_a_list_spoolman_overruled_in_a_stopped_sync_is_not_sent(self):
        """Also when no OrcaSlicer had the preset loaded."""

        def check(write, after):
            self.orca.edit(self.edited, FLOW, "0.95", 0)
            self.orca.save(self.edited)
            self.orca.sync()
            self.spoolman.patches.clear()
            self.orca.memory = {}
            self.orca.sync()
            self.set_in_spoolman("0.91")
            self.stop_sync(self.orca, write, after)
            self.orca.restart()
            for _ in range(2):
                self.orca.save(self.edited)
                self.orca.sync()
                self.assertEqual((self.in_spoolman(), self.spoolman.patches), ("0.91", []))
                self.assert_file(self.edited, "0.91")

        self.for_each_stop(check)

    def test_a_stopped_sync_does_not_freeze_a_setting_without_a_field(self):
        def check(write, after):
            for density in (1.31, 1.27):
                for data in self.spoolman.data:
                    data["filament"]["density"] = density
                if density == 1.31:
                    self.stop_sync(self.orca, write, after)
                    self.orca.restart()
            self.orca.sync()
            for name in (self.edited, self.sibling):
                self.assertEqual(float(self.profile(name)["filament_density"][0]), 1.27)

        self.for_each_stop(check)

    def test_a_state_that_cannot_be_saved(self):
        """At the first save nothing is written yet; at the second the presets are."""
        for write in (1, 4):
            with self.subTest(write=write):
                self.tearDown()
                self.setUp()
                self.profile_values[SPEED] = "15"
                self.set_in_spoolman("0.93")
                report = self.stop_sync(self.orca, write, after=False, error=OSError("disk full"))
                self.assertIn("disk full", report.errors[0])
                self.assertEqual(report.changed, write == 4)
                self.assert_file(self.edited, "0.93" if write == 4 else "0.98")
                self.set_in_spoolman("0.90")
                for restart in (False, True):
                    if restart:
                        self.orca.restart()
                    self.orca.save(self.edited)
                    self.orca.sync()
                    self.assertEqual((self.in_spoolman(), self.in_spoolman(SPEED)), ("0.90", None))
                    self.assertEqual(self.spoolman.patches, [])

    def test_a_stopped_rename(self):
        """Whatever was left on disk, one preset per spool remains and nothing is sent."""

        def check(write, after, moved):
            def rename_live(old, new):
                if moved:
                    (self.files / f"{old}.json").unlink()
                raise KeyboardInterrupt

            self.spoolman.data[1]["remaining_weight"] = 250.0
            self.set_in_spoolman("0.93")
            self.stop_sync(self.orca, write, after, rename_live=rename_live, live=True)
            self.set_in_spoolman("0.90")
            self.spoolman.data[1]["remaining_weight"] = 200.0
            self.orca.restart()
            for name in sorted(self.orca.memory):
                self.orca.save(name)
            self.orca.sync()
            self.assertEqual((self.in_spoolman(), self.spoolman.patches), ("0.90", []))
            names = sorted(p.stem for p in self.files.glob("*.json"))
            self.assertEqual(len(names), 2, names)
            state = json.loads(self.state.read_text(encoding="utf-8"))
            self.assertEqual(sorted(e["name"] for e in state.values() if not e.get("removed")), names)
            for name in names:
                self.assert_file(name, "0.90")

        for moved in (False, True):
            with self.subTest(moved=moved):
                self.for_each_stop(lambda write, after, moved=moved: check(write, after, moved))

    def test_the_preset_left_by_a_stopped_rename_is_no_spool(self):
        """Two syncs in a row broke off, then the user saves it."""
        self.spoolman.data[1]["remaining_weight"] = 250.0
        for _ in range(2):
            self.stop_sync(self.orca, 2, rename_live=lambda *_: True, live=True)
            self.orca.restart()
            self.set_in_spoolman("0.93")
        left = "SUNLU PLA Matte White · 250 g"
        self.orca.edit(left, FLOW, "0.95")
        self.assertFalse(self.orca.save(left).unsent)
        self.assertEqual(self.spoolman.patches, [])
        self.orca.sync()
        self.assertFalse((self.files / f"{left}.json").exists())

    def meanwhile(self, act, other_window):
        """`act` reads the state and then waits for Spoolman; `other_window` starts at that moment, and has to
        wait for `act`."""
        thread, fields = threading.Thread(target=other_window), self.spoolman.fields
        module, waits = sys.modules[one_window.__module__], threading.Event()
        try_lock = module.try_lock

        def noting_waits(file):
            locked = try_lock(file)
            if not locked:
                waits.set()
            return locked

        def slow():
            self.spoolman.fields = fields
            thread.start()
            self.assertTrue(waits.wait(10), "the other window didn't wait")
            return fields()

        self.spoolman.fields = slow
        with mock.patch.object(module, "try_lock", noting_waits):
            act()
            thread.join()

    def test_two_windows_at_once_keep_the_values_that_wait_for_a_printer(self):
        """The printer of the other window has one flow ratio, so the values per variant are in the state only."""

        def sync():
            self.orca.sync()

        def save():
            self.orca.edit(self.sibling, SPEED, "15")
            self.orca.save(self.sibling)

        for act in (sync, save):
            with self.subTest(act=act.__name__):
                self.tearDown()
                self.setUp()
                other, several = OrcaSlicer(self), self.profile_values[FLOW]
                other.edit(self.edited, FLOW, "0.95", 0)
                other.edit(self.edited, FLOW, "0.97", 1)

                def switch_printer(other=other):
                    other.save(self.edited)
                    self.profile_values[FLOW] = "0.98"
                    other.sync()

                self.meanwhile(act, switch_printer)
                self.profile_values[FLOW] = several
                self.orca.restart()
                self.syncer().sync()
                self.assert_file(self.edited, ["0.95", "0.97", *["0.98"] * 4])

    def test_an_edit_saved_while_a_sync_runs_is_kept(self):
        """The sync has read the preset and is about to write another value."""
        for step in ("take_edits", "save_state"):
            for notify in (True, False):
                with self.subTest(step=step, notify=notify):
                    self.tearDown()
                    self.setUp()
                    self.set_in_spoolman("17", SPEED)
                    syncer = self.orca.syncer()
                    original = getattr(syncer, step)

                    def then_saved(first, *args, original=original, syncer=syncer, step=step, **kwargs):
                        result = original(first, *args, **kwargs)
                        if first.get("name", self.edited) == self.edited:
                            setattr(syncer, step, original)
                            self.orca.edit(self.edited, FLOW, "0.95")
                            self.orca.save(self.edited, notify=False)
                        return result

                    setattr(syncer, step, then_saved)
                    syncer.sync()
                    if notify:
                        self.syncer().push_saved(self.edited)
                        self.assertEqual(self.in_spoolman(), "0.95")
                    self.syncer().sync()
                    self.assertEqual((self.in_spoolman(), self.in_spoolman(SPEED)), ("0.95", "17"))
                    for name in (self.edited, self.sibling):
                        self.assert_file(name, "0.95")
                        self.assert_file(name, "17", SPEED)
                    self.assertFalse(self.syncer().sync().changed)

    def test_an_edit_saved_while_a_sync_runs_is_kept_also_when_another_window_syncs_next(self):
        """That window doesn't have the edit, so it can't tell what was changed: it names it."""
        for step in ("take_edits", "save_state"):
            for key, restart in itertools.product((FLOW, SPEED), (False, True)):
                with self.subTest(step=step, key=key, restart=restart):
                    self.tearDown()
                    self.setUp()
                    other = OrcaSlicer(self)
                    self.set_in_spoolman("17", SPEED)
                    syncer = self.orca.syncer()
                    original = getattr(syncer, step)

                    def then_saved(first, *args, original=original, syncer=syncer, step=step, key=key, **kwargs):
                        result = original(first, *args, **kwargs)
                        if first.get("name", self.edited) == self.edited:
                            setattr(syncer, step, original)
                            self.orca.edit(self.edited, key, "0.95")
                            self.orca.save(self.edited, notify=False)
                        return result

                    setattr(syncer, step, then_saved)
                    first_report = syncer.sync()
                    if restart:
                        self.orca.restart()
                    self.assertEqual(first_report.postponed, [self.edited])
                    self.assertIn("sync again", first_report.summary())
                    report = (self.orca if restart else other).sync()
                    self.assert_file(self.edited, "0.95", key)
                    self.assertEqual(len(report.pushed if restart else report.unsure), 1, report)

    def test_an_edit_saved_during_a_rename_that_fails_is_kept(self):
        self.spoolman.data[1]["remaining_weight"] = 250.0

        def rename_live(*_):
            self.orca.edit(self.edited, FLOW, "0.95")
            self.orca.save(self.edited, notify=False)
            return False

        syncer = self.orca.syncer()
        syncer.rename_live = rename_live
        syncer.sync(live=True)
        self.orca.sync()
        self.assertEqual(self.in_spoolman(), "0.95")
        self.assertEqual(sorted(p.stem for p in self.files.glob("*.json")), sorted([self.edited, self.sibling]))

    def test_noting_what_orcaslicer_loaded_waits_for_the_other_window(self):
        """Neither starts while another window has the lock."""
        lock = self.state.with_name("state.lock")
        for act in (lambda: self.syncer().opened(), lambda: self.syncer().loaded({}, {})):
            thread = threading.Thread(target=act)
            with one_window(lock, self.fail):
                thread.start()
                thread.join(0.3)
                self.assertTrue(thread.is_alive())
            thread.join()

    def orders_of_loading(self):
        """The import of a synced preset and its note, with a save and another window's sync at any moment."""
        for count in (2, 3, 4):
            for order in itertools.permutations(("import", "note", "save", "other"), count):
                if {"import", "note"} <= {*order} and order.index("import") < order.index("note"):
                    edits = ((), (0,)) if "save" in order else ((),)
                    yield from itertools.product((order,), (None, "0.93"), edits)

    def test_a_preset_loaded_while_the_user_saves_and_another_window_syncs(self):
        """An edit is sent or named, and a save without one never sends an older value."""
        for order, flow, variants in self.orders_of_loading():
            with self.subTest(order=order, flow=flow, variants=variants):
                self.tearDown()
                self.setUp()
                other, reports, imported = OrcaSlicer(self), [], {}
                self.set_in_spoolman("17", SPEED)
                self.set_in_spoolman(flow)
                written = self.orca.sync().written
                for event in order:
                    if event == "import":
                        self.orca.load()
                        imported = {name: self.profile(name) for name in written}
                    elif event == "note":
                        self.orca.syncer().loaded(imported, written)
                    elif event == "save":
                        self.orca.edit(self.edited, FLOW, "0.95", *variants)
                        self.orca.save(self.edited, notify=False)
                    else:
                        self.set_in_spoolman("0.90")
                        reports.append(other.sync())
                if "save" in order:
                    reports.append(self.orca.syncer().push_saved(self.edited))
                    reports.append(self.orca.sync())
                    named = any(report.unsure or report.kept for report in reports)
                    self.assertTrue(self.in_spoolman() == "0.95" or named, self.in_spoolman())
                else:
                    self.orca.save(self.edited)
                    self.orca.sync()
                    self.assertEqual(self.in_spoolman(), "0.90" if "other" in order else flow)
                    self.assertEqual(self.spoolman.patches, [])

    def test_a_note_that_waits_for_another_window(self):
        other = OrcaSlicer(self)
        self.set_in_spoolman("17", SPEED)
        written = self.orca.sync().written
        self.orca.load()
        imported = {name: self.profile(name) for name in written}
        self.set_in_spoolman("0.90")
        self.meanwhile(other.sync, lambda: self.orca.syncer().loaded(imported, written))
        self.orca.save(self.edited)
        self.assertEqual((self.in_spoolman(), self.spoolman.patches), ("0.90", []))

    def share_a_preset(self, filament_id):
        """Up to 0.2.4 a new spool took the name another spool's preset still had. OrcaSlicer has spool 4 loaded."""
        new = json.loads(json.dumps({**self.spoolman.data[1], "id": 9}))
        new["filament"]["id"] = filament_id
        self.spoolman.data.append(new)
        self.spoolman.data[1]["remaining_weight"] = 100.0
        with mock.patch.object(sys.modules[Syncer.__module__], "unique_names", lambda targets, *_: targets):
            self.orca.sync()
        state = json.loads(self.state.read_text(encoding="utf-8"))
        for entry in state.values():
            entry.pop("meant_for", None)
        self.state.write_text(json.dumps(state), encoding="utf-8")
        self.assertEqual([state[key]["name"] for key in ("spool:4", "spool:9")], [self.edited] * 2)
        self.assertEqual(self.profile(self.edited)["filament_id"], "SPOOLMAN_S9")

    def presets(self):
        return {self.profile(p.stem)["filament_id"]: p.stem for p in self.files.glob("*.json")}

    def test_a_shared_preset_is_told_apart_also_after_a_stopped_sync(self):
        def check(write, after, resaved):
            self.share_a_preset(7)
            if resaved:
                self.orca.save(self.edited)
            self.stop_sync(self.orca, write, after)
            self.orca.sync()
            presets = self.presets()
            self.assertEqual(len(presets), 3, presets)
            self.assertEqual(presets["SPOOLMAN_S4" if resaved else "SPOOLMAN_S9"], self.edited)
            self.assertFalse(self.orca.sync().changed)
            self.assertEqual((self.presets(), self.spoolman.patches), (presets, []))

        for resaved in (False, True):
            with self.subTest(resaved=resaved):
                self.for_each_stop(lambda write, after, resaved=resaved: check(write, after, resaved))

    def test_a_late_save_after_a_shared_preset_is_told_apart(self):
        """OrcaSlicer still has spool 4 under the name that is spool 9's now."""
        for other in (7, self.spoolman.data[1]["filament"]["id"]):
            with self.subTest(other=other):
                self.tearDown()
                self.setUp()
                self.share_a_preset(other)
                self.orca.sync()
                self.orca.edit(self.edited, FLOW, "0.95")
                report = self.orca.save(self.edited)
                sent = [spool["filament"]["extra"].get("orca_" + FLOW) for spool in self.spoolman.data[1:]]
                if other == 7:
                    self.assertEqual((sent, len(report.lost)), ([None, None], 1))
                else:
                    self.assertEqual((sent, report.lost), (["0.95", "0.95"], []))

    def test_a_preset_told_apart_forgets_the_old_values_of_the_shared_one(self):
        """An edit to a value the shared preset once had isn't taken for a save from old memory and undone."""
        self.set_in_spoolman("0.95")
        self.orca.sync()
        self.share_a_preset(7)
        state = json.loads(self.state.read_text(encoding="utf-8"))
        state["spool:4"]["sessions"] = {"closed": {"seen": time.time(), "holds": {FLOW: ["0.90"] * 6}}}
        self.state.write_text(json.dumps(state), encoding="utf-8")
        self.orca.sync()
        name = self.presets()["SPOOLMAN_S4"]
        self.orca.start()
        self.orca.edit(name, FLOW, "0.90")
        self.orca.save(name)
        self.assertEqual(self.profile(name)[FLOW][0], "0.90")

    def test_an_edit_goes_to_the_spool_whose_preset_was_saved(self):
        """A sync that gives a spool another one's preset name broke off: the state has both."""

        def filaments():
            return [spool["filament"]["extra"].get("orca_" + FLOW) for spool in self.spoolman.data[1:]]

        for write, sent in ((1, ["0.95", None]), (2, [None, "0.95"])):
            with self.subTest(write=write):
                self.tearDown()
                self.setUp()
                other = json.loads(json.dumps({**self.spoolman.data[1], "id": 9}))
                other["filament"]["id"] = 7
                self.spoolman.data[1]["archived"] = True
                self.spoolman.data.append(other)
                self.stop_sync(self.orca, write)
                self.assertEqual(self.profile(self.edited)["filament_id"], f"SPOOLMAN_S{(4, 9)[write - 1]}")
                self.orca.restart()
                self.orca.edit(self.edited, FLOW, "0.95", 0)
                self.orca.save(self.edited)
                self.assertEqual(filaments(), sent)
                self.orca.sync()
                self.assertEqual(filaments(), sent)
                if write == 2:
                    self.assertEqual(self.profile(self.edited)[FLOW], ["0.95", *["0.98"] * 5])

    @contextlib.contextmanager
    def shared_profile(self, label):
        """One preset per filament, and filaments 1 and 7 share a profile. Yields the two and a way to part them."""
        make = self.syncer
        self.syncer = lambda: vars(syncer := make()).update(per_spool=False) or syncer
        one, other = (spool["filament"] for spool in self.spoolman.data)
        other.update(id=7, name="PLA Matte Red")
        for shared in (one, other):
            shared["extra"]["orca_profile"] = json.dumps(label)
        self.orca.sync()
        self.orca.restart()

        def part():
            for shared in (one, other):
                shared["extra"].pop("orca_profile")

        try:
            yield one, other, part
        finally:
            del self.syncer

    WHITE = "SUNLU PLA Matte White"  # the name filament 1 has without a shared profile

    def test_a_filament_that_left_the_shared_profile_in_a_stopped_sync(self):
        """Its preset keeps its name and id."""
        for write in (1, 2):
            with self.subTest(write=write):
                self.tearDown()
                self.setUp()
                with self.shared_profile(self.WHITE) as (one, other, part):
                    part()
                    self.stop_sync(self.orca, write)
                    self.orca.restart()
                    self.orca.edit(self.WHITE, FLOW, "0.95", 0)
                    self.orca.save(self.WHITE)
                    self.assertEqual([fid for fid, _ in self.spoolman.patches], [1])
                    self.orca.sync()
                    self.assertEqual((one["extra"], other["extra"]), ({"orca_" + FLOW: "0.95"}, {}))

    def test_a_shared_profile_everyone_left_in_a_stopped_sync(self):
        """Its preset goes: a save of it reaches neither filament."""
        with self.shared_profile("Shared") as (_, _, part):
            part()
            self.stop_sync(self.orca, 1)
            self.orca.restart()
            self.orca.edit("Shared", FLOW, "0.95", 0)
            self.orca.save("Shared")
            self.orca.sync()
            self.assertEqual(self.spoolman.patches, [])
            self.assertEqual(sorted(p.stem for p in self.files.glob("*.json")), ["SUNLU PLA Matte Red", self.WHITE])

    def test_a_shared_profile_led_by_another_filament_after_a_stopped_sync(self):
        """Its preset has the new filament's id already, the last finished sync the old one's."""
        for write, stopped_with in ((1, "SPOOLMAN_1"), (2, "SPOOLMAN_7")):
            with self.subTest(write=write):
                self.tearDown()
                self.setUp()
                with self.shared_profile("Shared"):
                    self.spoolman.data[0]["archived"] = True
                    self.stop_sync(self.orca, write)
                    self.assertEqual(self.profile("Shared")["filament_id"], stopped_with)
                    self.orca.restart()
                    self.orca.edit("Shared", FLOW, "0.95", 0)
                    self.orca.save("Shared")
                    self.assertEqual([fid for fid, _ in self.spoolman.patches], [7])

    def test_a_shared_profile_led_by_another_filament_without_a_restart(self):
        """OrcaSlicer still writes the id of the filament that led before: the edit is the profile's."""
        with self.shared_profile("Shared"):
            self.spoolman.data[0]["archived"] = True
            self.orca.sync()
            self.assertEqual(self.profile("Shared")["filament_id"], "SPOOLMAN_7")
            self.orca.edit("Shared", FLOW, "0.95", 0)
            self.orca.save("Shared")
            self.assertEqual(self.profile("Shared")["filament_id"], "SPOOLMAN_1")
            self.assertEqual([fid for fid, _ in self.spoolman.patches], [7])
            self.orca.sync()
            self.assertEqual(self.profile("Shared")["filament_id"], "SPOOLMAN_7")
            self.assertEqual([fid for fid, _ in self.spoolman.patches], [7])

    def test_a_waiting_list_survives_leaving_a_shared_profile(self):
        with self.shared_profile(self.WHITE) as (_, _, part):
            self.orca.edit(self.WHITE, FLOW, "0.95", 0)
            self.orca.edit(self.WHITE, FLOW, "0.96", 1)
            self.orca.save(self.WHITE)
            tuned = self.profile(self.WHITE)[FLOW]
            self.profile_values[FLOW] = "0.98"
            self.orca.sync()
            self.assertEqual(self.profile(self.WHITE)[FLOW], "0.98")
            part()
            self.orca.sync()
            self.profile_values[FLOW] = ",".join(["0.98"] * SIX)
            self.orca.sync()
            self.assertEqual(self.profile(self.WHITE)[FLOW], tuned)

    def test_a_preset_that_moves_back_to_a_filament_whose_earlier_one_was_removed(self):
        """The filament's key still has the removed preset: OrcaSlicer may write that one back."""
        make = self.syncer
        self.syncer = lambda: vars(syncer := make()).update(per_spool=False) or syncer
        self.addCleanup(lambda: self.__dict__.pop("syncer", None))
        self.spoolman.data[1]["archived"] = True
        white = self.spoolman.data[0]["filament"]
        for key in ("name", "extra"):  # both spools' data are one filament
            self.spoolman.data[1]["filament"][key] = white[key]
        self.orca.sync()
        first, name = self.WHITE, "SUNLU PLA Snow"
        white["name"], white["extra"]["orca_profile"] = "PLA Snow", json.dumps(name)
        self.orca.sync()
        self.orca.restart()
        self.orca.edit(name, FLOW, "0.95", 0)
        self.orca.edit(name, FLOW, "0.96", 1)
        self.orca.save(name)
        tuned = self.profile(name)[FLOW]
        del white["extra"]["orca_profile"]
        self.orca.memory[first] = {**self.profile(name), "name": first}
        self.orca.save(first, notify=False)
        self.orca.sync()
        self.assertEqual(self.profile(name)[FLOW], tuned)
        self.assertEqual([p.stem for p in self.files.glob("*.json")], [name])
        self.assertEqual(self.spoolman.patches, [])

    def test_a_filament_without_a_profile_keeps_its_preset_when_it_leaves_a_shared_one(self):
        for stopped in (False, True):
            with self.subTest(stopped=stopped):
                self.tearDown()
                self.setUp()
                with self.shared_profile(self.WHITE) as (one, _, part):
                    part()
                    one["material"] = "Unknown"
                    if stopped:
                        self.stop_sync(self.orca, 1)
                    else:
                        self.assertIn("No OrcaSlicer system profile", self.orca.sync().errors[0])
                    self.orca.edit(self.WHITE, FLOW, "0.95", 0)
                    self.orca.save(self.WHITE)
                    self.assertEqual([fid for fid, _ in self.spoolman.patches], [1])

    def test_a_reused_name_after_a_stopped_rename(self):
        """The old name already holds another spool's preset: that one's edits aren't the renamed spool's."""

        def rename_live(old, new):
            (self.files / f"{old}.json").unlink()
            return True

        renamed = self.spoolman.data[1]
        other = json.loads(json.dumps({**renamed, "id": 9}))
        other["filament"]["id"] = 7
        renamed["remaining_weight"] = 250.0
        self.spoolman.data.append(other)
        # Earlier versions gave a name away in the sync that freed it.
        with mock.patch.object(sys.modules[Syncer.__module__], "unique_names", lambda targets, *_: targets):
            self.stop_sync(self.orca, 3, rename_live=rename_live, live=True)
        self.assertEqual(self.profile(self.edited)["filament_id"], "SPOOLMAN_S9")
        self.orca.restart()
        self.orca.edit(self.edited, FLOW, "0.95", 0)
        self.orca.save(self.edited, notify=False)
        self.orca.sync()
        self.assertEqual([fid for fid, _ in self.spoolman.patches], [7])
        self.assertEqual(self.profile("SUNLU PLA Matte White · 250 g")["filament_id"], "SPOOLMAN_S4")

    def test_an_edit_missed_after_a_stopped_first_sync(self):
        """The new preset's file is there, the state after it isn't."""
        name = "SUNLU PLA Matte White · 100 g"
        self.spoolman.data.append({**json.loads(json.dumps(self.spoolman.data[1])), "id": 9, "remaining_weight": 100})
        self.stop_sync(self.orca, 2)
        self.orca.restart()
        self.orca.edit(name, FLOW, "0.95")
        self.orca.memory[name]["filament_cost"] = ["33"]
        self.orca.save(name, notify=False)
        self.orca.sync()
        self.assertEqual(self.in_spoolman(), "0.95")
        self.assertEqual(self.profile(name)["filament_cost"], ["33"])

    def name_passes_on(self):
        """Spool 9 of filament 7 gets the preset name of spool 4, which OrcaSlicer still has loaded."""
        self.spoolman.data[1]["archived"] = True
        other = {**json.loads(json.dumps(self.spoolman.data[1])), "id": 9, "archived": False}
        other["filament"]["id"] = 7
        self.spoolman.data.append(other)
        self.orca.sync()
        self.assertEqual(self.profile(self.edited)["filament_id"], "SPOOLMAN_S9")

    def test_a_late_save_of_a_preset_whose_name_passed_on(self):
        """An edit of spool 4's preset reaches neither spool 9's filament nor its preset, also not later."""
        for values in ({0: "0.91"}, dict.fromkeys(range(SIX), "0.91"), {0: "0.91", 1: "0.92"}):
            for notify in (True, False):
                with self.subTest(values=values, notify=notify):
                    self.tearDown()
                    self.setUp()
                    self.name_passes_on()
                    clean = self.profile(self.edited)[FLOW]
                    for variant, value in values.items():
                        self.orca.edit(self.edited, FLOW, value, variant)
                    self.orca.save(self.edited, notify=notify)
                    self.orca.sync()
                    self.assertEqual(self.spoolman.patches, [])
                    self.assertTrue(same_setting(self.profile(self.edited)[FLOW], clean))
                    self.profile_values[FLOW] = "0.98"  # another printer, and back: nothing waits in the state
                    self.orca.sync()
                    self.profile_values[FLOW] = ",".join(["0.98"] * SIX)
                    self.orca.sync()
                    self.assertTrue(same_setting(self.profile(self.edited)[FLOW], clean))
                    self.orca.restart()
                    self.orca.edit(self.edited, FLOW, "0.95")
                    self.orca.save(self.edited)
                    self.assertEqual([fid for fid, _ in self.spoolman.patches], [7])

    def test_a_save_reaches_the_filaments_that_share_the_profile_now(self):
        """Not those that did at the last sync."""
        for before, now, expected in (((1, 7), (1,), [1]), ((1,), (1, 7), [1, 7])):
            with self.subTest(before=before, now=now):
                self.tearDown()
                self.setUp()
                filaments = {1: self.spoolman.data[0]["filament"], 7: self.spoolman.data[1]["filament"]}
                filaments[7].update(id=7, name="PLA Matte Red")

                def share(fids, filaments=filaments):
                    for fid, data in filaments.items():
                        data["extra"].pop("orca_profile", None)
                        if fid in fids:
                            data["extra"]["orca_profile"] = json.dumps("Shared")

                share(before)
                self.orca.sync()
                self.orca.restart()
                share(now)
                self.orca.edit(self.sibling, FLOW, "0.91")
                self.orca.save(self.sibling)
                self.assertEqual([fid for fid, _ in self.spoolman.patches], expected)

    def test_an_unsent_edit_does_not_go_to_another_spoolman(self):
        self.orca.edit(self.edited, FLOW, "0.91")
        self.orca.save(self.edited, notify=False)
        first, self.spoolman = self.spoolman, FakeSpoolman([])
        self.spoolman.data = json.loads(json.dumps(first.data).replace("2026-01-01T", "2026-02-02T"))
        report = self.orca.sync()
        self.assertEqual((first.patches, self.spoolman.patches), ([], []))
        self.assertIn("Flow ratio", report.summary())

    def test_an_unsent_edit_follows_a_moved_spoolman(self):
        """The same data on another machine."""
        self.orca.edit(self.edited, FLOW, "0.91")
        self.orca.save(self.edited, notify=False)
        first, self.spoolman = self.spoolman, FakeSpoolman([])
        self.spoolman.data = json.loads(json.dumps(first.data))
        self.orca.sync()
        self.assertEqual((first.patches, self.in_spoolman()), ([], "0.91"))

    def another_server(self, spools=((1, 2, 800.0), (4, 2, 300.0)), label=None):
        server = FakeSpoolman([])
        server.field_defs = copy.deepcopy(self.spoolman.field_defs)
        for sid, fid, grams in spools:
            marble = {**filament(fid, "Geeetech", "PLA Marble", "PLA"), "registered": "2020-05-05T05:05:05Z"}
            if label:
                marble["extra"]["orca_profile"] = json.dumps(label)
            server.data.append({**spool(sid, fid, remaining=grams), "filament": marble})
        return server

    def lose(self, report):
        self.assertEqual((report.lost, report.pushed), ([f"{self.edited}: Flow ratio"], []))
        self.assertEqual(self.spoolman.patches, [])

    def test_a_save_before_the_first_sync_with_another_spoolman(self):
        self.spoolman = self.another_server()
        self.orca.edit(self.edited, FLOW, "0.91")
        self.lose(self.orca.save(self.edited))
        self.lose(self.orca.sync())
        self.assertFalse(self.orca.sync().lost)

    def test_another_spoolman_without_the_edited_spool(self):
        self.orca.edit(self.edited, FLOW, "0.91")
        self.orca.save(self.edited, notify=False)
        self.spoolman = self.another_server(((1, 1, 800.0),))
        self.lose(self.orca.sync())

    def test_another_spoolman_and_back_with_values_that_only_the_preset_has(self):
        self.orca.edit(self.edited, FLOW, "0.91", 0)
        self.orca.edit(self.edited, FLOW, "0.92", 1)
        self.orca.save(self.edited)
        first, self.spoolman = self.spoolman, self.another_server()
        self.lose(self.orca.sync())
        self.assertEqual(
            sorted(p.stem for p in self.files.glob("*.json")),
            ["Geeetech PLA Marble · 300 g", "Geeetech PLA Marble · 800 g"],
        )
        self.spoolman = first
        self.orca.sync()
        self.assertEqual(sorted(p.stem for p in self.files.glob("*.json")), [self.edited, self.sibling])
        self.assertEqual(first.patches, [])

    def test_the_same_shared_profile_on_another_spoolman(self):
        with self.shared_profile("Shared"):
            self.orca.edit("Shared", FLOW, "0.91")
            self.orca.save("Shared", notify=False)
            self.spoolman = self.another_server(((1, 1, 800.0), (4, 7, 300.0)), label="Shared")
            self.assertEqual(self.orca.sync().lost, ["Shared: Flow ratio"])
            self.assertEqual(self.spoolman.patches, [])

    def test_a_filament_id_used_again(self):
        self.orca.edit(self.edited, FLOW, "0.91")
        self.orca.save(self.edited, notify=False)
        for data in self.spoolman.data:
            data["filament"]["registered"] = "2026-03-03T03:03:03Z"
        self.lose(self.orca.sync())

    def test_a_spool_that_holds_another_filament_now(self):
        """The edit was made for the filament it had."""
        self.orca.edit(self.edited, FLOW, "0.91")
        self.orca.save(self.edited, notify=False)
        self.spoolman.data[1]["filament"].update(id=7, name="PLA Matte Red")
        self.orca.sync()
        self.assertEqual([fid for fid, _ in self.spoolman.patches], [1])
        self.assertEqual(
            sorted(p.stem for p in self.files.glob("*.json")), ["SUNLU PLA Matte Red · 300 g", self.sibling]
        )

    def add_spool(self, sid, fid):
        added = {**json.loads(json.dumps(self.spoolman.data[0])), "id": sid, "remaining_weight": 300.0}
        added["filament"]["id"] = fid
        self.spoolman.data.append(added)
        return added

    def save_late(self, orca=None):
        orca = orca or self.orca
        orca.edit(self.edited, FLOW, "0.91")
        orca.save(self.edited)
        orca.sync()
        return [fid for fid, _ in self.spoolman.patches]

    def test_a_name_that_passed_on_after_a_while(self):
        self.spoolman.data[1]["archived"] = True
        self.orca.sync()
        self.orca.sync()
        self.add_spool(9, 7)
        self.orca.sync()
        self.assertEqual(self.save_late(), [])

    def test_a_name_that_passed_on_to_the_same_filament(self):
        self.spoolman.data[1]["archived"] = True
        self.add_spool(9, 1)
        self.orca.sync()
        self.assertEqual(self.save_late(), [1])

    def test_a_setting_without_a_field_after_the_name_passed_on_to_the_same_filament(self):
        """It stays in the preset, as any local edit."""
        for notify in (True, False):
            with self.subTest(notify=notify):
                self.tearDown()
                self.setUp()
                self.spoolman.data[1]["archived"] = True
                self.add_spool(9, 1)
                self.orca.sync()
                self.orca.memory[self.edited]["filament_start_gcode"] = ["G1 X1"]
                self.orca.save(self.edited, notify=notify)
                self.orca.sync()
                preset = self.profile(self.edited)
                self.assertEqual((preset["filament_id"], preset["filament_start_gcode"]), ("SPOOLMAN_S9", ["G1 X1"]))

    def test_a_setting_without_a_field_from_before_the_name_passes_on(self):
        """The new spool's preset takes it over, unless it is of another filament."""
        for fid, kept in ((1, ["G1 X1"]), (7, None)):
            for notify in (True, False):
                for write in (None, 1, 2, 3):
                    with self.subTest(fid=fid, notify=notify, write=write):
                        self.tearDown()
                        self.setUp()
                        self.orca.memory[self.edited]["filament_start_gcode"] = ["G1 X1"]
                        self.orca.save(self.edited, notify=notify)
                        self.spoolman.data[1]["archived"] = True
                        self.add_spool(9, fid)
                        if write:
                            self.stop_sync(self.orca, write)
                        for _ in range(2):
                            self.orca.sync()
                        preset = self.profile(self.edited)
                        self.assertEqual(preset["filament_id"], "SPOOLMAN_S9")
                        self.assertEqual(preset.get("filament_start_gcode"), kept)

    def test_a_shared_profile_with_a_new_name_and_lead_after_a_stopped_sync(self):
        for write in (1, 2):
            with self.subTest(write=write):
                self.tearDown()
                self.setUp()
                with self.shared_profile("Shared") as (_, other, _):
                    other["extra"]["orca_profile"] = json.dumps("SHARED")
                    self.spoolman.data[0]["archived"] = True
                    self.stop_sync(self.orca, write, rename_live=lambda old, new: False, live=True)
                    self.orca.edit("Shared", FLOW, "0.95")
                    self.assertEqual(self.orca.save("Shared").lost, [])
                    self.assertEqual([fid for fid, _ in self.spoolman.patches], [7])

    def test_a_late_save_after_a_refused_rename(self):
        self.spoolman.data[1]["archived"] = True
        added = self.add_spool(9, 1)
        self.orca.sync()
        added["remaining_weight"] = 250.0
        syncer = self.orca.syncer()
        syncer.rename_live = lambda old, new: False
        self.assertEqual(syncer.sync(live=True).stale, 1)
        self.assertEqual(self.save_late(), [1])

    def test_the_last_spool_of_a_filament_archived(self):
        for notify in (True, False):
            with self.subTest(notify=notify):
                self.tearDown()
                self.setUp()
                self.orca.edit(self.edited, FLOW, "0.91")
                if not notify:
                    self.orca.save(self.edited, notify=False)
                for data in self.spoolman.data:
                    data["archived"] = True
                self.lose(self.orca.save(self.edited) if notify else self.orca.sync())

    def test_an_unsent_edit_when_presets_change_between_spools_and_filaments(self):
        make = self.syncer
        self.addCleanup(lambda: self.__dict__.pop("syncer", None))
        for per_spool in (True, False):
            with self.subTest(per_spool=per_spool):
                self.__dict__.pop("syncer", None)
                self.tearDown()
                self.setUp()
                mode = [per_spool]
                self.syncer = lambda mode=mode: vars(syncer := make()).update(per_spool=mode[0]) or syncer
                self.orca.sync()
                self.orca.restart()
                name = self.edited if per_spool else self.WHITE
                self.orca.edit(name, FLOW, "0.91")
                self.orca.save(name, notify=False)
                mode[0] = not per_spool
                self.orca.sync()
                self.assertEqual([fid for fid, _ in self.spoolman.patches], [1])
                self.assertFalse(self.orca.sync().changed)

    def test_an_unsent_edit_of_a_filament_that_joins_a_shared_profile(self):
        """It goes to everyone in it, like an edit saved just after joining."""
        with self.shared_profile("Shared") as (one, _, _):
            del one["extra"]["orca_profile"]
            self.orca.sync()
            self.orca.restart()
            self.orca.edit(self.WHITE, FLOW, "0.91")
            self.orca.save(self.WHITE, notify=False)
            one["extra"]["orca_profile"] = json.dumps("Shared")
            self.orca.sync()
            self.assertEqual([fid for fid, _ in self.spoolman.patches], [1, 7])

    def test_a_name_that_passed_on_twice(self):
        self.spoolman.data[1]["archived"] = True
        self.add_spool(9, 1)
        self.orca.sync()
        self.spoolman.data[2]["archived"] = True
        self.add_spool(12, 8)
        self.orca.sync()
        self.assertEqual(self.save_late(), [])

    def test_a_name_that_came_back(self):
        self.spoolman.data[1]["archived"] = True
        added = self.add_spool(9, 7)
        self.orca.sync()
        added["archived"], self.spoolman.data[1]["archived"] = True, False
        self.orca.sync()
        self.assertEqual(self.save_late(), [1])

    def test_a_name_that_passed_on_while_two_windows_are_open(self):
        second = OrcaSlicer(self)
        self.name_passes_on()
        self.assertEqual(self.save_late(second), [])

    def test_a_late_save_does_not_freeze_the_colour_of_another_filament(self):
        with self.shared_profile("Shared") as (one, other, _):
            one["color_hex"], other["color_hex"] = "111111", "777777"
            self.orca.sync()
            self.orca.restart()
            self.spoolman.data[0]["archived"] = True
            self.orca.sync()
            self.orca.edit("Shared", FLOW, "0.95")
            self.orca.save("Shared")
            self.orca.sync()
            self.assertEqual([fid for fid, _ in self.spoolman.patches], [7])
            self.assertEqual(self.profile("Shared")["default_filament_colour"], ["#777777"])

    def test_a_save_after_everyone_left_the_shared_profile(self):
        with self.shared_profile("Shared") as (_, _, part):
            part()
            self.orca.edit("Shared", FLOW, "0.91")
            for report in (self.orca.save("Shared"), self.orca.sync()):
                self.assertEqual((report.lost, self.spoolman.patches), (["Shared: Flow ratio"], []))

    def test_a_save_that_cannot_ask_who_shares_the_profile(self):
        before = self.state.read_text(encoding="utf-8")
        self.orca.edit(self.edited, FLOW, "0.91")
        with (
            mock.patch.object(self.spoolman, "spools", side_effect=SpoolmanError("down")),
            self.assertRaises(SpoolmanError),
        ):
            self.orca.save(self.edited)
        self.assertEqual((self.state.read_text(encoding="utf-8"), self.spoolman.patches), (before, []))
        self.orca.sync()
        self.assertEqual(self.in_spoolman(), "0.91")

    def test_a_save_without_an_edit_asks_only_for_the_fields(self):
        asked, request = [], self.spoolman.request

        def counted(method, path, body=None):
            asked.append(path)
            return request(method, path, body)

        with mock.patch.object(self.spoolman, "request", counted):
            self.orca.save(self.edited)
        self.assertEqual(asked, ["/api/v1/field/filament"])

    def test_an_unsent_edit_of_an_archived_spool(self):
        self.orca.edit(self.edited, FLOW, "0.91")
        self.orca.save(self.edited, notify=False)
        self.spoolman.data[1]["archived"] = True
        self.orca.sync()
        self.assertEqual([fid for fid, _ in self.spoolman.patches], [1])
        self.assertTrue(same_setting(self.profile(self.sibling)[FLOW], "0.91"))

    def test_another_filament_after_a_stopped_sync(self):
        def takes_the_name():
            self.spoolman.data[1]["archived"] = True
            self.add_spool(9, 7)

        def switches():
            self.spoolman = self.another_server()

        for change, wrong in ((takes_the_name, {7}), (switches, {1, 2})):
            for after in (True, False):
                for write in range(1, 5):
                    with self.subTest(change=change.__name__, after=after, write=write):
                        self.tearDown()
                        self.setUp()
                        self.orca.edit(self.edited, FLOW, "0.91")
                        self.orca.save(self.edited, notify=False)
                        change()
                        self.stop_sync(self.orca, write, after)
                        self.orca.save(self.edited)
                        self.orca.sync()
                        self.orca.restart()
                        self.orca.sync()
                        self.assertFalse(wrong & {fid for fid, _ in self.spoolman.patches})
                        self.assertFalse(self.orca.sync().changed)

    def state_of_an_earlier_version(self):
        state = json.loads(self.state.read_text(encoding="utf-8"))
        for entry in state.values():
            del entry["meant_for"]
        self.state.write_text(json.dumps(state), encoding="utf-8")

    def test_state_of_an_earlier_version_knows_no_times(self):
        self.orca.edit(self.edited, FLOW, "0.91")
        self.state_of_an_earlier_version()
        self.orca.save(self.edited)
        self.assertEqual(self.in_spoolman(), "0.91")

    def test_state_of_an_earlier_version_and_another_spoolman_without_the_edited_spool(self):
        """Its filament number may be another filament there, and nothing in that state tells."""
        self.orca.edit(self.edited, FLOW, "0.91")
        self.orca.save(self.edited, notify=False)
        self.state_of_an_earlier_version()
        self.spoolman = self.another_server(((1, 1, 800.0),))
        self.lose(self.orca.sync())

    def test_an_unsent_edit_survives_another_address_of_the_same_spoolman(self):
        for url in ("http://spoolman.test/", "http://me:secret@spoolman.test", "https://spoolman.test"):
            with self.subTest(url=url):
                self.tearDown()
                self.setUp()
                self.orca.edit(self.edited, FLOW, "0.91")
                self.orca.save(self.edited, notify=False)
                self.spoolman.url = url
                self.orca.sync()
                self.assertEqual(self.in_spoolman(), "0.91")

    def test_a_shared_edit_that_failed_halfway_when_the_edited_spool_goes(self):
        """Every filament of the profile gets it, or the sync says which one didn't."""
        one, other = (spool["filament"] for spool in self.spoolman.data)
        other.update(id=7, name="PLA Matte Red")
        for data in (one, other):
            data["extra"]["orca_profile"] = json.dumps("Shared")
        self.spoolman.data.append({**json.loads(json.dumps(self.spoolman.data[0])), "id": 9, "remaining_weight": 100})
        self.orca.sync()
        self.orca.restart()
        write = self.spoolman.set_filament_extra

        def fails_for_7(fid, extra):
            if fid == 7:
                raise SpoolmanError("HTTP 500")
            write(fid, extra)

        self.orca.edit(self.sibling, FLOW, "0.91")
        with mock.patch.object(self.spoolman, "set_filament_extra", fails_for_7), self.assertRaises(SpoolmanError):
            self.orca.save(self.sibling)
        self.spoolman.data[0]["archived"] = True
        report = self.orca.sync()
        reached = {s["filament"]["id"] for s in self.spoolman.data if s["filament"]["extra"].get("orca_" + FLOW)}
        self.assertTrue(reached == {1, 7} or "PLA Matte Red" in report.summary(), report.summary())

    def test_the_users_own_preset_under_a_plugin_name(self):
        """It is neither sent nor changed, also when it has a value the plugin has replaced."""
        self.set_in_spoolman("0.93")
        self.orca.sync()
        for value in ("0.98", "0.95"):
            for in_root in (False, True):
                with self.subTest(value=value, in_root=in_root):
                    self.orca.edit(self.edited, FLOW, value)
                    mine = {**self.orca.memory[self.edited], "filament_id": "Pmine"}
                    path = (self.profiles if in_root else self.files) / f"{self.edited}.json"
                    path.write_text(json.dumps(mine), encoding="utf-8")
                    before = path.read_bytes()
                    self.orca.syncer().push_saved(self.edited)
                    self.assertEqual((path.read_bytes(), self.spoolman.patches), (before, []))

    def test_a_save_while_the_plugin_puts_an_old_value_right(self):
        self.set_in_spoolman("0.93")
        self.orca.sync()
        self.orca.save(self.edited, notify=False)  # brings 0.98 back
        syncer = self.orca.syncer()
        save_state = syncer.save_state

        def saved_meanwhile(state):
            save_state(state)
            self.orca.memory[self.edited]["filament_cost"] = ["33"]
            self.orca.edit(self.edited, SPEED, "15")
            self.orca.save(self.edited, notify=False)

        syncer.save_state = saved_meanwhile
        syncer.push_saved(self.edited)
        self.assertEqual(self.profile(self.edited)["filament_cost"], ["33"])
        self.assert_file(self.edited, "0.93")
        self.orca.syncer().push_saved(self.edited)
        self.assertEqual((self.in_spoolman(), self.in_spoolman(SPEED)), ("0.93", "15.0"))

    def test_an_old_value_is_not_put_right_in_another_spools_preset(self):
        """Another window's sync has given the name to another spool meanwhile."""
        self.set_in_spoolman("0.93")
        self.orca.sync()
        self.orca.save(self.edited, notify=False)  # brings 0.98 back
        syncer = self.orca.syncer()
        save_state = syncer.save_state
        path = self.files / f"{self.edited}.json"

        def given_away(state):
            save_state(state)
            path.write_text(json.dumps({**self.profile(self.edited), "filament_id": "SPOOLMAN_S9"}), encoding="utf-8")

        syncer.save_state = given_away
        syncer.push_saved(self.edited)
        self.assertEqual(self.profile(self.edited)["filament_id"], "SPOOLMAN_S9")
        self.assert_file(self.edited, "0.98")

    def test_the_value_a_stopped_sync_replaces_is_no_other_window(self):
        state = json.loads(self.state.read_text(encoding="utf-8"))
        for entry in state.values():
            del entry["sessions"][""]  # of the first sync, before this OrcaSlicer
        self.state.write_text(json.dumps(state), encoding="utf-8")
        self.orca.edit(self.edited, FLOW, "0.96")
        self.orca.save(self.edited)
        self.set_in_spoolman("0.98")
        self.orca.sync()
        self.set_in_spoolman("0.93")
        with contextlib.suppress(OSError):
            self.stop_sync(self.orca, 2, after=False, error=OSError("disk full"))
        self.orca.edit(self.edited, FLOW, "0.98", 0)
        self.orca.save(self.edited, notify=False)
        self.assertEqual(self.orca.sync().unsure, [])
        self.assertEqual(self.in_spoolman(), "0.98")

    def test_two_windows_save_within_a_second(self):
        """The first window's event finds what the second one wrote."""
        self.set_in_spoolman("0.93")
        self.orca.sync()
        self.orca.restart()
        second = OrcaSlicer(self)
        self.orca.save(self.edited, notify=False)
        second.edit(self.edited, FLOW, "0.95", 0)
        second.save(self.edited, notify=False)
        self.orca.syncer().push_saved(self.edited)
        second.syncer().push_saved(self.edited)
        self.set_in_spoolman("0.90")
        second.sync()
        for _ in range(2):
            self.orca.save(self.edited)
            self.assertEqual((self.in_spoolman(), self.spoolman.patches), ("0.90", []))
            self.assert_file(self.edited, "0.90")

    def test_back_to_the_old_value_after_two_windows_saved_within_a_second(self):
        for sync_first in (False, True):
            with self.subTest(sync_first=sync_first):
                self.tearDown()
                self.setUp()
                self.set_in_spoolman("0.93")
                self.orca.sync()
                self.orca.restart()
                second = OrcaSlicer(self)
                self.orca.save(self.edited, notify=False)
                second.edit(self.edited, FLOW, "0.95")
                second.save(self.edited, notify=False)
                self.orca.syncer().push_saved(self.edited)
                second.syncer().push_saved(self.edited)
                second.edit(self.edited, FLOW, "0.96")
                second.save(self.edited)
                self.assertEqual(self.in_spoolman(), "0.96")
                second.edit(self.edited, FLOW, "0.93")
                second.save(self.edited, notify=not sync_first)
                second.sync()
                self.assertEqual(self.in_spoolman(), "0.93")
                self.assert_file(self.edited, "0.93")

    def test_straight_back_to_the_old_value_after_two_windows_saved_within_a_second(self):
        for event_first in (True, False):
            for sync_first in (False, True):
                with self.subTest(event_first=event_first, sync_first=sync_first):
                    self.tearDown()
                    self.setUp()
                    self.set_in_spoolman("0.93")
                    self.orca.sync()
                    self.orca.restart()
                    second = OrcaSlicer(self)
                    self.orca.save(self.edited, notify=False)
                    second.edit(self.edited, FLOW, "0.95")
                    second.save(self.edited, notify=False)
                    self.orca.syncer().push_saved(self.edited)
                    if event_first:
                        second.syncer().push_saved(self.edited)
                    else:
                        second.sync()
                    second.edit(self.edited, FLOW, "0.93")
                    second.save(self.edited, notify=not sync_first)
                    second.sync()
                    self.assertEqual(self.in_spoolman(), "0.93")
                    self.assert_file(self.edited, "0.93")

    def test_random_sequences(self):
        """Only an edit in OrcaSlicer or a change in Spoolman changes a value, and one sync settles."""
        values = ["0.91", "0.92", "0.93", "0.94"]
        steps = (
            ["edit"] * 3
            + ["save"] * 3
            + ["late"] * 2
            + ["sync"] * 3
            + ["spoolman"] * 2
            + ["restart", "close", "unseen", "archive", "printer", "stopped", "unsaved"]
        )
        for seed in SEEDS:
            self.tearDown()
            self.setUp()
            rng = random.Random(seed)
            windows, done = [self.orca], []
            # Not both: a save missed by the plugin, of a spool back from the archive, in a second window
            # can still be taken for an edit.
            if two_windows := rng.random() < 0.5:
                windows.append(OrcaSlicer(self))
            if rng.random() < 0.5:
                self.set_in_spoolman("0.93")
                self.orca.sync()
            for _ in range(14):
                orca, step = rng.choice(windows), rng.choice([s for s in steps if s != "archive" or not two_windows])
                name = rng.choice(sorted(orca.memory))
                before, touched = self.in_spoolman(), False
                if step == "edit":
                    old = list(orca.memory[name][FLOW])
                    orca.edit(name, FLOW, rng.choice(values), *rng.choice([(), (0,), (1,), (0, 1)]))
                    touched = old != orca.memory[name][FLOW]
                    orca.save(name)
                elif step == "save":
                    orca.save(name)
                elif step == "late":  # a sync runs before the event of a save
                    orca.save(name, notify=False)
                    rng.choice(windows).sync()
                    orca.syncer().push_saved(name)
                elif step == "spoolman":
                    self.set_in_spoolman(rng.choice(values))
                    before = self.in_spoolman()
                elif step == "restart":
                    orca.restart()
                elif step == "close":
                    orca.save(name, notify=False)
                    orca.restart()
                elif step == "unseen":  # a sync before the plugin has looked at the window
                    orca.start()
                    rng.choice(windows).sync()
                    if name in orca.memory and rng.random() < 0.5:
                        orca.save(name, notify=False)
                        rng.choice([orca.sync, lambda orca=orca, name=name: orca.syncer().push_saved(name)])()
                    orca.syncer().opened()
                elif step == "stopped":  # not at the first save: what was sent before it is sent again
                    write = rng.randint(1, 4)
                    self.stop_sync(orca, write, after=write == 1 or rng.random() < 0.5)
                    orca.restart()
                elif step == "unsaved":
                    with contextlib.suppress(OSError):
                        self.stop_sync(orca, rng.randint(2, 4), after=False, error=OSError("disk full"))
                elif step == "archive":
                    self.spoolman.data[1]["archived"] = not self.spoolman.data[1]["archived"]
                    orca.sync()
                elif step == "printer":
                    variants = 1 if "," in self.profile_values[FLOW] else SIX
                    self.profile_values[FLOW] = ",".join(["0.98"] * variants)
                    orca.sync()
                else:
                    orca.sync()
                done.append((step, windows.index(orca), name[-5:], self.in_spoolman()))
                with self.subTest(seed=seed, steps=done):
                    if not touched:
                        self.assertEqual(self.in_spoolman(), before)
                    if step in ("sync", "archive", "printer"):
                        patches = list(self.spoolman.patches)
                        self.assertFalse(orca.sync().changed)
                        self.assertEqual(self.spoolman.patches, patches)
