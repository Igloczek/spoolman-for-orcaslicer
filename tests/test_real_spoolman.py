"""The real path: the plugin's own HTTP client, sync, push and booking against recorded Spoolman releases.

The recordings come from real Spoolman servers (dev/record_spoolman.py): the oldest supported release
and the latest one recorded. A change to what the plugin asks Spoolman fails here until it is
recorded again against the real servers.
"""

import json
import tempfile
import unittest
from pathlib import Path

from .real_spoolman import FIXTURES, SEED, Replay, scenario

RECORDINGS = sorted(FIXTURES.glob("spoolman-*.json"))


class RealSpoolman(unittest.TestCase):
    def test_oldest_supported_release_is_recorded(self):
        self.assertIn("spoolman-0.23.1.json", [p.name for p in RECORDINGS])
        self.assertGreaterEqual(len(RECORDINGS), 2, "record the latest Spoolman release too")

    def test_recorded_scenarios_replay(self):
        for path in RECORDINGS:
            recording = json.loads(path.read_text(encoding="utf-8"))
            with self.subTest(spoolman=recording["spoolman"]):
                replay = Replay(recording["exchanges"])
                try:
                    with tempfile.TemporaryDirectory() as tmp:
                        outcome = scenario(replay.url, Path(tmp))
                finally:
                    replay.close()
                self.assertEqual(replay.mismatches, [])
                self.assertEqual(replay.position, len(recording["exchanges"]), "requests the plugin no longer makes")
                self.assertEqual(outcome, recording["outcome"])
                self.assertEqual(outcome["errors"], [])
                # One preset per active spool; the archived one gets none.
                self.assertEqual(len(outcome["created"]), sum(not archived for *_, archived in SEED["spools"]))
                self.assertEqual(outcome["second"], {"created": [], "updated": [], "pushed": []})
                self.assertEqual(outcome["third"]["pushed"], [])
                self.assertEqual(outcome["preset"]["filament_z_hop"], ["nil"])
                self.assertEqual([[tool, ours] for tool, ours, _ in outcome["booked"]], [[0, True], [1, False]])

    def test_real_spoolman_kept_other_fields_and_booked(self):
        for path in RECORDINGS:
            recording = json.loads(path.read_text(encoding="utf-8"))
            with self.subTest(spoolman=recording["spoolman"]):
                after = recording["after"]
                # Spoolman 0.23 replaces `extra` on PATCH: the field another tool wrote must survive.
                self.assertEqual(after["filament"]["other_tool"], '"keep me"')
                self.assertEqual(after["filament"]["orca_filament_flow_ratio"], "0.95")
                # Set, then cleared in OrcaSlicer: gone, whether this release replaces or merges `extra`.
                self.assertNotIn("orca_filament_z_hop", after["filament"])
                seeded = {str(i + 1): grams for i, (_, grams, archived) in enumerate(SEED["spools"]) if not archived}
                booked = {str(i + 1): g for i, (_, _, g) in enumerate(recording["outcome"]["booked"])}
                for sid, grams in seeded.items():
                    self.assertAlmostEqual(after["remaining"][sid], grams - booked[sid], places=2)


if __name__ == "__main__":
    unittest.main()
