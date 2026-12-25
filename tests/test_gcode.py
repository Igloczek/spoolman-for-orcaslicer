"""Booking prints to spools: the active spool in G-code and the slicer's estimate."""

import contextlib
import itertools
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar
from unittest import mock

import spoolman_for_orcaslicer.gcode as gcode_module
from spoolman_for_orcaslicer.config import DEFAULT_MACRO
from spoolman_for_orcaslicer.files import write_json
from spoolman_for_orcaslicer.gcode import (
    BLOCK_BEGIN,
    BLOCK_END,
    FILAMENT_IDS,
    BookedInPartError,
    add_active_spool,
    add_active_spool_to_file,
    book_estimate,
    clean_macro,
    filament_of_preset,
    grams_by_tool,
    likeliest_spool,
    option_in_gcode,
    read_gcode,
    split_list,
    spools_by_tool,
)
from spoolman_for_orcaslicer.lock import one_window
from spoolman_for_orcaslicer.spoolman import SpoolmanError

from .helpers import GCODE, FakeSpoolman, filament, spool, unreadable


class ChooseSpool(unittest.TestCase):
    def test_most_recently_used_wins(self):
        spools = [
            spool(1, 3, last_used="2026-11-01T10:00:00"),
            spool(2, 3, last_used="2026-12-01T10:00:00"),
            spool(3, 3),
        ]
        self.assertEqual(likeliest_spool(spools)["id"], 2)

    def test_empty_and_archived_spools_skipped(self):
        spools = [
            spool(1, 3, remaining=0, last_used="2026-12-10T10:00:00"),
            spool(2, 3, archived=True, last_used="2026-12-11T10:00:00"),
            spool(3, 3, last_used="2026-12-01T10:00:00"),
        ]
        self.assertEqual(likeliest_spool(spools)["id"], 3)

    def test_unused_spools_least_remaining_first(self):
        self.assertEqual(likeliest_spool([spool(1, 3, 1000), spool(2, 3, 250), spool(3, 3, None)])["id"], 2)

    def test_all_empty_still_picks_one(self):
        self.assertEqual(likeliest_spool([spool(4, 3, 0)])["id"], 4)

    def test_none(self):
        self.assertIsNone(likeliest_spool([spool(1, 3, archived=True)]))


class ActiveSpool(unittest.TestCase):
    def test_filament_ids(self):
        self.assertEqual(split_list("SPOOLMAN_3;GFL99"), ["SPOOLMAN_3", "GFL99"])
        self.assertEqual(split_list('["SPOOLMAN_3", "GFL99"]'), ["SPOOLMAN_3", "GFL99"])
        self.assertEqual(split_list(["SPOOLMAN_3"]), ["SPOOLMAN_3"])
        self.assertEqual(option_in_gcode(GCODE.splitlines(), FILAMENT_IDS), ["SPOOLMAN_3", "GFL99"])
        self.assertIsNone(filament_of_preset("GFL99"))
        self.assertIsNone(filament_of_preset("SPOOLMAN_x"))

    def test_tools_map_to_spools_by_filament(self):
        spools = [spool(7, 3), spool(8, 4)]
        self.assertEqual(spools_by_tool(["SPOOLMAN_4", "GFL99", "SPOOLMAN_3"], spools), {0: 8, 2: 7})

    def test_inject_after_filament_start_and_tool_changes(self):
        lines, inserted = add_active_spool(GCODE.splitlines(keepends=True), {0: 7, 1: 9}, DEFAULT_MACRO)
        text = "".join(lines)
        self.assertEqual(inserted, [(0, 7), (1, 9), (0, 7)])
        self.assertIn("; filament start gcode\n; >>> spoolman active spool\nSET_ACTIVE_SPOOL ID=7\n", text)
        self.assertIn("T1\n; >>> spoolman active spool\nSET_ACTIVE_SPOOL ID=9\n", text)

    def test_inject_without_markers_goes_before_first_layer(self):
        lines, inserted = add_active_spool(["G28\n", ";LAYER_CHANGE\n", "G1 Z0.2\n"], {0: 7}, "SPOOL {id}")
        self.assertEqual(
            lines, ["G28\n", BLOCK_BEGIN + "\nSPOOL 7\n" + BLOCK_END + "\n", ";LAYER_CHANGE\n", "G1 Z0.2\n"]
        )
        self.assertEqual(inserted, [(0, 7)])

    def test_inject_is_idempotent(self):
        lines, _ = add_active_spool(GCODE.splitlines(keepends=True), {0: 7}, DEFAULT_MACRO)
        again, inserted = add_active_spool(lines, {0: 7}, DEFAULT_MACRO)
        self.assertEqual(inserted, [])
        self.assertEqual(again, lines)

    def test_crlf_kept(self):
        lines, _ = add_active_spool(["; filament start gcode\r\n", "G1\r\n"], {0: 7}, DEFAULT_MACRO)
        self.assertTrue(all(line.endswith("\r\n") for line in "".join(lines).splitlines(keepends=True)))

    def test_clean_macro(self):
        self.assertEqual(clean_macro("  MY_SPOOL S={id}\nG28"), "MY_SPOOL S={id}")
        self.assertEqual(clean_macro("SET_ACTIVE_SPOOL"), DEFAULT_MACRO)
        self.assertEqual(clean_macro(""), DEFAULT_MACRO)

    def test_file_round_trip(self):
        spoolman = FakeSpoolman([filament(3, "eSUN", "PLA+ white", "PLA")])
        spoolman.data.append(
            {
                "id": 2,
                "archived": False,
                "filament": spoolman.data[0]["filament"],
                "remaining_weight": 800,
                "last_used": "2026-12-11T10:00:00",
            }
        )
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "print.gcode"
            path.write_text(GCODE, encoding="utf-8")
            self.assertEqual(add_active_spool_to_file(path, spoolman, DEFAULT_MACRO), [(0, 2), (0, 2)])
            self.assertIn("SET_ACTIVE_SPOOL ID=2", path.read_text(encoding="utf-8"))
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["print.gcode"])

    def test_file_without_spoolman_profiles_untouched(self):
        spoolman = FakeSpoolman([])
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "print.gcode"
            path.write_text("; filament start gcode\n; filament_ids = GFL99\n", encoding="utf-8")
            self.assertEqual(add_active_spool_to_file(path, spoolman, DEFAULT_MACRO), [])
            self.assertEqual(spoolman.data, [])


class EstimateBooking(unittest.TestCase):
    """Without Klipper, the slicer's estimate is booked to the spools when the G-code is exported."""

    FOOTER: ClassVar[list[str]] = [
        "; filament used [mm] = 413.32, 120.00\n",
        "; filament used [g] = 1.23, 0.40\n",
        "; total filament used [g] = 1.63\n",
    ]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ledger = Path(self.tmp.name) / "booked.json"
        red = filament(7, "JAYO", "Red", "PLA+")
        self.spoolman = FakeSpoolman([])
        self.spoolman.data = [
            {"id": 16, "archived": False, "remaining_weight": 900.0, "filament": red},
            {"id": 17, "archived": False, "remaining_weight": 50.0, "last_used": "2026-12-01", "filament": red},
        ]

    def tearDown(self):
        self.tmp.cleanup()

    def book(self, lines, ids, now=1000.0):
        return book_estimate(lines, self.spoolman, ids, [], self.ledger, now=now)

    def while_booking(self, step, other_window):
        """`other_window` runs just before the first `step` of the next booking."""
        original = getattr(self.spoolman, step)

        def then(*args):
            setattr(self.spoolman, step, original)
            other_window()
            return original(*args)

        setattr(self.spoolman, step, then)

    def test_grams_per_slot(self):
        self.assertEqual(grams_by_tool(self.FOOTER, 2), {0: 1.23, 1: 0.40})
        self.assertEqual(grams_by_tool(["; filament used [g] = 1.23\n"], 1), {0: 1.23})
        # Only the filaments the print uses, named by the header's 1-based slots.
        self.assertEqual(grams_by_tool(["; filament: 3\n", "; filament used [g] = 2.5\n"], 3), {2: 2.5})
        self.assertEqual(grams_by_tool(["; filament used [g] = 1, 2\n"], 3), {})
        self.assertEqual(grams_by_tool(["; filament used [g] = 1.2, n/a\n"], 2), {})  # unreadable: nothing booked

    def test_per_filament_option_shapes(self):
        self.assertEqual(split_list(None), [])
        self.assertEqual(split_list('["SPOOLMAN_3", "GFL99"]'), ["SPOOLMAN_3", "GFL99"])
        self.assertEqual(split_list("[not json"), ["[not json"])
        self.assertEqual(split_list(""), [])
        self.assertEqual(split_list(7), ["7"])

    def test_gcode_read_keeps_line_endings_and_odd_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "print.gcode"
            path.write_bytes(b"G1 X1\r\n; \xff\nG1 X2")
            lines = read_gcode(path)
            self.assertEqual(lines[0], "G1 X1\r\n")
            self.assertEqual(lines[2], "G1 X2")
            self.assertEqual(lines[1].encode("utf-8", "surrogateescape"), b"; \xff\n")

    def test_books_each_spool_once(self):
        booked = self.book(["G1 X1\n", *self.FOOTER], ["SPOOLMAN_S16", "SPOOLMAN_7"])
        # Slot 2 is a per-filament preset: the spool used last gets it.
        self.assertEqual(booked, [(0, 16, 1.23), (1, 17, 0.40)])
        self.assertEqual(self.spoolman.uses, [(16, 1.23), (17, 0.4)])
        # Exported to a file, then sent to the printer: the same G-code isn't booked again.
        self.assertEqual(self.book(["G1 X1\n", *self.FOOTER], ["SPOOLMAN_S16", "SPOOLMAN_7"], now=2000.0), [])
        self.assertEqual(len(self.spoolman.uses), 2)

    def test_two_windows_booking_at_once_book_each_print_once(self):
        ids = ["SPOOLMAN_S16", "SPOOLMAN_S17"]
        first, second = (["G1 X1\n", *self.FOOTER], ["G1 X2\n", *self.FOOTER])
        for step in ("spools", "use"):
            for other in (second, first):
                with self.subTest(step=step, same=other is first):
                    self.ledger.unlink(missing_ok=True)
                    self.spoolman.uses = []
                    # In the middle of a request the other window can't tell it from one that never got an answer.
                    unsure = (step, other) == ("use", first)

                    def book_other(other=other, unsure=unsure):
                        with self.assertRaises(BookedInPartError) if unsure else contextlib.nullcontext():
                            self.book(other, ids)

                    self.while_booking(step, book_other)
                    self.book(first, ids)
                    prints = 1 if other is first else 2
                    self.assertEqual(sorted(self.spoolman.uses), sorted([(16, 1.23), (17, 0.4)] * prints))
                    self.assertEqual(self.book(first, ids) + self.book(other, ids), [])

    def test_a_refused_spool_another_window_marked_as_done_has_to_be_booked_by_hand(self):
        use = self.spoolman.use

        def refused(*_):
            self.spoolman.use = use
            with self.assertRaises(BookedInPartError):
                self.book(self.FOOTER, ["SPOOLMAN_S16", "SPOOLMAN_S17"])
            raise SpoolmanError("HTTP 404", refused=True)

        self.spoolman.use = refused
        with self.assertRaises(BookedInPartError) as caught:
            self.book(self.FOOTER, ["SPOOLMAN_S16", "SPOOLMAN_S17"])
        self.assertIn("Book 1.2 g to spool 16 in Spoolman yourself", str(caught.exception))
        self.assertEqual(self.spoolman.uses, [(17, 0.4)])

    def test_a_save_that_failed_is_made_up_for_by_the_next_one(self):
        with self.ledger_fails_at(2):
            self.booking_fails(17, SpoolmanError("HTTP 404", refused=True))
        self.assertEqual(self.book(self.FOOTER, ["SPOOLMAN_S16", "SPOOLMAN_S17"]), [(1, 17, 0.40)])
        self.assertEqual(self.spoolman.uses, [(16, 1.23), (17, 0.4)])

    def test_an_export_does_not_wait_for_a_window_that_hangs(self):
        with (
            one_window(self.ledger.with_name("booked.lock"), self.fail),
            mock.patch("time.sleep") as sleep,
            mock.patch("time.monotonic", side_effect=itertools.count(0, 0.2).__next__),
        ):
            self.assertEqual(len(self.book(self.FOOTER, ["SPOOLMAN_S16", "SPOOLMAN_S17"])), 2)
        self.assertLessEqual(sleep.call_count, 3)  # all of it before the first request
        self.assertEqual(self.book(self.FOOTER, ["SPOOLMAN_S16", "SPOOLMAN_S17"]), [])

    def test_same_gcode_after_a_week_is_a_new_print(self):
        self.book(self.FOOTER, ["SPOOLMAN_S16", "SPOOLMAN_7"])
        self.assertEqual(len(self.book(self.FOOTER, ["SPOOLMAN_S16", "SPOOLMAN_7"], now=1000.0 + 8 * 86400)), 2)

    UNCONFIRMED = (
        "an earlier booking of this print wasn't confirmed. Check spool 16 in Spoolman: its 1.2 g may be booked or not"
    )

    def test_a_booking_orcaslicer_stopped_in_is_reported_by_the_next_export(self):
        stops = mock.patch.object(self.spoolman, "use", mock.Mock(side_effect=KeyboardInterrupt), create=True)
        with stops, self.assertRaises(KeyboardInterrupt):
            self.book(["; filament used [g] = 1.23\n"], ["SPOOLMAN_S16"])
        with self.assertRaises(BookedInPartError) as caught:
            self.book(["; filament used [g] = 1.23\n"], ["SPOOLMAN_S17"])  # another spool in the slot by now
        self.assertIn("Check spool 16 in Spoolman", str(caught.exception))
        self.assertEqual(self.book(["; filament used [g] = 1.23\n"], ["SPOOLMAN_S16"]), [])  # said once
        self.assertFalse(hasattr(self.spoolman, "uses"))

    def stopped_in_the_first(self, ids=("SPOOLMAN_S16", "SPOOLMAN_S17")):
        """OrcaSlicer stops while the first spool is being booked."""
        stops = mock.patch.object(self.spoolman, "use", mock.Mock(side_effect=KeyboardInterrupt), create=True)
        with stops, self.assertRaises(KeyboardInterrupt):
            self.book(self.FOOTER, list(ids))

    def test_an_unconfirmed_spool_is_named_when_another_fails_too(self):
        for refused in (True, False):
            with self.subTest(refused=refused):
                self.ledger.unlink(missing_ok=True)
                self.stopped_in_the_first()
                error = self.booking_fails(17, SpoolmanError("HTTP 500", refused=refused))
                self.assertIsInstance(error, BookedInPartError)
                self.assertTrue(str(error).startswith("HTTP 500"))
                self.assertIn(self.UNCONFIRMED, str(error))
                self.assertEqual("Check spool 17" in str(error), not refused)

    def test_an_unconfirmed_spool_that_is_gone_by_now_is_named_too(self):
        for ids in (["GFL99", "SPOOLMAN_S17"], ["GFL99", "SPOOLMAN_S404"]):
            with self.subTest(ids=ids):
                self.ledger.unlink(missing_ok=True)
                self.stopped_in_the_first()
                with self.assertRaises(BookedInPartError) as caught:
                    self.book(self.FOOTER, ids)
                self.assertIn(self.UNCONFIRMED, str(caught.exception))
                self.assertEqual(self.book(self.FOOTER, ids), [])  # said once

    def test_a_spool_never_tried_is_still_booked_after_the_report(self):
        both = ["SPOOLMAN_7", "SPOOLMAN_7"]  # per filament: Spoolman's list tells the spool
        self.stopped_in_the_first(both)
        with mock.patch.object(self.spoolman, "spools", lambda: []):  # both archived for a while
            with self.assertRaises(BookedInPartError):
                self.book(self.FOOTER, both)
            self.assertEqual(self.book(self.FOOTER, both), [])  # said once
        self.assertEqual(self.book(self.FOOTER, both), [(1, 17, 0.40)])
        self.assertEqual(self.book(self.FOOTER, both), [])

    def test_a_print_is_done_only_when_every_spool_was_tried(self):
        blue = filament(8, "SUNLU", "Blue", "PETG")
        red, last = self.spoolman.data[1], {"id": 18, "archived": False, "remaining_weight": 90.0, "filament": blue}
        both = ["SPOOLMAN_7", "SPOOLMAN_8"]
        for stopped in (True, False):
            with self.subTest(stopped=stopped):
                self.ledger.unlink(missing_ok=True)
                self.spoolman.uses = []
                self.spoolman.data = [red]  # filament 8 has no spool for now
                if stopped:
                    self.stopped_in_the_first(both)
                    with self.assertRaises(BookedInPartError):
                        self.book(self.FOOTER, both)
                else:
                    self.assertEqual(self.book(self.FOOTER, both), [(0, 17, 1.23)])
                self.assertEqual(self.book(self.FOOTER, both), [])
                self.spoolman.data = [red, last]
                self.assertEqual(self.book(self.FOOTER, both), [(1, 18, 0.40)])
                self.assertEqual(self.book(self.FOOTER, both), [])

    def booking_fails(self, spool, error, ids=("SPOOLMAN_S16", "SPOOLMAN_S17")):
        """The message of a booking whose request for `spool` ends in `error`."""
        use = self.spoolman.use

        def failing(spool_id, grams):
            if spool_id == spool:
                raise error
            use(spool_id, grams)

        with mock.patch.object(self.spoolman, "use", failing), self.assertRaises(SpoolmanError) as caught:
            self.book(self.FOOTER, list(ids))
        return caught.exception

    def test_a_refused_spool_is_booked_by_the_next_export_and_the_others_are_not_booked_twice(self):
        error = self.booking_fails(17, SpoolmanError("HTTP 404", refused=True))
        self.assertIsInstance(error, BookedInPartError)
        self.assertEqual(str(error), "HTTP 404. Booked before that: 1.2 g to spool 16")
        self.assertEqual(self.book(self.FOOTER, ["SPOOLMAN_S16", "SPOOLMAN_S17"]), [(1, 17, 0.40)])
        self.assertEqual(self.book(self.FOOTER, ["SPOOLMAN_S16", "SPOOLMAN_S17"]), [])
        self.assertEqual(self.spoolman.uses, [(16, 1.23), (17, 0.4)])

    def test_a_spool_whose_answer_got_lost_is_not_booked_again(self):
        error = self.booking_fails(16, SpoolmanError("timed out"))
        self.assertIsInstance(error, BookedInPartError)
        self.assertIn("Check spool 16 in Spoolman: its 1.2 g may be booked or not", str(error))
        with self.assertRaises(BookedInPartError) as caught:
            self.book(self.FOOTER, ["SPOOLMAN_S16", "SPOOLMAN_S17"])
        self.assertEqual(str(caught.exception), self.UNCONFIRMED + ". Booked now: 0.4 g to spool 17")
        self.assertEqual(self.spoolman.uses, [(17, 0.4)])
        self.assertEqual(self.book(self.FOOTER, ["SPOOLMAN_S16", "SPOOLMAN_S17"]), [])

    def test_nothing_booked_is_a_plain_error(self):
        self.assertNotIsInstance(self.booking_fails(16, SpoolmanError("HTTP 404", refused=True)), BookedInPartError)
        self.assertEqual(len(self.book(self.FOOTER, ["SPOOLMAN_S16", "SPOOLMAN_S17"])), 2)

    def test_nothing_is_booked_when_the_ledger_cannot_be_written(self):
        self.ledger.mkdir()
        with self.assertRaises(OSError):
            self.book(self.FOOTER, ["SPOOLMAN_S16", "SPOOLMAN_S17"])
        self.assertFalse(hasattr(self.spoolman, "uses"))

    def ledger_fails_at(self, write):
        """The ledger's `write`-th save fails."""
        saves = []

        def save(path, data):
            saves.append(path)
            if len(saves) == write:
                raise OSError("disk full")
            write_json(path, data)

        return mock.patch.object(gcode_module, "write_json", save)

    def test_a_ledger_that_stops_saving_names_what_is_booked(self):
        with self.ledger_fails_at(3), self.assertRaises(BookedInPartError) as caught:
            self.book(self.FOOTER, ["SPOOLMAN_S16", "SPOOLMAN_S17"])
        self.assertEqual(str(caught.exception), "disk full. Booked before that: 1.2 g to spool 16")
        self.assertEqual(self.book(self.FOOTER, ["SPOOLMAN_S16", "SPOOLMAN_S17"]), [(1, 17, 0.40)])
        self.assertEqual(self.spoolman.uses, [(16, 1.23), (17, 0.4)])

    def test_everything_booked_is_a_success_even_when_the_last_save_fails(self):
        with self.ledger_fails_at(5):
            self.assertEqual(len(self.book(self.FOOTER, ["SPOOLMAN_S16", "SPOOLMAN_S17"])), 2)
        self.assertEqual(self.book(self.FOOTER, ["SPOOLMAN_S16", "SPOOLMAN_S17"]), [])
        self.assertEqual(len(self.spoolman.uses), 2)

    def test_a_refused_spool_the_ledger_keeps_has_to_be_booked_by_hand(self):
        with self.ledger_fails_at(2):
            error = self.booking_fails(16, SpoolmanError("HTTP 404", refused=True))
        self.assertIsInstance(error, BookedInPartError)
        self.assertEqual(
            str(error),
            "HTTP 404. Book 1.2 g to spool 16 in Spoolman yourself: the next export will skip it (disk full)",
        )
        with self.assertRaises(BookedInPartError):
            self.book(self.FOOTER, ["SPOOLMAN_S16", "SPOOLMAN_S17"])
        self.assertEqual(self.spoolman.uses, [(17, 0.4)])

    def test_a_ledger_that_cannot_be_read_now_is_kept(self):
        self.book(self.FOOTER, ["SPOOLMAN_S16", "SPOOLMAN_S17"])
        kept = self.ledger.read_bytes()
        with unreadable("booked.json"), self.assertRaises(PermissionError):
            self.book(self.FOOTER, ["SPOOLMAN_S16", "SPOOLMAN_S17"])
        self.assertEqual(self.ledger.read_bytes(), kept)
        self.assertEqual(self.book(self.FOOTER, ["SPOOLMAN_S16", "SPOOLMAN_S17"]), [])

    def test_a_weight_that_is_no_number_books_nothing(self):
        # Booking only the other spool would pass for the whole print.
        for weight in ("inf", "nan", "1e999"):
            with self.subTest(weight=weight):
                lines = [f"; filament used [g] = {weight}, 0.40\n"]
                self.assertEqual(self.book(lines, ["SPOOLMAN_S16", "SPOOLMAN_S17"]), [])
        self.assertFalse(hasattr(self.spoolman, "uses"))
        self.assertFalse(self.ledger.exists())

    def test_other_presets_are_not_booked(self):
        self.assertEqual(self.book(self.FOOTER, ["GFL99", "Generic PLA"]), [])
        self.assertFalse(hasattr(self.spoolman, "uses"))


if __name__ == "__main__":
    unittest.main()
