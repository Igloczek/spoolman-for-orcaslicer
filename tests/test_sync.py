"""Syncing spools and filaments with presets."""

import contextlib
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import spoolman_for_orcaslicer.presets as presets_module
import spoolman_for_orcaslicer.sync as sync_module
from spoolman_for_orcaslicer.catalog import Catalog
from spoolman_for_orcaslicer.config import DEFAULT_MACRO, OURS, SHARE_FIELD
from spoolman_for_orcaslicer.files import legacy_encoding, read_json, read_own_json, readable_json, write_json
from spoolman_for_orcaslicer.gcode import add_active_spool_to_file, split_list, spools_by_tool
from spoolman_for_orcaslicer.naming import Target, filament_preset_name, spool_preset_name, targets_for, unique_names
from spoolman_for_orcaslicer.presets import (
    adopt_stray_presets,
    filament_folder,
    preset_path,
    read_info,
    read_preset,
    write_info,
)
from spoolman_for_orcaslicer.spoolman import Spoolman, SpoolmanError
from spoolman_for_orcaslicer.sync import Report, Syncer, take_over_storage, upgrade_state
from spoolman_for_orcaslicer.values import canonical, same_setting

from .helpers import GCODE, Base, FakeSpoolman, catalog, filament, unreadable


class Generate(Base):
    def test_profile_contents(self):
        report = self.syncer().sync()
        self.assertEqual(len(report.created), 3)
        p = self.profile("SUNLU pla matte white")
        self.assertEqual(p["filament_id"], "SPOOLMAN_1")
        self.assertEqual(p["inherits"], "")
        self.assertEqual(p["compatible_printers"], [])
        self.assertEqual(p["filament_flow_ratio"], ["1.0136"])  # orca_ extra wins
        self.assertEqual(p["nozzle_temperature"], ["215"])  # Spoolman field beats parent
        self.assertEqual(p["hot_plate_temp"], ["60"])
        self.assertEqual(p["filament_cost"], ["20"])
        self.assertEqual(p["filament_start_gcode"], '"; Filament gcode\\n"')  # parent value, serialized
        tpu = self.profile("Keleidi TPU 95A white")
        self.assertEqual(tpu["filament_type"], ["TPU"])
        self.assertEqual(tpu["filament_max_volumetric_speed"], "3.2")

    def test_name_never_contains_at(self):
        self.assertEqual(
            filament_preset_name([{"id": 9, "name": "PLA @ home", "vendor": {"name": "Acme"}}]), "Acme PLA home"
        )

    def test_new_profiles_have_no_info(self):
        self.syncer().sync()
        self.assertEqual(list(self.files.glob("*.info")), [])

    def test_second_sync_changes_nothing(self):
        self.syncer().sync()
        report = self.syncer().sync()
        self.assertFalse(report.needs_restart)
        self.assertEqual(report.pushed, [])

    def test_creates_missing_spoolman_fields_once(self):
        report = self.syncer().sync()
        self.assertIn("orca_filament_flow_ratio", report.fields_added)
        self.assertEqual(self.syncer().sync().fields_added, [])

    def test_list_values_from_spoolman(self):
        extra = self.spoolman.data[1]["filament"]["extra"]
        extra["orca_nozzle_temperature"] = '["230", "235"]'  # one value per extruder
        extra["orca_filament_retraction_length"] = '["", ""]'  # all empty: no override
        extra["orca_filament_flow_ratio"] = "null"
        self.syncer().sync()
        p = self.profile("Geeetech PLA Marble")
        self.assertEqual(p["nozzle_temperature"], ["230", "235"])
        self.assertEqual(p["filament_retraction_length"], "nil")
        self.assertEqual(p["filament_flow_ratio"], "0.98")  # the system profile's

    def test_material_without_a_system_profile_is_one_error(self):
        self.spoolman.data[1]["filament"]["material"] = "Unobtainium"
        report = self.syncer().sync()
        self.assertEqual(
            report.errors, ["No OrcaSlicer system profile for material 'Unobtainium' (Geeetech PLA Marble)"]
        )
        self.assertEqual(sorted(report.created), ["Keleidi TPU 95A white", "SUNLU pla matte white"])
        self.assertIn("Errors:\n  No OrcaSlicer system profile", report.summary())

    def test_deleted_preset_is_written_again(self):
        self.syncer().sync()
        (self.files / "Geeetech PLA Marble.json").unlink()
        self.assertEqual(self.syncer().sync().created, ["Geeetech PLA Marble"])

    def test_deleted_preset_comes_back_under_its_new_name(self):
        self.syncer().sync()
        (self.files / "Geeetech PLA Marble.json").unlink()
        self.spoolman.data[1]["filament"]["name"] = "Geeetech PLA Marble Grey"
        report = self.syncer().sync()  # nothing to rename: the new name needs no running app
        self.assertEqual(report.created, ["Geeetech PLA Marble Grey"])
        self.assertEqual(report.stale, 0)
        self.assertTrue((self.files / "Geeetech PLA Marble Grey.json").exists())
        self.assertEqual(self.syncer().sync().changed, False)


class OrcaEdits(Base):
    def orca_saves(self, name, **changes):
        """What OrcaSlicer does on save: every value as a list, plus defaults it adds."""
        path = self.files / f"{name}.json"
        p = json.loads(path.read_text(encoding="utf-8"))
        for key, value in list(p.items()):
            if isinstance(value, str) and key not in OURS:
                p[key] = [canonical(value) if not isinstance(canonical(value), (int, float)) else value]
        p.update({k: [v] for k, v in changes.items()})
        p["slow_down_min_speed"] = ["10"]
        path.write_text(json.dumps(p), encoding="utf-8")

    def test_resave_without_edits_is_not_an_edit(self):
        self.syncer().sync()
        self.orca_saves("Geeetech PLA Marble")
        self.assertEqual(self.syncer().push_saved("Geeetech PLA Marble").pushed, [])
        self.assertEqual(self.spoolman.patches, [])

    def test_saved_edit_goes_to_spoolman(self):
        self.syncer().sync()
        self.orca_saves("Geeetech PLA Marble", filament_flow_ratio="0.95", nozzle_temperature="225")
        report = self.syncer().push_saved("Geeetech PLA Marble")
        self.assertEqual(len(report.pushed), 1)
        fid, extra = self.spoolman.patches[0]
        self.assertEqual(fid, 2)
        self.assertEqual(extra, {"orca_filament_flow_ratio": "0.95", "orca_nozzle_temperature": "225"})
        # Already in Spoolman: the next sync neither pushes again nor reverts the profile.
        report = self.syncer().sync()
        self.assertEqual(report.pushed, [])
        self.assertEqual(self.profile("Geeetech PLA Marble")["filament_flow_ratio"], ["0.95"])

    def test_a_users_own_preset_under_a_plugin_presets_name_is_not_sent(self):
        name = "SUNLU pla matte white"
        self.syncer().sync()
        mine = {**self.profile(name), "filament_id": "Pmine", "inherits": "", "filament_flow_ratio": ["0.91"]}
        path = self.files / f"{name}.json"
        path.write_text(json.dumps(mine), encoding="utf-8")
        before = path.read_bytes()
        self.syncer().push_saved(name)
        self.assertEqual((self.spoolman.patches, path.read_bytes()), ([], before))

    def test_edit_made_while_plugin_was_off_is_pushed_on_sync(self):
        self.syncer().sync()
        self.orca_saves("Geeetech PLA Marble", filament_retraction_length="0.6")
        report = self.syncer().sync()
        self.assertEqual(self.spoolman.patches, [(2, {"orca_filament_retraction_length": "0.6"})])
        self.assertEqual(report.pushed[0], "Geeetech PLA Marble: filament_retraction_length")

    def test_spoolman_change_reaches_profile(self):
        self.syncer().sync()
        self.spoolman.data[1]["filament"]["extra"]["orca_filament_flow_ratio"] = '"0.9"'
        report = self.syncer().sync()
        self.assertEqual(report.updated, ["Geeetech PLA Marble"])
        self.assertEqual(self.profile("Geeetech PLA Marble")["filament_flow_ratio"], ["0.9"])

    def test_an_unsent_edit_does_not_go_to_another_spoolman(self):
        self.syncer().sync()
        self.orca_saves("Geeetech PLA Marble", filament_flow_ratio="0.91")
        other = {**filament(2, "Acme", "Acme PLA Blue", "PLA"), "registered": "2020-05-05T05:05:05Z"}
        self.spoolman = FakeSpoolman([filament(1, "Acme", "Acme PLA Red", "PLA"), other])
        report = self.syncer().sync()
        self.assertEqual(self.spoolman.patches, [])
        self.assertIn("Flow ratio", report.summary())

    def test_edit_of_a_setting_spoolman_does_not_hold_stays_in_the_preset(self):
        self.syncer().sync()
        self.orca_saves("Geeetech PLA Marble", filament_start_gcode="; my start")
        report = self.syncer().sync()
        self.assertEqual((report.pushed, self.spoolman.patches), ([], []))
        self.assertEqual(self.profile("Geeetech PLA Marble")["filament_start_gcode"], ["; my start"])
        self.assertEqual(self.syncer().push_saved("Geeetech PLA Marble").pushed, [])


class Retraction(OrcaEdits):
    """Filament retraction overrides live in Spoolman, so a filament brings its own."""

    NAME = "Geeetech PLA Marble"

    def set_extra(self, fid, **values):
        self.spoolman.data[fid - 1]["filament"]["extra"].update({f"orca_{k}": v for k, v in values.items()})

    def test_fields_created_with_their_types(self):
        self.syncer().sync()
        defs = self.spoolman.field_defs
        self.assertEqual(defs["orca_filament_z_hop"]["field_type"], "float")
        self.assertEqual(defs["orca_filament_wipe"]["field_type"], "boolean")
        self.assertEqual(defs["orca_filament_z_hop_types"]["field_type"], "choice")
        self.assertEqual(
            defs["orca_filament_z_hop_types"]["choices"], ["Auto Lift", "Normal Lift", "Slope Lift", "Spiral Lift"]
        )
        self.assertFalse(defs["orca_filament_z_hop_types"]["multi_choice"])
        self.assertEqual(defs["orca_filament_retract_before_wipe"]["unit"], "%")

    def test_spoolman_values_reach_the_preset(self):
        self.set_extra(
            2,
            filament_z_hop="0.4",
            filament_z_hop_types='"Spiral Lift"',
            filament_wipe="true",
            filament_wipe_distance="1.5",
            filament_retract_before_wipe="70",
            filament_deretraction_speed="25",
            filament_retraction_minimum_travel="2",
            filament_retract_when_changing_layer="false",
        )
        self.syncer().sync()
        p = self.profile(self.NAME)
        self.assertEqual(p["filament_z_hop"], ["0.4"])
        self.assertEqual(p["filament_z_hop_types"], ["Spiral Lift"])
        self.assertEqual(p["filament_wipe"], ["1"])
        self.assertEqual(p["filament_wipe_distance"], ["1.5"])
        self.assertEqual(p["filament_retract_before_wipe"], ["70%"])
        self.assertEqual(p["filament_deretraction_speed"], ["25"])
        self.assertEqual(p["filament_retraction_minimum_travel"], ["2"])
        self.assertEqual(p["filament_retract_when_changing_layer"], ["0"])

    def test_empty_field_is_no_override(self):
        self.syncer().sync()
        p = self.profile(self.NAME)
        self.assertEqual(p["filament_retraction_length"], "nil")
        self.assertEqual(p["filament_z_hop"], "nil")
        self.assertEqual(p["filament_z_hop_types"], "nil")

    def test_orca_edits_go_to_spoolman(self):
        self.set_extra(2, filament_z_hop="0.4")
        self.syncer().sync()
        self.orca_saves(
            self.NAME, filament_retract_before_wipe="50%", filament_z_hop_types="Slope Lift", filament_wipe="1"
        )
        self.syncer().push_saved(self.NAME)
        extra = self.spoolman.data[1]["filament"]["extra"]
        self.assertEqual(extra["orca_filament_retract_before_wipe"], "50.0")
        self.assertEqual(extra["orca_filament_z_hop_types"], '"Slope Lift"')
        self.assertEqual(extra["orca_filament_wipe"], "true")
        self.assertEqual(extra["orca_filament_z_hop"], "0.4")

    def test_clearing_in_orca_clears_the_field(self):
        self.set_extra(2, filament_z_hop="0.4")
        self.syncer().sync()
        self.orca_saves(self.NAME, filament_z_hop="nil")
        self.syncer().push_saved(self.NAME)
        self.assertNotIn("orca_filament_z_hop", self.spoolman.data[1]["filament"]["extra"])
        self.syncer().sync()
        self.assertEqual(canonical(self.profile(self.NAME)["filament_z_hop"]), "nil")

    def test_a_change_made_in_spoolman_during_a_write_stays(self):
        self.syncer().sync()
        self.spoolman.merges = True
        extra, request = self.spoolman.data[0]["filament"]["extra"], self.spoolman.request
        extra["orca_filament_cost"] = "5"

        def slow(method, path, body=None):
            if method == "PATCH":
                extra["orca_filament_cost"] = "7"
            return request(method, path, body)

        self.spoolman.request = slow
        self.spoolman.set_filament_extra(1, {"orca_filament_flow_ratio": "0.91"})
        now = self.spoolman.data[0]["filament"]["extra"]
        self.assertEqual((now["orca_filament_cost"], now["orca_filament_flow_ratio"]), ("7", "0.91"))

    def test_clearing_sticks_whether_spoolman_replaces_or_merges_extra(self):
        for merges in (False, True):
            for way in ("push_saved", "sync"):
                with self.subTest(merges=merges, way=way):
                    self.tearDown()
                    self.setUp()
                    self.spoolman.merges = merges
                    self.set_extra(2, filament_z_hop="0.4", filament_wipe="true")
                    self.spoolman.data[1]["filament"]["extra"]["other_tool"] = '"keep me"'
                    self.syncer().sync()
                    self.orca_saves(self.NAME, filament_z_hop="nil", filament_retraction_length="0.8")
                    if way == "push_saved":
                        self.syncer().push_saved(self.NAME)
                    for _ in range(2):
                        self.syncer().sync()
                    self.assertEqual(
                        self.spoolman.data[1]["filament"]["extra"],
                        {
                            "other_tool": '"keep me"',
                            "orca_filament_wipe": "true",
                            "orca_filament_retraction_length": "0.8",
                        },
                    )
                    report = self.syncer().sync()
                    self.assertFalse(report.changed)
                    self.assertEqual(report.pushed, [])
                    self.assertEqual(canonical(self.profile(self.NAME)["filament_z_hop"]), "nil")

    def test_push_keeps_the_other_extra_fields(self):
        # Spoolman 0.23 replaces `extra` on PATCH: the plugin must send the fields it didn't change too.
        self.set_extra(2, filament_retraction_length="0.8", filament_retraction_speed="30")
        self.spoolman.data[1]["filament"]["extra"]["notes_by_user"] = '"keep me"'
        self.syncer().sync()
        self.orca_saves(self.NAME, filament_z_hop="0.2")
        self.syncer().push_saved(self.NAME)
        extra = self.spoolman.data[1]["filament"]["extra"]
        self.assertEqual(extra["orca_filament_retraction_length"], "0.8")
        self.assertEqual(extra["orca_filament_retraction_speed"], "30")
        self.assertEqual(extra["notes_by_user"], '"keep me"')
        self.assertEqual(extra["orca_filament_z_hop"], "0.2")


class OrcaCloud(Base):
    NAME = "Geeetech PLA Marble"

    def uploaded(self):
        (self.files / f"{self.NAME}.info").write_text(
            "sync_info = \nuser_id = u1\nsetting_id = PCLOUD\nbase_id = \nupdated_time = 100\n", encoding="utf-8"
        )

    def test_update_of_uploaded_profile_is_marked_for_upload(self):
        self.syncer().sync()
        self.uploaded()
        self.spoolman.data[1]["filament"]["density"] = 1.3
        self.syncer().sync()
        info = read_info(self.files / f"{self.NAME}.info")
        self.assertEqual(info["sync_info"], "update")
        self.assertEqual(info["setting_id"], "PCLOUD")
        self.assertGreater(int(info["updated_time"]), 100)

    def test_an_interrupted_save_is_marked_for_upload_by_the_next_sync(self):
        self.syncer().sync()
        self.uploaded()
        self.spoolman.data[1]["filament"]["density"] = 1.3
        for broken in ("write_info", "write_json"):
            with (
                self.subTest(broken=broken),
                mock.patch.object(presets_module, broken, side_effect=KeyboardInterrupt),
                self.assertRaises(KeyboardInterrupt),
            ):
                self.syncer().sync()
        self.assertIn(self.NAME, self.syncer().sync().updated)
        self.assertEqual(read_info(self.files / f"{self.NAME}.info")["sync_info"], "update")

    def test_a_half_written_info_file_does_not_lose_the_cloud_copy(self):
        self.syncer().sync()
        self.uploaded()
        write_text = Path.write_text

        def stops_halfway(path, text, **options):
            if ".info" in path.name:
                write_text(path, text[:5], **options)
                raise KeyboardInterrupt
            return write_text(path, text, **options)

        self.spoolman.data[1]["filament"]["density"] = 1.3
        with mock.patch.object(Path, "write_text", stops_halfway), self.assertRaises(KeyboardInterrupt):
            self.syncer().sync()
        self.syncer().sync()
        info = read_info(self.files / f"{self.NAME}.info")
        self.assertEqual((info["sync_info"], info["setting_id"]), ("update", "PCLOUD"))

    def test_a_locked_info_file_is_not_deleted(self):
        self.syncer().sync()
        self.uploaded()
        info = self.files / f"{self.NAME}.info"
        self.spoolman.data[1]["filament"]["density"] = 1.3
        with unreadable(info.name), self.assertRaises(PermissionError):
            self.syncer().sync()
        self.syncer().sync()
        self.assertEqual((read_info(info)["sync_info"], read_info(info)["setting_id"]), ("update", "PCLOUD"))

    def test_no_preset_is_written_when_the_state_cannot_be_saved(self):
        with mock.patch.object(Syncer, "save_state", side_effect=OSError("disk full")):
            report = self.syncer().sync()
        self.assertEqual(report.errors, ["Couldn't save the sync state, so no preset was changed: disk full"])
        self.assertFalse(report.changed or list(self.files.glob("*.json")))

    def test_presets_are_loaded_even_when_the_state_cannot_be_saved_after_them(self):
        with mock.patch.object(Syncer, "save_state", side_effect=[None, OSError("disk full")]):
            report = self.syncer().sync()
        self.assertEqual(report.errors, ["Couldn't save the sync state: disk full"])
        self.assertIn(self.NAME, report.created)

    def adopt(self, root_info, base_info, base_preset):
        """The .info a preset has in base/ after its copy in the folder root was adopted."""
        self.syncer().sync()
        base = self.files / f"{self.NAME}.json"
        stray = self.files.parent / base.name
        stray.write_bytes(base.read_bytes())
        os.utime(stray, (base.stat().st_mtime - 60,) * 2)
        if base_preset:
            write_json(base, {**read_json(base), "filament_flow_ratio": ["0.91"]})
        else:
            base.unlink()
        write_info(stray.with_suffix(".info"), root_info)
        if base_info:
            write_info(base.with_suffix(".info"), base_info)
        adopt_stray_presets(self.files.parent)
        self.assertFalse(stray.exists())
        self.left = read_info(stray.with_suffix(".info"))
        return read_info(base.with_suffix(".info"))

    def test_a_moved_preset_keeps_its_own_cloud_copy(self):
        info = self.adopt({"setting_id": "PROOT"}, {"setting_id": "PGONE", "sync_info": "delete"}, base_preset=False)
        self.assertEqual((info["setting_id"], info["sync_info"]), ("PROOT", ""))
        self.assertEqual(self.left, {})

    def test_a_second_cloud_copy_is_deleted(self):
        info = self.adopt({"setting_id": "PROOT"}, {"setting_id": "PBASE"}, base_preset=True)
        self.assertEqual(info["setting_id"], "PBASE")
        self.assertEqual((self.left["setting_id"], self.left["sync_info"]), ("PROOT", "delete"))
        self.adopt({"setting_id": "PBASE"}, {"setting_id": "PBASE"}, base_preset=True)
        self.assertEqual(self.left, {})  # the same copy: it stays

    def test_a_newer_preset_that_gets_the_cloud_copy_is_uploaded(self):
        info = self.adopt({"setting_id": "PROOT"}, None, base_preset=True)
        self.assertEqual((info["setting_id"], info["sync_info"]), ("PROOT", "update"))

    def test_a_move_to_base_interrupted_anywhere_keeps_the_cloud_copy(self):
        self.syncer().sync()
        self.uploaded()
        root = self.files.parent
        base_pair = [self.files / f"{self.NAME}.{kind}" for kind in ("json", "info")]
        root_pair = [root / path.name for path in base_pair]
        pair = [path.read_bytes() for path in base_pair]
        steps = {name: getattr(Path, name) for name in ("replace", "unlink")}
        for allowed in range(8):
            with self.subTest(allowed=allowed):
                for path in (*base_pair, *root_pair):
                    path.unlink(missing_ok=True)
                for path, data in zip(root_pair, pair, strict=True):
                    path.write_bytes(data)
                done = []

                def step(name, done=done, allowed=allowed):
                    def run(file, *args, **options):
                        if len(done) == allowed:
                            raise KeyboardInterrupt
                        done.append(name)
                        return steps[name](file, *args, **options)

                    return run

                stops = mock.patch.multiple(Path, replace=step("replace"), unlink=step("unlink"))
                with stops, contextlib.suppress(KeyboardInterrupt):
                    adopt_stray_presets(root)
                for preset, info in (base_pair, root_pair):  # an .info alone asks to delete the cloud copy
                    self.assertTrue(preset.exists() or not info.exists())
                adopt_stray_presets(root)
                self.assertEqual([path.read_bytes() for path in base_pair], pair)
                self.assertEqual([path.exists() for path in root_pair], [False, False])

    def test_removed_uploaded_profile_is_deleted_from_cloud(self):
        self.syncer().sync()
        self.uploaded()
        self.spoolman.data[1]["archived"] = True
        report = self.syncer().sync()
        self.assertEqual(report.removed, [self.NAME])
        self.assertFalse((self.files / f"{self.NAME}.json").exists())
        self.assertEqual(read_info(self.files / f"{self.NAME}.info")["sync_info"], "delete")

    def test_removed_profile_the_app_deleted_needs_no_restart(self):
        self.syncer().sync()
        deleted = []
        syncer = self.syncer()
        syncer.delete_live = lambda name: deleted.append(name) or True
        self.spoolman.data[1]["archived"] = True
        report = syncer.sync(live=True)
        self.assertEqual((deleted, report.removed, report.loaded), ([self.NAME], [self.NAME], [self.NAME]))
        self.assertFalse(report.needs_restart)
        self.assertNotIn("Restart", report.summary())

    def test_removed_profile_written_back_by_orca_is_removed_again(self):
        self.syncer().sync()
        self.spoolman.data[1]["archived"] = True
        self.syncer().sync()
        (self.files / f"{self.NAME}.json").write_text('{"filament_id": "SPOOLMAN_2"}', encoding="utf-8")
        self.assertEqual(self.syncer().sync().removed, [self.NAME])
        self.assertEqual(self.syncer().sync().removed, [])

    def test_renamed_filament_is_renamed_where_the_app_follows(self):
        self.syncer().sync()
        self.uploaded()
        self.spoolman.data[1]["filament"]["name"] = "Geeetech PLA Marble Grey"
        new = self.files / "Geeetech PLA Marble Grey.json"
        self.syncer().sync()  # no running app to follow: the name stays
        self.assertFalse(new.exists())
        syncer = self.syncer()
        syncer.rename_live = lambda old, name: True  # the app took the new profile and deleted the old
        self.assertEqual(syncer.sync(live=True).renamed, [f"{self.NAME} → Geeetech PLA Marble Grey"])
        self.assertTrue(new.exists())
        self.assertFalse((self.files / f"{self.NAME}.json").exists())
        # A new cloud copy; the old one is marked for deletion should the app's delete not have run.
        self.assertFalse(new.with_suffix(".info").exists())
        self.assertEqual(read_info(self.files / f"{self.NAME}.info")["sync_info"], "delete")


class Security(Base):
    def test_only_known_settings_are_taken_from_spoolman(self):
        self.spoolman.data[1]["filament"]["extra"].update(
            {"orca_filament_start_gcode": '"M104 S300"', "orca_filament_id": '"X"', "orca_inherits": '"Y"'}
        )
        self.syncer().sync()
        p = self.profile("Geeetech PLA Marble")
        self.assertEqual(p["filament_start_gcode"], '"; Filament gcode\\n"')
        self.assertEqual(p["filament_id"], "SPOOLMAN_2")
        self.assertEqual(p["inherits"], "")

    def test_hostile_names_stay_in_the_profile_folder(self):
        for hostile in ("..\\..\\evil", "../../evil", "a:b*c?<d>|e", "x\x00y\nz", "...", ""):
            name = filament_preset_name([{"id": 5, "name": hostile, "vendor": {"name": ""}}])
            self.assertNotRegex(name, r'[\\/:*?"<>|\x00-\x1f]')
            path = preset_path(self.profiles, name)
            self.assertEqual(path.parent, self.files)
        with self.assertRaises(SpoolmanError):
            preset_path(self.profiles, "../escape")

    def test_users_own_profile_with_the_same_name_is_left_alone(self):
        self.profiles.mkdir(parents=True)
        mine = self.profiles / "Geeetech PLA Marble.json"  # a user preset with a parent: folder root
        mine.write_text('{"name": "mine", "inherits": "Generic PLA @System"}', encoding="utf-8")
        report = self.syncer().sync()
        self.assertEqual(json.loads(mine.read_text(encoding="utf-8"))["name"], "mine")
        self.assertTrue(any("not a Spoolman one" in e for e in report.errors))

    def known(self):
        return json.loads(self.state.read_text(encoding="utf-8"))

    def test_unsafe_name_in_the_state_is_refused_and_kept(self):
        self.syncer().sync()
        state = self.known()
        state["2"]["name"] = "../../escape"
        self.state.write_text(json.dumps(state), encoding="utf-8")
        report = self.syncer().sync()
        self.assertEqual(report.errors, ["Refusing unsafe preset name '../../escape'"])
        self.assertEqual(self.known()["2"], state["2"])
        self.assertFalse((self.profiles.parent / "escape.json").exists())
        self.assertEqual((report.created, report.removed), ([], []))

    def test_state_naming_a_preset_the_user_took_over_leaves_it_alone(self):
        self.syncer().sync()
        before = self.known()["2"]
        mine = self.files / "Geeetech PLA Marble.json"
        mine.write_text(
            '{"name": "mine", "inherits": ""}', encoding="utf-8"
        )  # the user replaced the file with their own
        self.spoolman.data[1]["filament"]["extra"]["orca_filament_flow_ratio"] = '"0.9"'
        report = self.syncer().sync()
        self.assertEqual(json.loads(mine.read_text(encoding="utf-8")), {"name": "mine", "inherits": ""})
        self.assertTrue(any("not a Spoolman one" in e for e in report.errors))
        self.assertEqual((report.pushed, self.spoolman.patches), ([], []))
        self.assertEqual(self.known()["2"], before)

    def test_broken_state_entries_are_skipped(self):
        self.syncer().sync()
        state = self.known()
        state.update({"77": {"removed": True}, "78": {"name": "../../escape"}, "79": {"note": "no name"}})
        self.state.write_text(json.dumps(state), encoding="utf-8")
        report = self.syncer().sync()
        self.assertEqual((report.errors, report.removed, report.changed), ([], [], False))

    def test_credentials_are_sent_but_never_shown(self):
        client = Spoolman("https://me:s3cret@spoolman.test:7912")
        self.assertEqual(client.shown_url, "https://spoolman.test:7912")
        with self.assertRaises(SpoolmanError) as ctx:
            Spoolman("http://me:s3cret@127.0.0.1:9", timeout=1).request("GET", "/api/v1/info")
        self.assertNotIn("s3cret", str(ctx.exception))


class SharedProfiles(Base):
    def setUp(self):
        super().setUp()
        self.spoolman = FakeSpoolman(
            [
                filament(4, "JAYO", "Black", "PLA+", profile='"JAYO PLA+"'),
                filament(7, "JAYO", "Red", "PLA+", profile='"JAYO PLA+"'),
                filament(9, "eSun", "Black", "PLA+"),
            ]
        )

    def test_filaments_with_same_profile_share_one(self):
        report = self.syncer().sync()
        self.assertEqual(sorted(report.created), ["JAYO PLA+", "eSun Black"])
        p = self.profile("JAYO PLA+")
        self.assertEqual(p["filament_id"], "SPOOLMAN_4")
        self.assertEqual(p["filament_type"], ["PLA"])
        self.assertIn(SHARE_FIELD, report.fields_added)

    def test_saved_edit_goes_to_every_member(self):
        self.syncer().sync()
        path = self.files / "JAYO PLA+.json"
        p = json.loads(path.read_text(encoding="utf-8"))
        p["nozzle_temperature"] = ["205"]
        path.write_text(json.dumps(p), encoding="utf-8")
        self.syncer().push_saved("JAYO PLA+")
        self.assertEqual(sorted(fid for fid, _ in self.spoolman.patches), [4, 7])

    def test_leaving_the_group_splits_the_profile(self):
        self.syncer().sync()
        self.spoolman.data[1]["filament"]["extra"][SHARE_FIELD] = '""'
        report = self.syncer().sync()
        self.assertEqual(report.created, ["JAYO Red"])
        self.assertTrue((self.files / "JAYO PLA+.json").exists())

    def test_ungrouping_everything_removes_the_shared_profile(self):
        self.syncer().sync()
        for spool in self.spoolman.data:
            spool["filament"]["extra"][SHARE_FIELD] = '""'
        report = self.syncer().sync()
        self.assertEqual(report.removed, ["JAYO PLA+"])
        self.assertFalse((self.files / "JAYO PLA+.json").exists())

    def test_spool_follows_slot_colour_within_the_group(self):
        black = {"id": 4, "color_hex": "000000", "extra": {SHARE_FIELD: '"JAYO PLA+"'}}
        red = {"id": 7, "color_hex": "FF0000", "extra": {SHARE_FIELD: '"JAYO PLA+"'}}
        spools = [
            {"id": 40, "filament": black, "last_used": "2026-12-11T10:00:00"},
            {"id": 70, "filament": red, "last_used": "2026-12-01T10:00:00"},
        ]
        self.assertEqual(spools_by_tool(["SPOOLMAN_4"], spools, ["#ff0000"]), {0: 70})
        self.assertEqual(spools_by_tool(["SPOOLMAN_4"], spools, ["#00FF00"]), {0: 40})  # no match: last used
        self.assertEqual(spools_by_tool(["SPOOLMAN_4"], spools), {0: 40})


class SpoolProfiles(Base):
    """One profile per spool, named with the filament left, picked straight from OrcaSlicer's list."""

    def setUp(self):
        super().setUp()
        black = filament(4, "JAYO", "Black", "PLA+", profile='"JAYO PLA+"')
        red = filament(7, "JAYO", "Red", "PLA+", profile='"JAYO PLA+"')
        red["color_hex"] = "FF0000"
        self.spoolman = FakeSpoolman([])
        self.spoolman.data = [
            {"id": 4, "archived": False, "remaining_weight": 531.1, "filament": black},
            {"id": 7, "archived": False, "remaining_weight": 378.6, "filament": copy.deepcopy(red)},
            {"id": 18, "archived": False, "remaining_weight": 1100.0, "filament": copy.deepcopy(red)},
        ]
        self.renames = []

    def syncer(self, rename_ok=True):
        def rename_live(old, new):
            self.renames.append((old, new))
            return rename_ok

        return Syncer(self.spoolman, catalog(), self.profiles, self.state, rename_live=rename_live, per_spool=True)

    def test_names(self):
        spool = {
            "id": 4,
            "remaining_weight": 531.1,
            "filament": {"name": "Black", "material": "PLA+", "vendor": {"name": "JAYO"}},
        }
        self.assertEqual(spool_preset_name(spool), "JAYO PLA+ Black · 550 g")
        spool["filament"]["name"], spool["remaining_weight"] = "ePLA+HS White", 0.0
        self.assertEqual(spool_preset_name(spool), "JAYO ePLA+HS White · 0 g")
        spool["filament"]["name"], spool["remaining_weight"] = "JAYO Black", None
        self.assertEqual(spool_preset_name(spool), "PLA+ JAYO Black")

    def test_no_spoolman_ids_in_names(self):
        for name in self.syncer().sync().created:
            self.assertNotRegex(name, r"#\d|Spoolman")  # no duplicates here, so no ids

    def test_spools_with_the_same_name_get_their_id(self):
        # Two red spools with 1100 g left: only those two get the spool id, and keep it.
        self.spoolman.data[1]["remaining_weight"] = 1090.0
        self.syncer().sync()
        self.assertEqual(self.profile("JAYO PLA+ Red #7 · 1100 g")["filament_id"], "SPOOLMAN_S7")
        self.assertEqual(self.profile("JAYO PLA+ Red #18 · 1100 g")["filament_id"], "SPOOLMAN_S18")
        self.assertTrue((self.files / "JAYO PLA+ Black · 550 g.json").exists())
        self.assertEqual(self.syncer().sync(live=True).renamed, [])

    def test_archived_spool_or_one_without_filament_gets_no_preset(self):
        spools = [{"id": 1, "archived": True, "filament": {"id": 7}}, {"id": 2, "filament": {}}, {"id": 3}]
        self.assertEqual(targets_for(spools, True), [])

    def test_system_preset_name_is_not_taken(self):
        targets = unique_names([Target("3", "Generic PLA", "SPOOLMAN_3", {}, [])], {"Generic PLA"})
        self.assertEqual(targets[0].name, "Generic PLA #3")

    def test_one_profile_per_spool(self):
        report = self.syncer().sync()
        self.assertEqual(
            sorted(report.created), ["JAYO PLA+ Black · 550 g", "JAYO PLA+ Red · 1100 g", "JAYO PLA+ Red · 400 g"]
        )
        p = self.profile("JAYO PLA+ Red · 400 g")
        self.assertEqual(p["filament_id"], "SPOOLMAN_S7")
        self.assertEqual(p["default_filament_colour"], ["#FF0000"])
        self.assertEqual(p["filament_settings_id"], ["JAYO PLA+ Red · 400 g"])

    def presets(self):
        return {p.stem: self.profile(p.stem)["filament_id"] for p in self.files.glob("*.json")}

    def test_a_new_spool_does_not_take_the_outdated_name_of_another(self):
        """OrcaSlicer 2.5 can't rename: spool 4 keeps "550 g" after a print, and a new spool has 550 g."""
        self.syncer().sync()
        kept = self.presets()
        self.spoolman.data[0]["remaining_weight"] = 400.0
        new = {**copy.deepcopy(self.spoolman.data[0]), "id": 21, "remaining_weight": 550.0}
        self.spoolman.data.append(new)
        report = self.syncer().sync()
        presets = self.presets()
        self.assertEqual({name: presets.get(name) for name in kept}, kept)
        self.assertEqual(sorted(presets.values()), ["SPOOLMAN_S18", "SPOOLMAN_S21", "SPOOLMAN_S4", "SPOOLMAN_S7"])
        self.assertEqual((len(report.created), report.updated), (1, []))
        for _ in range(2):
            self.assertFalse(self.syncer().sync().changed)
        self.assertEqual(self.presets(), presets)

    def shared_by_two_spools(self):
        """What 0.2.4 left behind: both state entries have one name, and the file is the newer spool's."""
        self.syncer().sync()
        name = "JAYO PLA+ Black · 550 g"
        self.spoolman.data[0]["remaining_weight"] = 400.0
        self.spoolman.data.append({**copy.deepcopy(self.spoolman.data[0]), "id": 21, "remaining_weight": 550.0})
        state = json.loads(self.state.read_text(encoding="utf-8"))
        file = {**self.profile(name), "filament_id": "SPOOLMAN_S21"}
        entry = copy.deepcopy(state["spool:4"])
        entry["built"]["filament_id"] = "SPOOLMAN_S21"
        for old in (entry, state["spool:4"]):
            old.pop("meant_for", None)
        state["spool:21"] = entry
        self.state.write_text(json.dumps(state), encoding="utf-8")
        (self.files / f"{name}.json").write_text(json.dumps(file), encoding="utf-8")
        return name

    def test_spools_that_already_share_a_preset_get_one_each(self):
        self.shared_by_two_spools()
        self.syncer().sync()
        presets = self.presets()
        self.assertEqual(sorted(presets.values()), ["SPOOLMAN_S18", "SPOOLMAN_S21", "SPOOLMAN_S4", "SPOOLMAN_S7"])
        self.assertFalse(self.syncer().sync().changed)
        self.assertEqual(self.presets(), presets)

    def test_a_shared_preset_that_cannot_be_read_now_waits_for_the_next_sync(self):
        """Whose it is, only the file says. The other presets are synced."""
        for live in (False, True):
            with self.subTest(live=live):
                self.tearDown()
                self.setUp()
                name = self.shared_by_two_spools()
                before = self.presets()
                self.spoolman.data[1]["filament"]["extra"]["orca_filament_flow_ratio"] = '"0.91"'
                with unreadable(f"{name}.json"):
                    report = self.syncer().sync(live=live)
                self.assertTrue(report.errors)
                self.assertEqual(self.presets(), before)
                red = self.profile("JAYO PLA+ Red · 400 g")
                self.assertTrue(same_setting(red["filament_flow_ratio"], "0.91"))
                self.assertFalse(self.syncer().sync().errors)
                self.assertEqual(self.presets()[name], "SPOOLMAN_S21")
                self.assertEqual(len(self.presets()), 4)

    def add_black(self, sid, grams, fid=4, name="Black"):
        black = {**copy.deepcopy(self.spoolman.data[0]), "id": sid, "remaining_weight": grams}
        black["filament"].update(id=fid, name=name)
        self.spoolman.data.append(black)
        return black

    def live(self, *slots, refuse=()):
        """A sync in an OrcaSlicer that follows renames, with these presets in its filament slots. Returns the
        preset and the spool in each slot after it."""

        def rename(old, new):
            if new in refuse:
                return False
            loaded[new] = self.presets()[new]
            slots[:] = [new if name == old else name for name in slots]
            (self.files / f"{old}.json").unlink()
            del loaded[old]
            return True

        loaded, slots = self.presets(), list(slots)
        syncer = self.syncer()
        syncer.rename_live = rename
        syncer.sync(live=True)
        held = [(name, loaded[name]) for name in slots]
        self.assertEqual(held, [(name, self.presets()[name]) for name in slots])
        return held

    def test_a_live_rename_to_a_name_given_up_in_the_same_sync(self):
        """Both slots stay with their spools, and both presets are there after each sync (#55)."""
        for second, until_next in ((400.0, "Black · 400 g"), (1000.0, "Black #21 · 1000 g")):  # a chain and a swap
            with self.subTest(second=second):
                self.tearDown()
                self.setUp()
                self.spoolman.data = self.spoolman.data[:1]
                self.spoolman.data[0]["remaining_weight"] = 1000.0
                other = self.add_black(21, 550.0)
                self.syncer().sync()
                self.spoolman.data[0]["remaining_weight"], other["remaining_weight"] = 550.0, second
                taker, giver = self.live("JAYO PLA+ Black · 1000 g", "JAYO PLA+ Black · 550 g")
                self.assertEqual(taker, ("JAYO PLA+ Black #4 · 550 g", "SPOOLMAN_S4"))
                self.assertEqual(giver, (f"JAYO PLA+ {until_next}", "SPOOLMAN_S21"))
                self.assertEqual(sorted(self.presets().values()), ["SPOOLMAN_S21", "SPOOLMAN_S4"])
                taker, giver = self.live(taker[0], giver[0])
                self.assertEqual(taker, ("JAYO PLA+ Black · 550 g", "SPOOLMAN_S4"))
                self.assertEqual(giver, (f"JAYO PLA+ Black · {second:.0f} g", "SPOOLMAN_S21"))
                expected = {
                    "JAYO PLA+ Black · 550 g": "SPOOLMAN_S4",
                    f"JAYO PLA+ Black · {second:.0f} g": "SPOOLMAN_S21",
                }
                self.assertEqual(self.presets(), expected)

    def test_a_refused_rename_in_a_chain(self):
        self.spoolman.data = self.spoolman.data[:1]
        self.spoolman.data[0]["remaining_weight"] = 1000.0
        other = self.add_black(21, 550.0)
        self.syncer().sync()
        self.spoolman.data[0]["remaining_weight"], other["remaining_weight"] = 550.0, 400.0
        self.live("JAYO PLA+ Black · 1000 g", refuse=("JAYO PLA+ Black · 400 g",))
        self.assertEqual(
            self.presets(), {"JAYO PLA+ Black #4 · 550 g": "SPOOLMAN_S4", "JAYO PLA+ Black · 550 g": "SPOOLMAN_S21"}
        )

    def test_a_renamed_spool_does_not_take_the_name_of_an_archived_one(self):
        """The slot of the archived spool would hold another spool then."""
        self.spoolman.data = self.spoolman.data[:1]
        self.spoolman.data[0]["remaining_weight"] = 1000.0
        self.add_black(21, 550.0)
        self.syncer().sync()
        self.spoolman.data[0]["remaining_weight"], self.spoolman.data[1]["archived"] = 550.0, True
        self.assertEqual(self.live("JAYO PLA+ Black · 1000 g")[0][0], "JAYO PLA+ Black #4 · 550 g")
        self.assertEqual(self.presets(), {"JAYO PLA+ Black #4 · 550 g": "SPOOLMAN_S4"})

    def test_a_new_spool_takes_the_name_of_one_archived_in_the_same_sync(self):
        self.syncer().sync()
        self.spoolman.data[0]["archived"] = True
        self.add_black(21, 550.0)["archived"] = False
        self.syncer().sync()
        self.assertEqual(self.presets()["JAYO PLA+ Black · 550 g"], "SPOOLMAN_S21")

    def test_the_new_name_stays_when_the_older_spool_goes(self):
        self.syncer().sync()
        self.spoolman.data[0]["remaining_weight"] = 400.0
        self.add_black(21, 550.0)
        self.syncer().sync()
        self.assertEqual(self.presets()["JAYO PLA+ Black #21 · 550 g"], "SPOOLMAN_S21")
        self.spoolman.data[0]["archived"] = True
        for _ in range(2):
            self.syncer().sync()
            self.assertEqual(self.presets()["JAYO PLA+ Black #21 · 550 g"], "SPOOLMAN_S21")
            self.assertEqual(len(self.presets()), 3)

    def test_the_older_spool_keeps_a_shared_preset_its_file_is_about(self):
        """OrcaSlicer still had it loaded and saved it last."""
        self.syncer().sync()
        self.spoolman.data[0]["remaining_weight"] = 400.0
        self.add_black(21, 550.0, fid=9)
        state = json.loads(self.state.read_text(encoding="utf-8"))
        newer = copy.deepcopy(state["spool:4"])
        newer["built"]["filament_id"], newer["shares_with"] = "SPOOLMAN_S21", [9]
        del newer["meant_for"]
        state["spool:21"] = newer
        self.state.write_text(json.dumps(state), encoding="utf-8")
        self.syncer().sync()
        presets = self.presets()
        self.assertEqual(presets["JAYO PLA+ Black · 550 g"], "SPOOLMAN_S4")
        self.assertEqual(presets["JAYO PLA+ Black #21 · 550 g"], "SPOOLMAN_S21")
        self.assertFalse(self.syncer().sync().changed)

    def test_a_name_in_another_case_or_cut_short(self):
        for name, taker in (("Black", "BLACK"), ("x" * 90 + "A", "X" * 90 + "B")):
            with self.subTest(name=name):
                self.tearDown()
                self.setUp()
                self.spoolman.data = self.spoolman.data[:1]
                self.spoolman.data[0]["filament"]["name"] = name
                self.syncer().sync()
                self.spoolman.data[0]["remaining_weight"] = 400.0
                self.add_black(21, 550.0, fid=9, name=taker)
                self.syncer().sync()
                names = [n.lower() for n in self.presets()]
                self.assertEqual((len(names), len(set(names))), (2, 2))
                self.assertFalse(self.syncer().sync().changed)

    def test_an_archived_spools_name_in_another_case(self):
        """One file on Windows: the new preset would be deleted with the old one."""
        self.syncer().sync()
        self.spoolman.data[0]["archived"] = True
        self.add_black(21, 550.0, fid=9, name="BLACK")["archived"] = False
        self.syncer().sync()
        self.assertEqual(self.presets()["JAYO PLA+ BLACK #21 · 550 g"], "SPOOLMAN_S21")

    def left_by_0_2_4(self, name, filament_id):
        """Spool 21 of filament 9 has preset `name` too, and its file, if it is another one."""
        self.syncer().sync()
        state = json.loads(self.state.read_text(encoding="utf-8"))
        entry = {**copy.deepcopy(state["spool:4"]), "name": name, "shares_with": [9]}
        entry["built"]["filament_id"] = "SPOOLMAN_S21"
        for old in (entry, state["spool:4"]):
            del old["meant_for"]
        state["spool:21"] = entry
        file = {**self.profile("JAYO PLA+ Black · 550 g"), "name": name, "filament_id": filament_id}
        (self.files / f"{name}.json").write_text(json.dumps(file), encoding="utf-8")
        self.state.write_text(json.dumps(state), encoding="utf-8")

    def test_an_archived_spools_preset_goes_also_when_a_name_differs_only_in_case(self):
        self.left_by_0_2_4("JAYO PLA+ BLACK · 550 g", "SPOOLMAN_S21")
        if len(self.presets()) == 3:
            self.skipTest("names in another case are one file here")
        self.add_black(21, 550.0, fid=9, name="BLACK")
        self.spoolman.data[0]["archived"] = True
        self.assertEqual(self.syncer().sync().removed, ["JAYO PLA+ Black · 550 g"])
        self.assertEqual(self.presets()["JAYO PLA+ BLACK · 550 g"], "SPOOLMAN_S21")

    def test_one_file_under_two_names_stays_with_its_spool(self):
        """As on Windows and macOS, where names in another case are one file."""
        self.left_by_0_2_4("JAYO PLA+ BLACK · 550 g", "SPOOLMAN_S4")
        one, other = (self.files / f"JAYO PLA+ {name} · 550 g.json" for name in ("Black", "BLACK"))
        if not one.samefile(other):
            other.unlink()
            os.link(one, other)
        self.assertEqual(self.syncer().sync().removed, [])
        self.assertEqual(self.presets()["JAYO PLA+ Black · 550 g"], "SPOOLMAN_S4")

    def test_a_shared_name_whose_other_spool_is_archived_stays(self):
        self.left_by_0_2_4("JAYO PLA+ Black · 550 g", "SPOOLMAN_S21")
        self.add_black(21, 550.0, fid=9)
        self.spoolman.data[0]["archived"] = True
        self.assertEqual(self.live("JAYO PLA+ Black · 550 g"), [("JAYO PLA+ Black · 550 g", "SPOOLMAN_S21")])

    def test_a_name_that_changes_only_in_case_stays(self):
        """On Windows a rename would delete the new file with the old one."""
        self.syncer().sync()
        self.spoolman.data[0]["filament"]["name"] = "BLACK"
        self.assertEqual(self.live("JAYO PLA+ Black · 550 g"), [("JAYO PLA+ Black · 550 g", "SPOOLMAN_S4")])

    def test_a_preset_gives_way_to_a_system_preset_that_appears_later(self):
        self.syncer().sync()
        with mock.patch.object(Catalog, "names", return_value={"JAYO PLA+ Black · 550 g"}):
            self.assertEqual(self.syncer().sync().stale, 1)
            self.assertEqual(self.live("JAYO PLA+ Black · 550 g"), [("JAYO PLA+ Black #4 · 550 g", "SPOOLMAN_S4")])

    def test_a_filament_named_like_a_name_with_an_id(self):
        targets = [
            Target("4", "Black", "SPOOLMAN_4", {}, []),
            Target("5", "Black #9", "SPOOLMAN_5", {}, []),
            Target("9", "Black", "SPOOLMAN_9", {}, []),
        ]
        names = [t.name for t in unique_names(targets, own={"4": "Black", "5": "Black #9"})]
        self.assertEqual(len(set(names)), 3)
        self.assertEqual(names[1], "Black #9")

    def test_a_missing_file_whose_name_another_spool_wants(self):
        self.spoolman.data[0]["remaining_weight"] = 1000.0
        other = self.add_black(21, 550.0)
        self.syncer().sync()
        (self.files / "JAYO PLA+ Black · 550 g.json").unlink()
        (self.files / "JAYO PLA+ Black · 1000 g.json").unlink()
        self.spoolman.data[0]["remaining_weight"], other["remaining_weight"] = 550.0, 400.0
        self.syncer().sync()
        self.assertEqual(len(self.presets()), 4)

    def test_a_preset_with_an_id_in_its_name_joins_and_leaves_a_shared_profile(self):
        def sync():
            syncer = self.syncer()
            syncer.per_spool = False
            return syncer.sync()

        self.spoolman.data = self.spoolman.data[:1]
        self.spoolman.data[0]["filament"]["extra"] = {}
        sync()
        self.spoolman.data[0]["filament"]["name"] = "Jet Black"
        black = self.add_black(21, 550.0, fid=9)
        sync()
        kept = self.presets()
        self.assertEqual(kept, {"JAYO Black": "SPOOLMAN_4", "JAYO Black #9": "SPOOLMAN_9"})
        black["filament"]["extra"] = {"orca_profile": '"JAYO Black"'}
        self.assertFalse(sync().created)
        self.assertEqual(self.presets(), kept)
        black["filament"]["extra"] = {}
        self.assertFalse(sync().created)
        self.assertEqual(self.presets(), kept)

    def test_a_preset_with_its_id_twice_in_its_name_joins_a_shared_profile(self):
        def sync():
            syncer = self.syncer()
            syncer.per_spool = False
            return syncer.sync()

        self.spoolman.data = self.spoolman.data[:1]
        self.spoolman.data[0]["filament"]["extra"] = {}
        black = self.add_black(21, 550.0, fid=9)
        self.add_black(22, 550.0, fid=5, name="Black #9")
        sync()
        kept, name = self.presets(), "JAYO Black #9 #9"
        self.assertEqual(kept[name], "SPOOLMAN_9")
        mine = {**self.profile(name), "filament_start_gcode": ["MINE"]}
        (self.files / f"{name}.json").write_text(json.dumps(mine), encoding="utf-8")
        black["filament"]["extra"] = {"orca_profile": '"JAYO Black"'}
        sync()
        self.assertEqual(self.presets(), kept)
        self.assertEqual(self.profile(name)["filament_start_gcode"], ["MINE"])

    def test_a_new_filament_does_not_take_the_outdated_name_of_another(self):
        """One preset per filament: filament 4 was renamed in Spoolman, and a new one has its old name."""

        def sync():
            syncer = self.syncer()
            syncer.per_spool = False
            return syncer.sync()

        for data in self.spoolman.data:
            data["filament"]["extra"] = {}
        sync()
        kept = self.presets()
        black = copy.deepcopy(self.spoolman.data[0])
        self.spoolman.data[0]["filament"]["name"] = "Jet Black"
        black["id"], black["filament"]["id"] = 21, 9
        self.spoolman.data.append(black)
        sync()
        presets = self.presets()
        self.assertEqual({name: presets.get(name) for name in kept}, kept)
        self.assertEqual(sorted(presets.values()), ["SPOOLMAN_4", "SPOOLMAN_7", "SPOOLMAN_9"])
        self.assertFalse(sync().changed)

    def test_grams_change_renames_only_when_live(self):
        self.syncer().sync()
        self.spoolman.data[1]["remaining_weight"] = 300.2
        report = self.syncer().sync()  # startup sync: the app can't follow a rename
        self.assertEqual((report.renamed, report.changed), ([], False))
        self.assertEqual(self.renames, [])
        report = self.syncer().sync(live=True)
        self.assertEqual(report.renamed, ["JAYO PLA+ Red · 400 g → JAYO PLA+ Red · 300 g"])
        self.assertEqual(self.renames, [("JAYO PLA+ Red · 400 g", "JAYO PLA+ Red · 300 g")])
        self.assertFalse((self.files / "JAYO PLA+ Red · 400 g.json").exists())
        self.assertEqual(self.profile("JAYO PLA+ Red · 300 g")["filament_settings_id"], ["JAYO PLA+ Red · 300 g"])
        self.assertEqual(self.syncer().sync(live=True).changed, False)

    def test_stale_names_are_counted_for_the_startup_hint(self):
        self.syncer().sync()
        self.spoolman.data[1]["remaining_weight"] = 300.2
        self.spoolman.data[2]["remaining_weight"] = 700.0
        self.assertEqual(self.syncer().sync().stale, 2)

    def test_rename_the_app_refuses_keeps_the_old_name(self):
        self.syncer().sync()
        self.spoolman.data[1]["remaining_weight"] = 300.2
        report = self.syncer(rename_ok=False).sync(live=True)
        self.assertEqual(report.renamed, [])
        self.assertTrue((self.files / "JAYO PLA+ Red · 400 g.json").exists())
        self.assertFalse((self.files / "JAYO PLA+ Red · 300 g.json").exists())

    def test_small_use_keeps_the_name(self):
        self.syncer().sync()
        self.spoolman.data[1]["remaining_weight"] = 390.0
        self.assertFalse(self.syncer().sync(live=True).changed)

    def test_edit_of_one_spool_reaches_its_siblings(self):
        self.syncer().sync()
        path = self.files / "JAYO PLA+ Red · 400 g.json"
        p = json.loads(path.read_text(encoding="utf-8"))
        p["nozzle_temperature"] = ["205"]
        path.write_text(json.dumps(p), encoding="utf-8")
        report = self.syncer().sync()
        self.assertEqual(sorted(fid for fid, _ in self.spoolman.patches), [4, 7])  # the whole shared profile
        self.assertEqual(self.profile("JAYO PLA+ Black · 550 g")["nozzle_temperature"], ["205"])
        self.assertEqual(self.profile("JAYO PLA+ Red · 1100 g")["nozzle_temperature"], ["205"])
        self.assertEqual(self.profile("JAYO PLA+ Red · 400 g")["nozzle_temperature"], ["205"])
        self.assertIn("JAYO PLA+ Black · 550 g", report.updated)

    def test_archived_spool_profile_removed(self):
        self.syncer().sync()
        self.spoolman.data[2]["archived"] = True
        self.assertEqual(self.syncer().sync().removed, ["JAYO PLA+ Red · 1100 g"])

    def test_spool_profile_names_its_spool_in_gcode(self):
        spools = [
            {"id": 7, "filament": {"id": 7}, "last_used": "2026-12-11T10:00:00"},
            {"id": 18, "filament": {"id": 7}},
        ]
        self.assertEqual(spools_by_tool(["SPOOLMAN_S18", "GFL99", "SPOOLMAN_7"], spools), {0: 18, 2: 7})
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "print.gcode"
            path.write_text(GCODE.replace("SPOOLMAN_3;GFL99", "SPOOLMAN_S18"), encoding="utf-8")
            fake = type("S", (), {"spools": lambda _self: spools})()
            self.assertEqual(set(add_active_spool_to_file(path, fake, DEFAULT_MACRO)), {(0, 18)})
            self.assertIn("SET_ACTIVE_SPOOL ID=18\n", path.read_text(encoding="utf-8"))


class OrcaFolders(Base):
    """OrcaSlicer keeps a user preset without a parent in <filament folder>/base/ and loads that folder
    first: a copy of the same name in the folder root is never loaded. Until 0.2.0 the plugin wrote to
    the root, so its updates never reached OrcaSlicer."""

    NAME = "Geeetech PLA Marble"

    def stray(self, preset, age):
        """A copy of a preset in the folder root, as earlier versions wrote it, `age` seconds old."""
        path = self.profiles / f"{self.NAME}.json"
        path.write_text(json.dumps(preset), encoding="utf-8")
        os.utime(path, (path.stat().st_mtime - age,) * 2)
        return path

    def test_presets_are_written_to_base(self):
        self.syncer().sync()
        self.assertTrue((self.files / f"{self.NAME}.json").exists())
        self.assertEqual(list(self.profiles.glob("*.json")), [])

    def test_edit_saved_in_orca_reaches_spoolman(self):
        self.syncer().sync()
        path = self.files / f"{self.NAME}.json"
        p = json.loads(path.read_text(encoding="utf-8"))
        p["filament_z_hop"] = ["0.4"]
        path.write_text(json.dumps(p), encoding="utf-8")
        report = self.syncer().push_saved(self.NAME)
        self.assertEqual(report.pushed, [f"{self.NAME}: filament_z_hop"])

    def test_older_stray_copy_is_removed_and_base_kept(self):
        self.syncer().sync()
        base = self.files / f"{self.NAME}.json"
        built = self.profile(self.NAME)
        stray = self.stray({**built, "nozzle_temperature": ["999"]}, age=60)
        report = self.syncer().sync()
        self.assertFalse(stray.exists())
        self.assertEqual(json.loads(base.read_text(encoding="utf-8")), built)
        self.assertEqual(report.pushed, [])

    def test_newer_stray_copy_replaces_a_stale_base_copy(self):
        self.syncer().sync()
        base = self.files / f"{self.NAME}.json"
        built = self.profile(self.NAME)
        base.write_text(json.dumps({**built, "nozzle_temperature": ["180"]}), encoding="utf-8")  # an older sync's value
        base.with_suffix(".info").write_text(
            "sync_info = \nuser_id = u1\nsetting_id = abc\nbase_id = \nupdated_time = 1\n", encoding="utf-8"
        )
        os.utime(base, (base.stat().st_mtime - 120,) * 2)
        stray = self.stray(built, age=0)
        report = self.syncer().sync()
        self.assertFalse(stray.exists())
        self.assertEqual(self.profile(self.NAME), built)
        self.assertEqual(report.pushed, [])  # the stale value is not taken for an edit
        self.assertEqual(report.updated, [self.NAME])  # OrcaSlicer loads it again
        self.assertEqual(read_info(base.with_suffix(".info"))["sync_info"], "update")

    def test_stray_copy_without_base_copy_moves_with_its_info(self):
        self.syncer().sync()
        built = self.profile(self.NAME)
        (self.files / f"{self.NAME}.json").unlink()
        stray = self.stray(built, age=0)
        stray.with_suffix(".info").write_text("setting_id = abc\n", encoding="utf-8")
        self.syncer().sync()
        self.assertFalse(stray.exists())
        self.assertFalse(stray.with_suffix(".info").exists())
        self.assertEqual(read_info(self.files / f"{self.NAME}.info")["setting_id"], "abc")

    def test_users_preset_in_the_root_is_never_moved(self):
        self.profiles.mkdir(parents=True)
        mine = self.profiles / "Mine.json"
        mine.write_text('{"name": "Mine", "inherits": "Generic PLA @System"}', encoding="utf-8")
        self.syncer().sync()
        self.assertTrue(mine.exists())
        self.assertFalse((self.files / "Mine.json").exists())

    def test_users_base_preset_with_the_same_name_is_left_alone(self):
        self.files.mkdir(parents=True)
        mine = self.files / f"{self.NAME}.json"
        mine.write_text('{"name": "mine", "inherits": ""}', encoding="utf-8")
        report = self.syncer().sync()
        self.assertEqual(json.loads(mine.read_text(encoding="utf-8"))["name"], "mine")
        self.assertTrue(any("not a Spoolman one" in e for e in report.errors))

    def test_users_base_preset_is_kept_over_a_stray_copy_of_ours(self):
        self.files.mkdir(parents=True)
        mine = self.files / f"{self.NAME}.json"
        mine.write_text('{"name": "mine", "inherits": ""}', encoding="utf-8")
        stray = self.stray({"name": self.NAME, "filament_id": "SPOOLMAN_2"}, age=0)
        report = self.syncer().sync()
        self.assertEqual(json.loads(mine.read_text(encoding="utf-8")), {"name": "mine", "inherits": ""})
        self.assertEqual(
            json.loads(stray.read_text(encoding="utf-8")), {"name": self.NAME, "filament_id": "SPOOLMAN_2"}
        )
        self.assertTrue(any("not a Spoolman one" in e for e in report.errors))

    def test_filament_folder_of_any_user_preset(self):
        user = Path("/data/user/u1")
        self.assertEqual(filament_folder(str(user / "filament" / "X.json"), None), user / "filament")
        self.assertEqual(filament_folder(str(user / "filament" / "base" / "X.json"), None), user / "filament")
        self.assertEqual(filament_folder(str(user / "machine" / "base" / "P.json"), "filament"), user / "filament")
        self.assertEqual(filament_folder(str(user / "process" / "Q.json"), "filament"), user / "filament")


class Summary(unittest.TestCase):
    def test_nothing_to_report(self):
        self.assertEqual(Report().summary(), "Your Spoolman presets are up to date.")
        self.assertEqual(Report(stale=2, loaded=["A"]).summary(), "Your Spoolman presets are up to date.")

    def test_changes_not_loaded_yet_ask_for_a_restart(self):
        report = Report(created=["A"], updated=["B"], fields_added=["orca_x"], note="Live updates need 2.6.")
        self.assertEqual(
            report.summary(),
            "Added:\n  A\n\nUpdated:\n  B\n\nNew Spoolman fields:\n  orca_x\n\n"
            "Restart OrcaSlicer to load the changes.\nLive updates need 2.6.",
        )

    def test_changes_already_loaded_need_no_restart(self):
        report = Report(renamed=["A → B"], removed=["C"], loaded=["B", "C"], pushed=["B: nozzle_temperature"])
        self.assertEqual(
            report.summary(), "Renamed:\n  A → B\n\nRemoved:\n  C\n\nSaved to Spoolman:\n  B: nozzle_temperature"
        )
        self.assertEqual(Report(errors=["E"]).summary(), "Errors:\n  E")


class Upgrade(unittest.TestCase):
    def test_state_from_the_earlier_name_keeps_edits_detectable(self):
        state = {
            "spool:4": {"name": "A", "generated": {"x": ["1"]}, "members": [4, 7]},
            "9": {"name": "B", "removed": True},
        }
        self.assertEqual(
            upgrade_state(state),
            {
                "spool:4": {"name": "A", "built": {"x": ["1"]}, "shares_with": [4, 7]},
                "9": {"name": "B", "removed": True},
            },
        )

    def test_split_list(self):
        self.assertEqual(split_list('["SPOOLMAN_S4", "GFL99"]'), ["SPOOLMAN_S4", "GFL99"])
        self.assertEqual(split_list('"#FF0000";"#00FF00"'), ["#FF0000", "#00FF00"])
        self.assertEqual(split_list(["a", '"b"']), ["a", "b"])
        self.assertEqual(split_list(None), [])


class TakeOver(unittest.TestCase):
    """The settings and state of the plugin's earlier name move to its own folder."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.old, self.new = Path(tmp.name) / "old", Path(tmp.name) / "new"
        self.old.mkdir()
        write_json(self.old / "settings.json", {"spoolman_url": "http://spoolman"})
        write_json(self.old / "state.json", {"4": {"name": "A", "generated": {}, "members": [4]}})

    def test_settings_and_upgraded_state(self):
        take_over_storage(self.old, self.new)
        self.assertEqual(read_json(self.new / "settings.json"), {"spoolman_url": "http://spoolman"})
        self.assertEqual(read_json(self.new / "state.json"), {"4": {"name": "A", "built": {}, "shares_with": [4]}})

    def test_without_state(self):
        (self.old / "state.json").unlink()
        take_over_storage(self.old, self.new)
        self.assertEqual([p.name for p in self.new.iterdir()], ["settings.json"])

    def test_a_file_that_cannot_be_read_now_is_taken_over_later(self):
        for name in ("settings.json", "state.json"):
            with self.subTest(name=name), mock.patch.object(sync_module, "log") as log:
                with unreadable(name):
                    take_over_storage(self.old, self.new)
                self.assertFalse((self.new / "settings.json").exists())
                self.assertIn("next start", log.call_args.args[0])
        take_over_storage(self.old, self.new)
        self.assertEqual(read_json(self.new / "settings.json"), {"spoolman_url": "http://spoolman"})
        self.assertTrue((self.new / "state.json").exists())

    def test_settings_come_last_because_they_end_the_takeover(self):
        written = []

        def stops(path, data):
            written.append(path.name)
            raise KeyboardInterrupt

        with mock.patch.object(sync_module, "write_json", stops), self.assertRaises(KeyboardInterrupt):
            take_over_storage(self.old, self.new)
        self.assertEqual(written, ["state.json"])
        self.assertFalse((self.new / "settings.json").exists())


class Encoding(SpoolProfiles):
    """Files are UTF-8, as OrcaSlicer reads them. Up to 0.2.1 the plugin wrote them in the system's
    encoding: cp1252 on most Windows computers."""

    NAME = "JAYO PLA+ Black · 550 g"

    def as_written_by_0_2_1(self, encoding="cp1252"):
        for path in (self.state, *self.files.iterdir()):
            data = json.loads(path.read_text(encoding="utf-8"))
            path.write_bytes(json.dumps(data, indent=4, ensure_ascii=False).encode(encoding))

    def on_windows(self):
        return mock.patch("locale.getencoding", return_value="cp1252", create=True)

    def test_files_are_utf8_whatever_the_system_encoding(self):
        # The defaults OrcaSlicer's Python has: the locale's encoding, UTF-8 mode off.
        script = (
            "import sys, tests\nfrom pathlib import Path\n"
            "from spoolman_for_orcaslicer.files import read_json, write_json\n"
            "from spoolman_for_orcaslicer.log import log\n"
            "from spoolman_for_orcaslicer.presets import read_info, write_info\n"
            "root = Path(sys.argv[1])\nwrite_json(root / 'a.json', {'name': 'x \\xb7 \\u0142'})\n"
            "assert read_json(root / 'a.json') == {'name': 'x \\xb7 \\u0142'}\n"
            "write_info(root / 'a.info', {'user_id': '\\u0142'})\n"
            "assert read_info(root / 'a.info')['user_id'] == '\\u0142'\n"
            "log('a \\u2192 b')\n"
        )
        env = {**os.environ, "LC_ALL": "C", "PYTHONCOERCECLOCALE": "0", "PYTHONUTF8": "0", "PYTHONIOENCODING": "cp1252"}
        root = Path(self.tmp.name)
        done = subprocess.run(
            [sys.executable, "-c", script, str(root)],
            cwd=Path(__file__).resolve().parents[1],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertEqual(json.loads((root / "a.json").read_bytes().decode("utf-8")), {"name": "x · ł"})
        self.assertIn("user_id = ł", (root / "a.info").read_bytes().decode("utf-8"))
        self.assertIn(r"a \u2192 b", done.stdout)

    def test_the_system_encoding_is_not_used_for_the_files_written_now(self):
        # Looking up a codec can import a module, and OrcaSlicer then asks the user for a permission.
        self.syncer().sync()
        with mock.patch("locale.getencoding", side_effect=AssertionError, create=True):
            self.assertFalse(self.syncer().sync().changed)

    def test_0_2_1_can_read_the_files_too(self):
        self.syncer().sync()
        for path in (self.state, *self.files.iterdir()):
            self.assertEqual(
                json.loads(path.read_text(encoding="cp1252")), json.loads(path.read_text(encoding="utf-8"))
            )

    def state_without_times(self):
        state = json.loads(self.state.read_bytes().decode("utf-8"))
        for entry in state.values():
            for session in entry["sessions"].values():
                del session["seen"]
        return state

    def test_files_of_0_2_1_are_still_ours_and_become_utf8(self):
        self.syncer().sync()
        state = self.state_without_times()
        self.as_written_by_0_2_1()
        with self.on_windows():
            report = self.syncer().sync()
            self.assertEqual((report.errors, report.created, report.removed), ([], [], []))
            self.assertIn(self.NAME, report.updated)  # OrcaSlicer couldn't read the old file: load it
            self.assertFalse(self.syncer().sync().changed)
        self.assertEqual(self.state_without_times(), state)
        for path in self.files.iterdir():
            self.assertEqual(json.loads(path.read_bytes().decode("utf-8"))["name"], path.stem)
        self.assertEqual(self.spoolman.patches, [])  # reading an old file is not an edit

    def test_edit_in_a_file_of_0_2_1_goes_to_spoolman(self):
        self.syncer().sync()
        path = self.files / f"{self.NAME}.json"
        preset = json.loads(path.read_text(encoding="utf-8"))
        preset["filament_flow_ratio"] = ["0.91"]
        path.write_text(json.dumps(preset, ensure_ascii=False), encoding="utf-8")
        self.as_written_by_0_2_1()
        with self.on_windows():
            self.syncer().sync()
        self.assertIn((4, {"orca_profile": '"JAYO PLA+"', "orca_filament_flow_ratio": "0.91"}), self.spoolman.patches)

    def test_old_files_that_are_valid_utf8_too_keep_their_name_and_edits(self):
        # On a Japanese system: the bytes of "ﾂｷ" in cp932 are those of "·" in UTF-8.
        name = "SUNLU ﾂｷ"
        self.spoolman.data = [{"id": 1, "archived": False, "filament": filament(1, "SUNLU", "ﾂｷ", "PLA")}]
        sync = Syncer(self.spoolman, catalog(), self.profiles, self.state, per_spool=False).sync
        self.assertEqual(sync().created, [name])
        path = self.files / f"{name}.json"
        preset = {**json.loads(path.read_text(encoding="utf-8")), "filament_flow_ratio": ["0.91"]}
        path.write_text(json.dumps(preset), encoding="utf-8")
        self.as_written_by_0_2_1("cp932")
        with mock.patch("locale.getencoding", return_value="cp932", create=True):
            report = sync()
            self.assertEqual((report.errors, report.updated), ([], [name]))
            self.assertFalse(sync().changed)
        saved = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual((saved["name"], saved["filament_flow_ratio"]), (name, ["0.91"]))
        self.assertEqual(self.spoolman.patches[0][1]["orca_filament_flow_ratio"], "0.91")

    def test_other_text_than_the_name_keeps_its_encoding_too(self):
        # Both names are plain ASCII; the notes are valid in both encodings.
        self.files.mkdir(parents=True)
        path = self.files / "SUNLU Black.json"
        ours = {"name": "SUNLU Black", "inherits": "", "from": "User", "filament_notes": ["ﾂｷ"]}
        with mock.patch("locale.getencoding", return_value="cp932", create=True):
            path.write_bytes(json.dumps(ours, ensure_ascii=False).encode("cp932"))
            self.assertEqual(read_preset(path), ours)
            # OrcaSlicer saves UTF-8, with the keys in alphabetical order.
            saved = {**ours, "filament_notes": ["·"]}
            path.write_text(json.dumps(saved, ensure_ascii=False, sort_keys=True), encoding="utf-8")
            self.assertEqual(read_preset(path), saved)

    def test_a_preset_of_the_users_in_the_old_encoding_is_left_alone(self):
        self.files.mkdir(parents=True)
        path = self.files / f"{self.NAME}.json"
        mine = json.dumps({"name": self.NAME, "filament_id": "P123"}, ensure_ascii=False).encode("cp1252")
        path.write_bytes(mine)
        with self.on_windows():
            report = self.syncer().sync()
        self.assertIn("is a preset of yours", report.errors[0])
        self.assertEqual(path.read_bytes(), mine)

    def test_a_preset_named_unlike_its_file_reads_as_utf8(self):
        path = self.files / "Copy of mine.json"
        path.parent.mkdir(parents=True)
        mine = {"name": "Mine · 1", "filament_id": "P123"}
        path.write_text(json.dumps(mine, ensure_ascii=False), encoding="utf-8")
        with self.on_windows():
            self.assertEqual(read_preset(path), mine)

    def test_info_bytes_that_are_not_utf8_survive(self):
        path = Path(self.tmp.name) / "x.info"
        path.write_bytes(b"sync_info = \nuser_id = \xb7\nsetting_id = A1\n")
        info = read_info(path)
        self.assertEqual(info["setting_id"], "A1")
        write_info(path, info)
        self.assertIn(b"user_id = \xb7", path.read_bytes().splitlines())

    def test_in_the_c_locale_0_2_1_wrote_utf8(self):
        # The Linux AppImage sets LC_ALL=C, and Python turns its UTF-8 mode on for that.
        with mock.patch("locale.getencoding", return_value="ANSI_X3.4-1968", create=True):
            self.assertEqual(legacy_encoding(), "utf-8")
        with self.on_windows():
            self.assertEqual(legacy_encoding(), "cp1252")

    def test_a_file_that_cannot_be_read_does_not_count_as_missing(self):
        path = Path(self.tmp.name) / "a.json"
        self.assertIsNone(read_own_json(path))
        write_json(path, {"a": 1})
        for read in (read_json, read_own_json, read_preset):
            with self.subTest(read=read.__name__), unreadable("a.json"), self.assertRaises(PermissionError):
                read(path)
        with unreadable("a.json", reads_before=1):
            self.assertEqual(read_own_json(path), {"a": 1})  # one read decides
        with unreadable("a.json"):
            self.assertEqual(readable_json(path), {})  # the settings: the plugin still has to load
        self.assertEqual(readable_json(path), {"a": 1})

    def test_locked_files_never_cost_edits_or_presets(self):
        self.syncer().sync()
        path = self.files / f"{self.NAME}.json"
        preset = {**json.loads(path.read_text(encoding="utf-8")), "filament_flow_ratio": ["0.91"]}
        path.write_text(json.dumps(preset), encoding="utf-8")
        with unreadable(self.state.name), self.assertRaises(PermissionError):
            self.syncer().sync()
        with unreadable(path.name):
            self.assertIn("preset of yours", self.syncer().sync().errors[0])  # left alone, the others go on
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), preset)
        self.assertEqual(self.syncer().sync().pushed, [f"{self.NAME}: filament_flow_ratio"])

    def test_a_stray_copy_that_disappears_does_not_empty_the_preset(self):
        self.syncer().sync()
        path = self.files / f"{self.NAME}.json"
        saved = path.read_bytes()
        stray = self.files.parent / path.name
        stray.write_bytes(saved)
        os.utime(path, (path.stat().st_mtime - 60,) * 2)
        read, reads = presets_module.read_preset, []

        def gone_after_one_read(p):
            data = read(p)
            if p == stray:
                reads.append(p)
                stray.unlink(missing_ok=True)
                os.utime(path, (path.stat().st_mtime - 60,) * 2)
            return data

        stat = Path.stat
        newer = os.stat(stray)
        still_there = mock.patch.object(Path, "stat", lambda p, **k: newer if p == stray else stat(p, **k))
        gone = mock.patch.object(presets_module, "read_preset", gone_after_one_read)
        with gone, still_there, contextlib.suppress(FileNotFoundError):
            adopt_stray_presets(self.files.parent)
        self.assertEqual(json.loads(path.read_bytes()), json.loads(saved))

    def test_a_locked_file_in_the_folder_root_is_left_alone(self):
        self.syncer().sync()
        stray = self.files.parent / "Mine.json"
        write_json(stray, {"name": "Mine", "filament_id": "SPOOLMAN_S4"})
        with unreadable("Mine.json"):
            self.assertEqual(adopt_stray_presets(self.files.parent), [])
        self.assertTrue(stray.exists())

    def test_files_that_hold_no_object_read_as_none(self):
        path = Path(self.tmp.name) / "x.json"
        for content in ("[1]", "7", "[" * 200_000, "{", "\udcff"):
            with self.subTest(content=content[:5]):
                path.write_bytes(content.encode("utf-8", "surrogateescape"))
                self.assertIsNone(read_json(path))
        self.assertIsNone(read_json(path.with_name("missing.json")))


if __name__ == "__main__":
    unittest.main()
