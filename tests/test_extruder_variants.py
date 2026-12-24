"""Presets with one value per extruder variant (nozzle type), as OrcaSlicer's library profiles have them.

The fixture is a preset file OrcaSlicer 2.5.4 wrote after only one setting, which has no Spoolman field,
was changed: every other setting comes back as it was, but as a list.
"""

import json
import random
import time
from unittest import mock

from spoolman_for_orcaslicer.catalog import Catalog
from spoolman_for_orcaslicer.spoolman import SpoolmanError
from spoolman_for_orcaslicer.sync import Syncer
from spoolman_for_orcaslicer.values import same_setting

from .helpers import Base, FakeSpoolman, filament, spool, system
from .real_spoolman import FIXTURES

ORCA = json.loads((FIXTURES / "orcaslicer-2.5.4-preset.json").read_text(encoding="utf-8"))
SIX = 6
SEEDS = range(40)
SWITCHES = ("enable_pressure_advance", "filament_wipe", "filament_retract_when_changing_layer")


class VariantsBase(Base):
    """Two spools of one filament."""

    def setUp(self):
        super().setUp()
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
        del config["filament_start_gcode"]  # the fixture leaves G-code out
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
        OrcaSlicer.started += 1
        self.session = f"run {OrcaSlicer.started}"
        self.load()
        self.syncer().opened()

    def syncer(self):
        syncer = self.test.syncer()
        syncer.session = self.session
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
        syncer.session = self.orca.session if self.orca else "installed"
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
        self.syncer().sync()
        self.syncer().loaded([self.edited])
        self.orca.load()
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
            (["0.95", *["0.98"] * 5], None, "0.95"),  # an edit it never sent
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
                self.assert_file(self.sibling, pushed)

    def test_an_upgraded_list_gives_way_to_the_next_change_in_spoolman(self):
        self.set_in_spoolman("0.93")
        self.syncer().sync()
        self.forget_new_state()
        self.orca.save(self.edited, notify=False)  # 0.98 for every variant
        self.orca.restart()
        self.assertEqual(self.syncer().sync().kept, [f"{self.edited}: Flow ratio"])
        self.assertEqual(self.syncer().sync().kept, [])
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

    def test_an_edit_of_an_archived_spools_preset_is_not_sent_later(self):
        self.spoolman.data[1]["archived"] = True
        self.syncer().sync()
        self.orca.edit(self.edited, FLOW, "0.95")
        self.assertEqual(self.orca.save(self.edited).pushed, [])
        self.spoolman.data[1]["archived"] = False
        self.set_in_spoolman("0.93")
        self.syncer().sync()
        self.orca.save(self.edited)
        self.assertEqual(self.in_spoolman(), "0.93")

    def test_a_preset_that_cannot_be_read_at_the_start_leaves_the_others(self):
        self.orca.edit(self.edited, FLOW, "0.95", 0)
        self.orca.save(self.edited, notify=False)
        state = json.loads(self.state.read_text(encoding="utf-8"))
        self.state.write_text(json.dumps({"spool:0": {"name": "../../x"}, **state}), encoding="utf-8")
        self.orca.restart()
        state = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertEqual(list(state["spool:4"]["pending"]), [FLOW])

    def test_a_closed_orcaslicer_is_forgotten(self):
        self.syncer().sync()
        with mock.patch("spoolman_for_orcaslicer.edits.time.time", return_value=time.time() + 31 * 86400):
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

    def test_the_old_value_set_on_purpose_while_spoolman_is_down(self):
        self.orca.edit(self.edited, FLOW, "0.95")
        self.orca.save(self.edited)
        self.set_in_spoolman("0.93")
        self.syncer().sync()
        self.orca.restart()
        self.orca.edit(self.edited, FLOW, "0.95")
        down = mock.patch.object(FakeSpoolman, "fields", side_effect=SpoolmanError("down"))
        with down, self.assertRaises(SpoolmanError):
            self.orca.save(self.edited)
        self.orca.restart()
        self.syncer().sync()
        self.assertEqual(self.in_spoolman(), "0.95")

    def test_random_sequences(self):
        """Only an edit in OrcaSlicer or a change in Spoolman changes a value, and one sync settles."""
        values = ["0.91", "0.92", "0.93", "0.94"]
        steps = (
            ["edit"] * 3 + ["save"] * 3 + ["sync"] * 3 + ["spoolman"] * 2 + ["restart", "close", "archive", "printer"]
        )
        for seed in SEEDS:
            self.tearDown()
            self.setUp()
            rng = random.Random(seed)
            windows, done = [self.orca, OrcaSlicer(self)], []
            for _ in range(14):
                orca, step = rng.choice(windows), rng.choice(steps)
                name = rng.choice(sorted(orca.memory))
                before, touched = self.in_spoolman(), False
                if step == "edit":
                    old = list(orca.memory[name][FLOW])
                    orca.edit(name, FLOW, rng.choice(values), *rng.choice([(), (0,), (1,), (0, 1)]))
                    touched = old != orca.memory[name][FLOW]
                    orca.save(name)
                elif step == "save":
                    orca.save(name)
                elif step == "spoolman":
                    self.set_in_spoolman(rng.choice(values))
                    before = self.in_spoolman()
                elif step == "restart":
                    orca.restart()
                elif step == "close":
                    orca.save(name, notify=False)
                    orca.restart()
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
