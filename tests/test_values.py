"""Values between Spoolman and OrcaSlicer."""

import unittest

from spoolman_for_orcaslicer.values import canonical, encode_extra, first_value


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

    def test_text_field_keeps_a_list_of_several(self):
        self.assertEqual(encode_extra({"field_type": "text"}, ["0.4", "0.5"]), '"[\\"0.4\\",\\"0.5\\"]"')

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


if __name__ == "__main__":
    unittest.main()
