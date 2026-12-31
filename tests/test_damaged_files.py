"""Files a crash or a power loss left damaged, and Spoolman data no preset can be made from."""

import json
import os
import unittest
from pathlib import Path
from unittest import mock

from spoolman_for_orcaslicer.catalog import Catalog
from spoolman_for_orcaslicer.presets import read_preset, save_preset, write_info
from spoolman_for_orcaslicer.sync import Syncer

from .helpers import Base, FakeSpoolman, catalog, filament, unreadable

GCODE = ["; my own start"]
DAMAGED = {
    "NUL bytes": b"\0" * 500,
    "empty": b"",
    "cut off": b'{"spool:1": {"na',
    "a list": b"[]",
    "an entry that is text": b'{"spool:1": "x"}',
    "a name that is a number": b'{"spool:1": {"name": 5, "built": {}}}',
    "a preset that is a list": b'{"spool:1": {"name": "x", "built": []}}',
}


class Damaged(Base):
    NAME = "SUNLU PLA Black · 500 g"

    def setUp(self):
        super().setUp()
        self.spoolman = FakeSpoolman([filament(1, "SUNLU", "Black", "PLA"), filament(2, "SUNLU", "Red", "PLA")])
        self.weigh(500.0)

    def weigh(self, grams):
        self.spoolman.data[0]["remaining_weight"] = grams

    def syncer(self, per_spool=True, **options):
        return Syncer(self.spoolman, catalog(), self.profiles, self.state, per_spool=per_spool, **options)

    def edit(self, name=NAME, **settings):
        path = self.files / f"{name}.json"
        path.write_text(json.dumps({**self.profile(name), **settings}), encoding="utf-8")

    def presets(self):
        return sorted(p.stem for p in self.files.glob("*.json"))


class DamagedState(Damaged):
    def test_settings_changed_in_orcaslicer_stay(self):
        for label, raw in DAMAGED.items():
            with self.subTest(label):
                self.tearDown()
                self.setUp()
                self.syncer().sync()
                self.edit(filament_start_gcode=GCODE)
                self.state.write_bytes(raw)
                report = self.syncer().sync()
                self.assertEqual(self.profile(self.NAME)["filament_start_gcode"], GCODE)
                self.assertIn("damaged", "".join(report.errors))
                self.assertFalse(report.changed or report.unsent)
                # From here on all is as before: the edit stays, and nothing more is said about it.
                self.spoolman.data[0]["filament"]["density"] = 1.3
                report = self.syncer().sync()
                self.assertEqual((report.errors, report.updated), ([], [self.NAME]))
                self.assertEqual(self.profile(self.NAME)["filament_start_gcode"], GCODE)

    def test_a_preset_with_older_grams_in_its_name_is_found(self):
        for live in (False, True):
            with self.subTest(live=live):
                self.tearDown()
                self.setUp()
                self.syncer().sync()
                self.edit(filament_start_gcode=GCODE)
                self.weigh(450.0)
                self.state.write_bytes(b"\0" * 500)
                self.syncer(rename_live=lambda old, new: True).sync(live=live)
                name = "SUNLU PLA Black · 450 g" if live else self.NAME
                self.assertEqual(self.presets(), [name, "SUNLU PLA Red"])
                self.assertEqual(self.profile(name)["filament_start_gcode"], GCODE)

    def test_a_shared_profile_is_found(self):
        for f in self.spoolman.data:
            f["filament"]["extra"]["orca_profile"] = '"My PLA"'
        self.syncer(per_spool=False).sync()
        self.edit("My PLA", filament_start_gcode=GCODE)
        self.state.write_bytes(b"")
        self.syncer(per_spool=False).sync()
        self.assertEqual(self.profile("My PLA")["filament_start_gcode"], GCODE)

    def test_a_synced_setting_that_differs_stays_and_is_named(self):
        self.syncer().sync()
        self.edit(filament_flow_ratio=["0.91"])
        self.state.write_bytes(b"\0")
        report = self.syncer().sync()
        self.assertEqual(report.unsure, [f"{self.NAME}: Flow ratio"])
        self.assertEqual(self.profile(self.NAME)["filament_flow_ratio"], ["0.91"])
        self.assertEqual(self.spoolman.patches, [])

    def test_vendor_and_colour_are_spoolmans(self):
        self.syncer().sync()
        self.edit(filament_vendor=["X\nM104 S999"])
        self.spoolman.data[0]["filament"]["color_hex"] = "112233"
        self.state.write_bytes(b"\0")
        self.syncer().sync()
        preset = self.profile(self.NAME)
        self.assertEqual((preset["filament_vendor"], preset["default_filament_colour"]), (["SUNLU"], ["#112233"]))

    def test_a_copy_the_user_saved_under_another_name_is_left_alone(self):
        self.syncer().sync()
        mine = {**self.profile(self.NAME), "name": "Mine", "filament_start_gcode": GCODE}
        path = self.files / "Mine.json"
        path.write_text(json.dumps(mine), encoding="utf-8")
        self.state.write_bytes(b"\0")
        self.syncer().sync()
        self.assertEqual(self.profile("Mine"), mine)
        self.assertNotEqual(self.profile(self.NAME)["filament_start_gcode"], GCODE)

    def test_a_spool_renamed_since_gets_a_new_preset_and_keeps_the_old_file(self):
        self.syncer().sync()
        self.edit(filament_start_gcode=GCODE)
        self.spoolman.data[0]["filament"]["name"] = "Night"
        self.state.write_bytes(b"\0")
        self.assertEqual(self.syncer().sync().created, ["SUNLU PLA Night · 500 g"])
        self.assertEqual(self.profile(self.NAME)["filament_start_gcode"], GCODE)

    def test_a_copy_with_other_grams_in_its_name_is_left_alone(self):
        for grams, per_spool in ((500.0, True), (450.0, True), (500.0, False)):
            for live in (False, True):
                with self.subTest(grams=grams, per_spool=per_spool, live=live):
                    self.tearDown()
                    self.setUp()
                    self.syncer(per_spool).sync()
                    name = self.NAME if per_spool else "SUNLU Black"
                    copy_name = f"SUNLU {'PLA ' if per_spool else ''}Black · 1000 g"
                    self.edit(name, filament_start_gcode=GCODE)
                    mine = {**self.profile(name), "name": copy_name, "filament_start_gcode": ["; copy"]}
                    path = self.files / f"{copy_name}.json"
                    path.write_text(json.dumps(mine), encoding="utf-8")
                    os.utime(path, (path.stat().st_mtime + 60,) * 2)
                    self.weigh(grams)
                    self.state.write_bytes(b"\0")
                    self.syncer(per_spool, rename_live=lambda old, new: True).sync(live=live)
                    self.assertEqual(self.profile(copy_name), mine)
                    self.assertEqual(self.profile(name)["filament_start_gcode"], GCODE)

    def test_the_preset_with_the_name_it_gets_now_wins(self):
        self.syncer().sync()
        self.edit(filament_start_gcode=GCODE)
        other = "SUNLU PLA Black #1 · 500 g"
        (self.files / f"{other}.json").write_text(json.dumps({**self.profile(self.NAME), "name": other}))
        self.state.write_bytes(b"\0")
        self.assertFalse(self.syncer().sync().changed)
        self.assertEqual(self.profile(self.NAME)["filament_start_gcode"], GCODE)

    def test_a_shared_profile_whose_first_filament_is_gone_is_found(self):
        for f in self.spoolman.data:
            f["filament"]["extra"]["orca_profile"] = '"My PLA"'
        self.syncer(per_spool=False).sync()
        self.edit("My PLA", filament_start_gcode=GCODE, filament_flow_ratio=["0.91"])
        self.spoolman.data[0]["archived"] = True
        self.state.write_bytes(b"\0")
        report = self.syncer(per_spool=False).sync()
        preset = self.profile("My PLA")
        self.assertEqual((preset["filament_start_gcode"], preset["filament_id"]), (GCODE, "SPOOLMAN_2"))
        self.assertEqual(report.unsure, ["My PLA: Flow ratio"])
        self.assertEqual(preset["filament_flow_ratio"], ["0.91"])

    def test_a_shared_profile_does_not_take_another_filaments_preset(self):
        self.spoolman = FakeSpoolman(
            [filament(i, "SUNLU", n, "PLA") for i, n in enumerate(("Black", "Red", "Blue"), 1)]
        )
        self.syncer(per_spool=False).sync()
        self.edit("SUNLU Black", filament_start_gcode=GCODE)
        for s in self.spoolman.data[1:]:
            s["filament"]["extra"]["orca_profile"] = '"SUNLU Black"'
        self.state.write_bytes(b"\0")
        for _ in range(2):
            self.syncer(per_spool=False).sync()
        ids = {n: self.profile(n)["filament_id"] for n in ("SUNLU Black", "SUNLU Black #2")}
        self.assertEqual(ids, {"SUNLU Black": "SPOOLMAN_1", "SUNLU Black #2": "SPOOLMAN_2"})
        self.assertEqual(self.profile("SUNLU Black")["filament_start_gcode"], GCODE)

    def test_loading_presets_does_not_hide_the_damage(self):
        self.syncer().sync()
        self.state.write_bytes(b"\0")
        self.syncer().loaded({}, {})
        self.assertEqual(self.state.read_bytes(), b"\0")

    def test_an_edit_waits_for_a_filament_orcaslicer_has_no_profile_for(self):
        self.syncer().sync()
        self.edit(filament_start_gcode=GCODE, filament_flow_ratio=["0.91"])
        self.state.write_bytes(b"\0")
        syncer = self.syncer()
        syncer.catalog = Catalog([], dict)
        report = syncer.sync()
        self.assertEqual(len(report.errors), 3)  # the damaged state, and a line for each spool
        self.assertIn("Flow ratio", report.unsure[0])
        self.syncer().sync()
        self.assertEqual(self.profile(self.NAME)["filament_flow_ratio"], ["0.91"])
        self.assertEqual(self.profile(self.NAME)["filament_start_gcode"], GCODE)

    def test_only_a_locked_file_that_may_be_a_spools_preset_stops_the_recovery(self):
        self.syncer().sync()
        self.edit(filament_start_gcode=GCODE)
        for name in ("Mine", "SUNLU PLA Black copy · 500 g"):
            (self.files / f"{name}.json").write_text('{"filament_id": "P123"}', encoding="utf-8")
        self.weigh(450.0)
        self.state.write_bytes(b"\0")
        with unreadable(f"{self.NAME}.json"), self.assertRaisesRegex(PermissionError, self.NAME):
            self.syncer().sync()
        self.assertEqual(self.state.read_bytes(), b"\0")
        for name in ("Mine", "SUNLU PLA Black copy · 500 g"):
            with self.subTest(name=name), unreadable(f"{name}.json"):
                self.state.write_bytes(b"\0")
                self.assertEqual(len(self.syncer().sync().errors), 1)  # the damaged state
                self.assertEqual(self.profile(self.NAME)["filament_start_gcode"], GCODE)

    def test_a_locked_state_file_still_stops_the_sync(self):
        self.syncer().sync()
        with unreadable(self.state.name), self.assertRaises(PermissionError):
            self.syncer().sync()


class DamagedPreset(Damaged):
    def test_an_empty_one_is_written_again(self):
        for folder in (self.files, self.profiles):
            for raw in (b"", b"\0" * 300, b" \r\n"):
                with self.subTest(folder=folder.name, raw=raw[:1]):
                    self.syncer().sync()
                    (folder / f"{self.NAME}.json").write_bytes(raw)
                    self.assertEqual(self.syncer().sync().errors, [])
                    self.assertEqual(self.profile(self.NAME)["filament_id"], "SPOOLMAN_S1")
                    self.assertEqual(self.syncer().sync().summary(), "Your Spoolman presets are up to date.")

    def test_one_with_any_content_is_left_alone(self):
        for folder in (self.files, self.profiles):
            for raw in (b'{"name": "a hand edit",', b"\0" * 300 + b"x", b"[]"):
                with self.subTest(folder=folder.name, raw=raw[-5:]):
                    self.tearDown()
                    self.setUp()
                    self.syncer().sync()
                    path = (self.files if folder.name == "base" else self.profiles) / f"{self.NAME}.json"
                    path.write_bytes(raw)
                    errors = self.syncer().sync().errors
                    self.assertEqual(len(errors), 1)
                    self.assertIn(f"{path.name} can't be read", errors[0])
                    self.assertEqual(path.read_bytes(), raw)

    def test_a_preset_locked_while_its_stray_copy_is_moved_stops_no_other(self):
        self.syncer().sync()
        path = self.files / f"{self.NAME}.json"
        stray = self.profiles / path.name
        stray.write_bytes(path.read_bytes())
        self.spoolman.data[1]["filament"]["density"] = 1.3
        with unreadable(path.name, reads_before=2):
            self.assertEqual(self.syncer().sync().updated, ["SUNLU PLA Red"])
        self.assertTrue(stray.exists() and path.exists())
        self.assertEqual(self.syncer().sync().errors, [])
        self.assertFalse(stray.exists())

    def test_an_empty_one_does_not_replace_a_good_copy_in_the_folder_root(self):
        self.syncer().sync()
        path = self.files / f"{self.NAME}.json"
        self.edit(filament_start_gcode=GCODE)
        path.rename(self.profiles / path.name)
        path.write_bytes(b"")
        os.utime(path, (path.stat().st_mtime + 60,) * 2)
        self.syncer().sync()
        self.assertEqual(self.profile(self.NAME)["filament_start_gcode"], GCODE)

    def test_a_preset_of_the_users_is_still_called_one(self):
        self.files.mkdir(parents=True)
        path = self.files / f"{self.NAME}.json"
        path.write_text('{"filament_id": "P123"}', encoding="utf-8")
        self.assertIn("is a preset of yours", self.syncer().sync().errors[0])


class Flushed(Damaged):
    def test_every_file_is_on_disk_before_it_replaces_the_old_one(self):
        flushed, replaced = [], []
        fsync, replace = os.fsync, Path.replace

        def noted_fsync(fd):
            flushed.append(os.fstat(fd).st_ino)
            fsync(fd)

        def noted_replace(tmp, target):
            replaced.append((Path(target).suffix, tmp.stat().st_ino in flushed))
            return replace(tmp, target)

        with mock.patch.object(os, "fsync", noted_fsync), mock.patch.object(Path, "replace", noted_replace):
            self.syncer().sync()
            path = self.files / f"{self.NAME}.json"
            write_info(path.with_suffix(".info"), {"setting_id": "PCLOUD"})
            stray = self.profiles / "Stray.json"
            save_preset(stray, {**read_preset(path), "name": "Stray"})
            self.syncer().sync()  # copies the stray preset into base/
        self.assertTrue((self.files / "Stray.json").exists())
        self.assertEqual({suffix for suffix, _ in replaced}, {".json", ".info"})
        self.assertTrue(all(on_disk for _, on_disk in replaced), replaced)


class SpoolmanText(Damaged):
    def test_no_line_break_reaches_a_preset(self):
        spoolmans = self.spoolman.data[0]["filament"]
        spoolmans["vendor"]["name"] = "X\r\nM104 S999\x0b\x85\u2028Y"
        spoolmans["extra"] = {
            "orca_nozzle_temperature": json.dumps("215\nM104 S999"),
            "orca_filament_flow_ratio": json.dumps(["0.98\nM104 S999", "0.9"]),
            "orca_filament_notes": json.dumps("two\nlines"),
        }
        self.assertEqual(self.syncer().sync().errors, [])
        preset = self.profile(self.presets()[-1])
        self.assertEqual(preset["filament_vendor"], ["X M104 S999 Y"])
        broken = [k for k, v in preset.items() if isinstance(v, list) and any(len(x.splitlines()) > 1 for x in v)]
        self.assertEqual(broken, ["filament_notes"])  # those line breaks are the user's own

    def test_a_colour_is_hex_digits_only(self):
        for colour, expected in (("ff0000", ["#FF0000"]), ("11223344", ["#112233"]), ("1\nM104", None), ("red", None)):
            with self.subTest(colour=colour):
                self.tearDown()
                self.setUp()
                self.spoolman.data[0]["filament"]["color_hex"] = colour
                self.syncer().sync()
                self.assertEqual(self.profile(self.NAME).get("default_filament_colour"), expected)

    def test_a_spool_whose_name_no_file_can_have_stops_no_other(self):
        self.weigh(1e250)
        report = self.syncer().sync()
        self.assertEqual(report.created, ["SUNLU PLA Red"])
        self.assertEqual(len(report.errors), 1)
        self.assertIn("remaining weight", report.errors[0])
        self.assertLess(len(report.errors[0]), 300)
        self.weigh(500.0)
        self.assertEqual(self.syncer().sync().created, [self.NAME])

    def test_a_weight_that_turns_absurd_keeps_the_preset(self):
        self.syncer().sync()
        self.edit(filament_start_gcode=GCODE)
        self.weigh(1e250)
        self.assertEqual(len(self.syncer().sync().errors), 1)
        self.weigh(500.0)
        self.assertEqual(self.syncer().sync().errors, [])
        self.assertEqual(self.profile(self.NAME)["filament_start_gcode"], GCODE)


if __name__ == "__main__":
    unittest.main()
