# One Spoolman value stands for every extruder variant

**Decision:** a Spoolman field holds one value, and it applies to all extruder variants (nozzle types) of a preset. An edit in OrcaSlicer sends one value or none:

- all variants equal: that value; the changed variants share one new value: that one;
- back to the profile's own unequal values, or a variant cleared (`nil`): the field is cleared;
- several new values: nothing is sent, they stay in that preset and the plugin says so.

The edited preset keeps its own list until Spoolman holds another value than the one it sent; then that replaces the list. A list with several new values stays for good. What counts as changed is measured from the last shared value, not from the previous save: undo one of two tuned nozzle types and the other one is the edit that is sent. When the profile for another printer has another number of variants, a list waits in the state and is used again when it fits. Other spools get the value for every variant.

**What counts as an edit** (`edits.py`): a difference from what OrcaSlicer has in memory, not from the file. OrcaSlicer 2.5 writes every setting from memory, so after a sync changed a file, each save without a restart brings the old value back. The plugin reads that memory from OrcaSlicer (`preset_in_memory`; the selected preset through `get_selected_preset`, because `find_preset` returns its unsaved changes) when it starts, at each sync before it reads the files, and after each save. A save that matches an older value is put right in the file and never sent. The state keeps this per open OrcaSlicer, for a second window and for a save missed at closing. A window that loaded a preset before another window's sync changed the file is recognised when the plugin first looks at it: the file is as the sync left it, the memory is older.

**When it can't know, it sends nothing:** without state, from a window the state doesn't know, when a value in the file isn't the one this OrcaSlicer has in memory (another window wrote it, and only that one knows what was changed), when a save from a closed OrcaSlicer would mean another value there, and at the first look after an update from a version without this state. A difference found then stays in the preset, the plugin names it once, and the next change in Spoolman replaces it. The next edit is sent as usual. Sending "obvious" one-variant edits at the first look was tried and rejected: it undid a value entered in Spoolman since, and sent a list OrcaSlicer had from another printer's profile.

**Known gap, accepted:** a spool that comes back from the archive while two windows are open, with a save the plugin missed in one of them, can still send an old value. 1,500 random sequences without that combination send none. Going back to an old value while Spoolman is down is also lost: the next sync restores Spoolman's value.

**Why memory decides who wrote a file:** comparing with the values each window started from was tried first. It kept sending wrong values in one more combination of two windows after another. OrcaSlicer 2.5.4 gives all 38 synced settings in memory as it writes them (checked with percentages, choices and notes with quotes and line breaks); a setting added later needs the same check, or its edits stay local.

**Order of writes in a sync:** the state first, then the presets, then the state again. With the presets first, a sync that broke off (or a state file that couldn't be written) left the plugin's own values looking like edits, and it sent them. The first state keeps the old `built`, notes the synced values each file still holds (`sessions.replaced`), what is being written (`writing`) and an unfinished rename (`renaming`). If it can't be saved, no preset is changed. After a rename that broke off, the new preset counts once OrcaSlicer has deleted the old one; until then the old one stays and the next sync removes the new one. A new preset counts once its file is there. When a preset name passes to another spool and the sync breaks off, the state has both under that name: a save goes to the spool whose `filament_id` the file carries. A full sync checks the same before it takes edits from a file. An entry follows its preset: when a filament joins or leaves a shared profile and keeps its preset name and `filament_id`, the entry moves to the new key with everything it holds and the new list of filaments; when the name changes, the first state already marks the old preset as removed.

**A save touches only the plugin's own preset, as OrcaSlicer last wrote it:** `push_saved` checks `is_ours` like a full sync, so a preset the user made under a plugin preset's name is neither sent nor put right. An old value is put right in the file as it is at that moment, not in the copy read before Spoolman was asked, so a newer save isn't lost.

**Whenever the recorded file value changes, every OrcaSlicer that didn't write it is recorded as holding the earlier one** (`record` in `edits.py`), also when the value stays local. Without that, two windows saving the same preset within a second could send an old value later. "Send nothing while two windows are open" was rejected: the plugin can't tell reliably how many are open, and after a crash a user with one window would silently stop sharing edits.

**Known gap, accepted:** two windows save the same preset within the second before the plugin looks, and the first overwrites the second's edit. If the value then changes in Spoolman and the first window syncs, the second window's next save sends its edit late, over the newer value. It is a real edit, not an old value.

**Known gap, accepted:** while another window saves the same preset, two quick saves in one window (0.95, then back to 0.93) before the plugin has seen the first can leave 0.95 in the preset file. Spoolman stays correct. That window still shows 0.93, and saving 0.93 there again doesn't help: it is taken for old memory. The way out: save another value first and then 0.93, or restart that window and set 0.93. The only notice is the other window's, that the setting stays in this preset.

**Known gap, accepted:** a sync that stops after it has sent an edit and before its first save of the state sends that edit again next time, over a value entered in Spoolman since. For as long as the state file can't be saved (a full disk, a locked or read-only file), every sync does so: a newer value entered in Spoolman doesn't last. Each sync shows the error and lists the edit under "Saved to Spoolman".

**Known gap, accepted:** when the plugin puts an old value right, it reads the preset file again and writes it at once. An OrcaSlicer save that lands between those two steps is overwritten: the plugin can't lock OrcaSlicer's files.

**Known gap, accepted:** a list that waits in the state for another printer is lost when 0.2.4 or older syncs in between: it drops what it doesn't know from the state. 0.2.4 itself keeps such a list in the preset, also where it doesn't fit. The way out, in the changelog: select the printer the list is for and sync before going back. It works for one number of nozzle types only: the other lists wait again.

**To check with OrcaSlicer 2.6,** which loads presets live: two windows opened together at the first run after the update.

**Why not simpler:** 0.1.0 to 0.2.2 turned every list into "off" or nothing. 0.2.3 sent no lists at all, because sending all-equal lists without knowing OrcaSlicer's memory undoes changes made in Spoolman. Writing the sent value into all variants of the edited preset makes its next save look like an edit of the others.

**Accepted cost:** tuning only High Flow gives the filament's other spools that value for Standard too. A Spoolman value always meant all variants.

**A wrong "off" stored by 0.2.2 and older** can't be told from a chosen one, so it isn't guessed at: the 0.2.3 changelog says how to check. Deleting the field in Spoolman and syncing brings the profile's value back (checked on real 0.23.1 and 0.27.1).
