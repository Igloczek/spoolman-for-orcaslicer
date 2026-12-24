# Changelog

All notable changes are documented here. This project follows Semantic Versioning.

## Unreleased

Flow ratio, pressure advance, nozzle temperature and retraction edited in OrcaSlicer now reach Spoolman with every profile.

### Changed

- **Edits of settings with one value per nozzle type go to Spoolman.** Many OrcaSlicer profiles, including its Generic ones, have those. Edit one nozzle type, and the filament's other spools get that value for every nozzle type; the preset you edited keeps its other values. Set different values for several nozzle types, and they stay in that preset, as before.
- **The first sync after updating sends some edits you made earlier.** If you gave one nozzle type its own flow ratio, pressure advance, nozzle temperature or retraction, and Spoolman has no value for it, that value now goes to Spoolman and to the filament's other spools. Other differences stay in the preset and the sync names them: to share one, enter it in Spoolman.
- **When two spools of a filament are edited before a sync, the later one's value wins** and the sync names the other one.

### Fixed

- **Saving a preset no longer undoes a change made in Spoolman.** After a sync, OrcaSlicer 2.5 keeps the old value in memory until you restart it, and saving the preset wrote it back to Spoolman. The plugin now recognises the old value and puts the synced one back.
- **Saving a preset no longer makes the next sync report it as updated** when nothing in it changed.

## NEXT

Saving a preset no longer turns settings off in Spoolman.

### Fixed

- **Saving a preset no longer writes "off" for settings you didn't touch.** Many OrcaSlicer profiles, including its Generic ones, hold one value per nozzle type. With those, versions 0.1.0 to 0.2.2 turned off pressure advance, wipe while retracting and retract on layer change in Spoolman whenever you saved any change, and the next sync gave that to the filament's other spools.
- **You now see when an edit stays in one preset.** With these profiles, settings such as flow ratio, pressure advance and nozzle temperature never went to Spoolman when you edited them in OrcaSlicer, and nothing said so. They still don't, but the plugin tells you: Spoolman holds one value for all nozzle types. To share such a setting, set it in Spoolman. A preset you edited keeps its own value: to take Spoolman's there too, set that value for every nozzle type in the preset.
- **Clearing a setting in OrcaSlicer clears it in Spoolman 0.26 and newer too.** Spoolman kept the old value, and the next sync brought it back.

**Check these three settings after updating.** The plugin can't tell a wrong "off" from one you chose. In Spoolman, look at `Orca: Enable pressure advance`, `Orca: Wipe while retracting` and `Orca: Retract on layer change`:

- If you never set one of them on purpose, delete that field in Spoolman (**Settings > Extra Fields > Filaments**) and run **Sync Spoolman**. The plugin adds the field again, empty, and OrcaSlicer's own value applies. This removes the field's value from every filament.
- If you did set it for some filaments, correct the checkbox on each filament instead.

## 0.2.2 - 2026-12-24

Booking trouble no longer gets in the way of a print, and you now see the plugin's notifications.

### Fixed

- **Notifications appear in OrcaSlicer.** The plugin's messages, such as what was booked to which spool, only reached the log.
- **A booking problem no longer fails your export.** When Spoolman is unreachable or answers with something unexpected, the G-code is still exported or sent, and the reason is in the log.
- **An estimate that stops halfway isn't booked twice.** Exporting the same G-code again books only what is still missing. If the plugin can't tell whether a spool was booked, it names the spool so you can check it in Spoolman.
- **Presets with characters like `·` are saved the way OrcaSlicer reads them.** On Windows, names and settings with such characters could come out garbled. The first sync repairs existing presets and keeps your edits. Tested with a simulated Windows encoding, not on Windows itself.
- **A login with `/`, `?` or `#` in the address gets a clear hint.** The plugin tells you which characters to percent-encode, and no error message shows your password.

**Update:** download `spoolman_for_orcaslicer.py` below and install it in OrcaSlicer under **Plugins**, replacing the old one, then run **Sync Spoolman**. Your settings and presets stay.

## 0.2.1 - 2026-12-11

Settings from Spoolman now really reach OrcaSlicer.

### Fixed

- **Synced settings show up after a sync.** The plugin saved its presets where OrcaSlicer doesn't load them, so after "Updated … restart OrcaSlicer" OrcaSlicer kept the old values, and edits saved in OrcaSlicer never went back to Spoolman. Presets now go where OrcaSlicer looks, and the copies earlier versions left behind are cleaned up on the first sync.
- **The Spoolman tab works with a `user:password@` address.** The embedded page no longer contains your login, which some systems refuse to load; sign in when Spoolman asks.

**Update:** download `spoolman_for_orcaslicer.py` below and install it in OrcaSlicer under **Plugins**, replacing the old one, then run **Sync Spoolman**. Your settings and presets stay.

## 0.2.0 - 2026-12-11

The same plugin on a cleaner base: nothing changes in how it works.

### Changed

- **Built from a tested source.** The plugin file is now built from small, separately tested modules, and every release is tested both as source and as the exact file you download.
- **One link for the newest version.** [`releases/latest/download/spoolman_for_orcaslicer.py`](https://github.com/Igloczek/spoolman-for-orcaslicer/releases/latest/download/spoolman_for_orcaslicer.py) always gets the latest release.

**Update:** download `spoolman_for_orcaslicer.py` below and install it in OrcaSlicer under **Plugins**, replacing the old one. Your settings and presets stay.

## 0.1.0 - 2026-12-11

The first preview: your Spoolman spools, right in OrcaSlicer's filament list.

### Added

- **Pick a spool, not a filament.** Every spool shows up as a preset with the grams left, like `JAYO PLA+ Black · 550 g`.
- **Settings follow the spool.** Temperatures, flow, pressure advance, retraction and more are kept in Spoolman. Change them in OrcaSlicer and they go back to Spoolman.
- **Filament used is taken off the spool.** Klipper users get what the printer actually used; everyone else gets the slicer's estimate.
- **Spoolman inside OrcaSlicer.** A Spoolman tab next to Prepare, Preview and Device.
- **Your own presets are safe.** The plugin never touches presets you made yourself.

**Install:** download `spoolman_for_orcaslicer.py` below and add it in OrcaSlicer under **Plugins**.

Needs OrcaSlicer 2.5 or newer. Live updates and the Spoolman tab need a 2.6 nightly. 1.0.0 comes once OrcaSlicer 2.6 is out and everything is tested on it.
