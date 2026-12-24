import unittest

from spoolman_for_orcaslicer.config import CHOICES, PERCENTS
from spoolman_for_orcaslicer.values import canonical, encode_extra


class CoolingSettingsTest(unittest.TestCase):
    def test_shrink_round_trips_as_a_number(self):
        self.assertEqual(encode_extra({"field_type": "float"}, ["99.67%"]), "99.67")
        self.assertIn("filament_shrink", PERCENTS)

    def test_overhang_threshold_is_stored_as_written(self):
        definition = {"field_type": "choice", "choices": CHOICES["overhang_fan_threshold"]}
        self.assertEqual(canonical(["50%"]), "50%")
        self.assertEqual(encode_extra(definition, ["50%"]), '"50%"')
