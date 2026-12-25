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

The state is saved once before the presets are written: a list that waits for another printer is only there afterwards.

**Known gaps, accepted:** a sync killed after it has rewritten a preset for another printer and before it saves the state, a moment without network calls, can lose the waiting list. Two windows that save the same preset within the second before the plugin looks can still be mixed up; the second one's edit may have to be made again.

**Known gap, accepted:** a list that waits in the state for another printer is lost when 0.2.4 or older syncs in between: it drops what it doesn't know from the state. 0.2.4 itself keeps such a list in the preset, also where it doesn't fit. The way out, in the changelog: select the printer the list is for and sync before going back. It works for one number of nozzle types only: the other lists wait again.

**To check with OrcaSlicer 2.6,** which loads presets live: two windows opened together at the first run after the update.

**Why not simpler:** 0.1.0 to 0.2.2 turned every list into "off" or nothing. 0.2.3 sent no lists at all, because sending all-equal lists without knowing OrcaSlicer's memory undoes changes made in Spoolman. Writing the sent value into all variants of the edited preset makes its next save look like an edit of the others.

**Accepted cost:** tuning only High Flow gives the filament's other spools that value for Standard too. A Spoolman value always meant all variants.

**A wrong "off" stored by 0.2.2 and older** can't be told from a chosen one, so it isn't guessed at: the 0.2.3 changelog says how to check. Deleting the field in Spoolman and syncing brings the profile's value back (checked on real 0.23.1 and 0.27.1).
