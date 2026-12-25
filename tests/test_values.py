"""Values between Spoolman and OrcaSlicer."""

import unittest

from spoolman_for_orcaslicer.edits import shared_value
from spoolman_for_orcaslicer.naming import spool_preset_name
from spoolman_for_orcaslicer.values import canonical, decode_extra, encode_extra, first_value, same_setting


class Values(unittest.TestCase):
    def test_canonical(self):
        self.assertEqual(canonical(["250"]), canonical("250"))
        self.assertEqual(canonical('"; gcode\\n"'), canonical(["; gcode\n"]))
        self.assertEqual(canonical("0.950"), canonical(["0.95"]))
        self.assertEqual(canonical(["0.4", "0.50"]), [0.4, 0.5])  # a list of several stays a list
        self.assertEqual(canonical([]), [])
        self.assertIs(canonical(True), True)  # not text: as it is
        self.assertEqual(canonical('"unterminated\\"'), "unterminated\\")  # bad JSON: the quotes come off

    def test_encode_extra(self):
        self.assertEqual(encode_extra({"field_type": "integer"}, ["225"]), "225")
        self.assertEqual(encode_extra({"field_type": "float"}, ["0.95"]), "0.95")
        self.assertEqual(encode_extra({"field_type": "text"}, ["hello"]), '"hello"')
        self.assertEqual(encode_extra({"field_type": "boolean"}, ["1"]), "true")
        self.assertIsNone(encode_extra({"field_type": "float"}, ["nil"]))
        self.assertEqual(encode_extra({"field_type": "integer"}, ["45%"]), "45")

    def test_values_per_extruder_variant_fit_no_field(self):
        for kind in ("boolean", "integer", "float", "choice", "text"):
            for value in (["1", "0"], ["1", "1"], ["nil", "1"], ["nil", "nil"], []):
                with self.subTest(kind=kind, value=value):
                    self.assertIsNone(encode_extra({"field_type": kind, "choices": ["1", "0"]}, value))

    def test_shared_value(self):
        flow, profile = "filament_flow_ratio", "12,21,40"
        for saved, base, shared in (
            (["15", "21", "40"], profile, (True, "15")),
            (["15", "15", "40"], profile, (True, "15")),
            (["15", "16", "40"], profile, (False, None)),
            (["15", "15", "15"], profile, (True, "15")),
            (["12", "21", "40"], "15", (True, None)),  # the profile's own values again
            (["nil", "21", "40"], profile, (True, None)),
            (["15", "20", "40"], ["15", "20", "40"], (False, None)),
            (["15", "20", "40"], ["15", "20"], (False, None)),  # another number of variants
            ([], profile, (False, None)),
        ):
            with self.subTest(saved=saved, base=base):
                self.assertEqual(shared_value(flow, saved, base, profile), shared)

    def test_a_switch_that_cannot_be_read_is_not_off(self):
        for value in ("nil", "", "maybe", "2", None, ["1", "1", "x"], [["1", "1"]]):
            with self.subTest(value=value):
                self.assertIsNone(encode_extra({"field_type": "boolean"}, value))

    def test_same_setting(self):
        for one, other, text, same in (
            ("0.98,0.98", ["0.98", "0.98"], False, True),
            ("nil,nil", ["nil", "nil"], False, True),
            ("0.98", ["0.98", "0.98"], False, True),
            ("12,21", ["12", "21"], False, True),
            ("12,21", ["15", "21"], False, False),
            ("12,21", ["12"], False, False),
            ("1,1", [], False, False),
            ("1", [], False, False),
            ('"0,0\\n0,0";"0,0\\n0,0"', ["0,0\n0,0", "0,0\n0,0"], True, True),
            ('"a;b";"c"', ["a;b", "c"], True, True),
            ("0.04,3,3000", ["0.04,3,3000"], True, True),
            ("5,5", ["5"], True, False),
        ):
            with self.subTest(one=one, other=other):
                self.assertIs(same_setting(one, other, text), same)
                self.assertIs(same_setting(other, one, text), same)

    def test_value_that_does_not_fit_the_field_is_none(self):
        self.assertIsNone(encode_extra({"field_type": "choice", "choices": ["Normal Lift"]}, ["Spiral Lift"]))
        self.assertEqual(
            encode_extra({"field_type": "choice", "choices": ["Normal Lift"]}, ["Normal Lift"]), '"Normal Lift"'
        )
        self.assertIsNone(encode_extra({"field_type": "integer"}, ["hot"]))
        self.assertIsNone(encode_extra({"field_type": "float"}, ["fast"]))

    def test_first_serialized(self):
        self.assertEqual(first_value('"PLA";"PETG"'), "PLA")
        self.assertEqual(first_value("PLA"), "PLA")
        self.assertEqual(first_value('"Generic"'), "Generic")

    def test_numbers_that_are_not_finite_are_no_value(self):
        for number in ("nan", "inf", "1e999"):
            for kind in ("integer", "float"):
                with self.subTest(number=number, kind=kind):
                    self.assertIsNone(encode_extra({"field_type": kind}, number))
        for grams in (float("nan"), float("inf"), 10**400):
            self.assertEqual(spool_preset_name({"id": 1, "remaining_weight": grams}), "Spool")

    def test_deeply_nested_extra_stays_text(self):
        self.assertIsInstance(decode_extra("[" * 200_000), str)


if __name__ == "__main__":
    unittest.main()
