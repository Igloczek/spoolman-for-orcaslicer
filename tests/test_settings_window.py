"""Saving a new address in the settings window, as OrcaSlicer runs it (see test_booking_step)."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN_SAVE = """
import json, sys, types
from pathlib import Path

storage, shown, saved = sys.argv[1:]
(Path(storage) / "settings.json").write_text(json.dumps({"spoolman_url": "http://old.test"}), encoding="utf-8")
space = types.SimpleNamespace
handlers = []

def create_window(on_message, **options):
    handlers.append(on_message)
    return space(post=print, close=lambda: None)

orca = types.ModuleType("orca")
orca.script = space(ScriptPluginCapabilityBase=object)
orca.slicing = space(SlicingPipelineCapabilityBase=object)
orca.pages = space(PagesPluginCapabilityBase=object)
orca.base, orca.plugin = object, lambda cls: cls
ui = space(NotificationLevel=space(RegularNotificationLevel="regular"), create_window=create_window)
ui.push_notification = lambda level, text: print("NOTIFICATION", text)
orca.host = space(plugin=space(storage=lambda: storage), ui=ui)
sys.modules["orca"] = orca

import tests
from spoolman_for_orcaslicer import app, plugin

app.start_sync = lambda **options: None
if shown == "shown":
    plugin.SpoolmanTab().get_ui()
app.Plugin.init()
app.open_settings()
handlers[0]({"action": "save", "url": saved})
print("SAVED", app.Plugin.settings()["spoolman_url"])
"""


class SaveAddress(unittest.TestCase):
    def save(self, shown, url):
        with tempfile.TemporaryDirectory() as storage:
            done = subprocess.run(
                [sys.executable, "-c", RUN_SAVE, storage, shown, url],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(done.returncode, 0, done.stderr[-500:])
        self.assertIn(f"SAVED {url}", done.stdout)
        return done.stdout

    def test_new_address_says_to_restart_once_the_tab_was_shown(self):
        self.assertIn("NOTIFICATION Restart OrcaSlicer", self.save("shown", "http://new.test"))

    def test_no_notice_when_the_tab_opens_the_right_address(self):
        self.assertNotIn("NOTIFICATION", self.save("shown", "http://old.test"))
        self.assertNotIn("NOTIFICATION", self.save("not shown", "http://new.test"))


if __name__ == "__main__":
    unittest.main()
