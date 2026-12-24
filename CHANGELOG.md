# Changelog

All notable changes are documented here. This project follows Semantic Versioning.

## Unreleased

Tune a filament's cooling once, and every spool of it gets the settings.

### Added

- **More cooling settings sync.** No cooling for the first layers, full fan speed at layer, keep fan always on, the layer times for the fan and for slowing down, min print speed, and the fan for overhangs and bridges. Thanks to @astranberg for this and the settings below (#37).
- **Shrinkage, adaptive pressure advance and temperature limits sync too.** Shrinkage in XY and Z, the adaptive pressure advance switches, measurements and bridge value, the softening temperature and the recommended nozzle temperature range. Edit the measurements in OrcaSlicer: Spoolman's field has a single line. In profiles with one value per nozzle type, what you edit in OrcaSlicer for adaptive pressure advance and the recommended temperatures stays in that preset.

### Changed

- **Your earlier edits to these settings are shared on the first sync.** Values you changed in OrcaSlicer are saved to Spoolman and apply to every spool of that filament, and to filaments with the same `Orca: Profile`. If two spools had different values, one of them wins: check those filaments after updating. Presets you never edited send nothing to Spoolman, but they get the values you set on another spool of the same filament.

## 0.2.4 - 2026-12-24

Clearing a setting in OrcaSlicer now works with Spoolman 0.26 and newer.

### Fixed

- **A setting you clear in OrcaSlicer is cleared in Spoolman too.** Spoolman 0.26 and newer kept the old value, and the next sync brought it back. If that happened to you, clear the setting once more after updating. Checked with real Spoolman 0.23.1 and 0.27.1 servers, not inside OrcaSlicer. Settings with one value per nozzle type still stay in the preset you edit.

**Coming from 0.2.2 or older?** Please also [check three settings](https://github.com/Igloczek/spoolman-for-orcaslicer/releases/tag/v0.2.3) that those versions may have turned off in Spoolman. Updating doesn't correct them.

**Update:** download `spoolman_for_orcaslicer.py` below and install it in OrcaSlicer under **Plugins**, replacing the old one, then run **Sync Spoolman**. Your settings and presets stay.

## 0.2.3 - 2026-12-24

Saving a preset no longer turns settings off in Spoolman. **Please check three settings after updating**, see below.

### Fixed

- **Saving a preset no longer writes "off" for settings you didn't touch.** Many OrcaSlicer profiles, including its Generic ones, hold one value per nozzle type. With those, versions 0.1.0 to 0.2.2 turned off pressure advance, wipe while retracting and retract on layer change in Spoolman whenever you saved any change, and the next sync gave that to the filament's other spools.
- **You now see when an edit stays in one preset.** With these profiles, settings such as flow ratio, pressure advance and nozzle temperature never went to Spoolman when you edited them in OrcaSlicer, and nothing said so. They still don't, because Spoolman holds one value for all nozzle types, but the plugin tells you. To share such a setting, set it in Spoolman.

### Check these three settings after updating

An earlier version may have turned them off in Spoolman, and the plugin can't tell that from an "off" you chose. In Spoolman, look at `Orca: Enable pressure advance`, `Orca: Wipe while retracting` and `Orca: Retract on layer change`:

- **If you never set one of them on purpose,** delete that field in Spoolman (**Settings > Extra Fields > Filaments**). **This removes its value from every filament.** Then run **Sync Spoolman**: the plugin adds the field again, empty, and OrcaSlicer's own value applies.
- **If you did set it for some filaments,** don't delete the field. Correct the checkbox on each filament, then run **Sync Spoolman**.

Restart OrcaSlicer when the sync asks for it.

**A preset you edited keeps its own value.** To make it follow Spoolman again, run **Sync Spoolman** first and restart OrcaSlicer, then set Spoolman's value for every nozzle type in that preset and save it.

**Update:** download `spoolman_for_orcaslicer.py` below and install it in OrcaSlicer under **Plugins**, replacing the old one, then run **Sync Spoolman**. Your settings and presets stay.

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
