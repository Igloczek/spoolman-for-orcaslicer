# Damaged files: what the plugin recovers, and known gaps

A power loss can leave a file that was just replaced empty or full of NUL bytes. Since the maintenance round of 2026-12-31 every state, settings, ledger, preset and `.info` file is flushed (`put_in_place` in `files.py`) before it replaces the old one. `os.fsync` raises no Python audit event, so OrcaSlicer asks for no permission (`audit_event_categories` in `PluginAuditManager.cpp`). Measured on an SSD under load: 124 flushes, about 5 ms each, for a first sync of 120 spools.

- **`state.json`** that is no JSON object, or has entries (or their main parts) of the wrong type, is made again from the plugin's own presets (`Syncer.recovered`), found by their filament id and a name that fits the spool, with other grams when only one file fits. A shared profile's preset is also found under the id of the filament that led it before. Copies the user saved under another name are not touched. A setting without a Spoolman field counts as edited and stays, a synced one that differs from Spoolman stays and is named; vendor, material and colour come from Spoolman. A missing file is a first run or a takeover, as before.
- **A preset file** that is empty or only NUL bytes and white space counts as missing and is written again. Any other content that doesn't parse may be a hand edit: it is never overwritten, and the message says it can't be read.

**Text from Spoolman** goes into presets through `one_line` (`presets.py`), which takes control characters out: OrcaSlicer's `PlaceholderParser.cpp` puts string settings into custom G-code as they are (read in the source, not run).

**Known gaps, accepted:**

- **A damaged `booked.json`** reads as empty, so the same G-code exported again within 7 days is booked again. Flushing makes that rare.
- **`settings.json` has the system's default permissions**, also when the Spoolman address holds a login: on a shared Linux or macOS computer other accounts may be able to read it.
- **`filament_notes` keeps its line breaks**, which are legitimate and synced on purpose. A printer profile whose custom G-code uses `{filament_notes[0]}` would send the later lines as commands, so there whoever can edit Spoolman can add G-code. No profile known to do that.
- After a damaged `state.json`, a spool that was also renamed in Spoolman, or whose preset can't be told from a copy that differs only in the grams, gets a new preset; the old one stays in the list with its edits until the user deletes it or another spool gets its name. The same goes for a preset whose spool was archived.
- When the sync that makes the state again finds no system profile for a filament, every synced setting of that preset counts as its own and is named; each follows Spoolman again once its `orca_` field or the preset changes.
- A wrong type deeper in `state.json` (inside `sessions`, `own` or `meant_for`) still fails the sync, and a damaged state in the plugin's folder from before its rename counts as missing. A crash causes neither: it leaves no valid JSON of another shape, and the takeover runs once.
- An empty preset file is taken over also when it was the user's own under a plugin preset's name; if it is in the Orca Cloud, that copy is replaced too.
- An edit that was only in a preset file that is now empty is gone; the sync lists the preset as added.
