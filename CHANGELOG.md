# Changelog

All notable changes are documented here. This project follows Semantic Versioning.

## 0.3.1 - 2026-12-31

When a crash or a power loss damages the plugin's sync record, settings you changed in OrcaSlicer now stay, and one bad entry in Spoolman no longer stops the sync of your other spools.

### Fixed

- **Your own settings survive a damaged sync record.** After a crash or a power loss the plugin's `state.json` could be unreadable, and the next sync quietly put settings without a Spoolman field, such as a start G-code you had changed in a plugin preset, back to the profile's. They now stay, and the sync tells you what happened.
- **An empty preset file no longer blocks its spool.** The plugin writes a preset that a power loss left empty again, without the settings that were only in that file. One that has content but can't be read is left alone, and the message now says that instead of calling it a preset of yours.
- **Files are less likely to end up damaged:** the plugin makes sure each one is on the disk before it replaces the old one.
- **One spool with an impossible remaining weight or a far too long name no longer stops the sync of all others.** The message names the spool to correct.
- **Line breaks in a Spoolman vendor name no longer get into presets,** where a printer profile that uses the vendor in its G-code would have sent the next line to the printer. Colours are taken only when they are hex digits.

**Coming from 0.2.4 or older?** Restart OrcaSlicer after the first sync and check your filament slots: spools that shared a preset now each get their own. The [0.3.0 notes](https://github.com/Igloczek/spoolman-for-orcaslicer/releases/tag/v0.3.0) list what else changed.

**Coming from 0.2.2 or older?** Please also [check three settings](https://github.com/Igloczek/spoolman-for-orcaslicer/releases/tag/v0.2.3) that those versions may have turned off in Spoolman. Updating doesn't correct them.

**Update:** download `spoolman_for_orcaslicer.py` below and install it in OrcaSlicer under **Plugins**, replacing the old one, then run **Sync Spoolman**. Your settings and presets stay.

## 0.3.0 - 2026-12-26

Flow ratio, pressure advance, nozzle temperature and retraction edited in OrcaSlicer now reach Spoolman with every profile.

### Changed

- **Edits of settings with one value per nozzle type go to Spoolman.** Many OrcaSlicer profiles, including its Generic ones, have those. Edit one nozzle type, and the filament's other spools get that value for every nozzle type; the preset you edited keeps its other values. Set different values for several nozzle types, and they stay in that preset, as before.
- **Edits you made before updating stay in their preset.** The first sync names them. To share one, enter the value in Spoolman, or change it once more in OrcaSlicer.
- **After you change the Spoolman address to another server, its presets are new ones,** also where spool numbers match. Restart OrcaSlicer before you edit them, and pick your filament slots again.
- **Going back to 0.2.4?** If you tuned nozzle types separately and switched to a printer with another number of them, that tuning is lost unless you select the first printer again and sync before you go back. This works for one printer: if you tuned several that differ in their number of nozzle types, note the values of the others first.
- **After you open an older project, check the marked changes before you save the preset.** Saving sends the project's older values to Spoolman, now also those with one value per nozzle type.
- **When two spools of a filament are edited before a sync, one value wins** and the sync names the spool whose edit it replaced.

### Fixed

- **Saving a preset no longer undoes a change made in Spoolman.** After a sync, OrcaSlicer 2.5 keeps the old value in memory until you restart it, and saving the preset wrote it back to Spoolman. The plugin now recognises the old value and puts the synced one back.
- **Saving a preset no longer makes the next sync report it as updated** when nothing in it changed.
- **A preset of your own stays yours when it replaces a plugin preset of the same name.** Saving it sent its settings to Spoolman.
- **An edit no longer reaches another filament.** It could when another spool took over the preset's name, when you changed the Spoolman address, or when a filament had just left a shared **Orca: Profile**. If an edit has no filament left to go to, the plugin now names the settings that weren't saved.
- **A filament that has just joined a shared Orca: Profile gets the next edit too,** without a sync in between.
- **A new spool no longer takes over an older spool's preset.** On OrcaSlicer 2.5 a preset keeps its name after a print, and a new spool with that many grams got the same name, so the older spool vanished from the list and prints with it were booked to the new one. With one preset per filament the same happened after renaming a filament in Spoolman. The new spool now gets its Spoolman id in the name: `JAYO PLA+ Black #21 · 550 g`. **If two spools shared a preset, the first sync gives each its own:** restart OrcaSlicer after it and check the filament slots that use one of them.
- **A filament slot stays with its spool when one spool gets the name another one just gave up** (OrcaSlicer 2.6 nightlies). The slot could switch to the other spool.
- **Two exports at the same moment in two OrcaSlicer windows are booked once each.** When booking by the slicer's estimate, exporting one of them again could book it a second time. On a drive that can't lock files, or when the other window hangs, this can still happen.
- **A change made in Spoolman while the plugin saves another setting stays.** With Spoolman 0.26 and newer, the plugin now sends only what you changed. Up to 0.25, or when the plugin can't read the version, it has to send the whole set of fields, so a change made within the same moment can still be lost.
- **Two OrcaSlicer windows no longer overwrite each other's sync state.** When both synced at the same moment, values you had set per nozzle type for another printer could be lost. One window now waits for the other, and tells you when that takes long. On a drive that can't lock files (some network drives), sync in one window at a time.
- **An edit you save while a sync runs is no longer overwritten.** The sync now checks each preset again right before it writes it, and leaves one you just saved for the next sync. One exception: if two spools shared a preset (see above), don't edit it until the first sync has finished.
- **A preset you have selected gets the values a sync brings** (OrcaSlicer 2.6 nightlies). It kept the old ones, and saving the preset put them back in Spoolman. Changes you haven't saved yet stay.
- **An edit is no longer lost when you archive its spool before the next sync.** The sync still sends it, as long as the filament has another active spool; otherwise it names the settings.

**Coming from 0.2.2 or older?** Please also [check three settings](https://github.com/Igloczek/spoolman-for-orcaslicer/releases/tag/v0.2.3) that those versions may have turned off in Spoolman. Updating doesn't correct them.

**Update:** download `spoolman_for_orcaslicer.py` below and install it in OrcaSlicer under **Plugins**, replacing the old one, then run **Sync Spoolman**. Your settings and presets stay.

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
