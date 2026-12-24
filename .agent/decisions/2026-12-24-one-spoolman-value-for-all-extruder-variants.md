# One Spoolman value stands for every extruder variant

**Decision:** a Spoolman field holds one value, and it applies to all extruder variants (nozzle types) of a preset. An edit in OrcaSlicer sends one value or none:

- all variants equal: that value; the changed variants share one new value: that one;
- back to the profile's own unequal values, or a variant cleared (`nil`): the field is cleared;
- several new values: nothing is sent, they stay in that preset and the plugin says so.

The edited preset keeps its own list until Spoolman holds another value than the one it sent; then that replaces the list. A list with several new values stays for good. When the profile for another printer has another number of variants, a list waits in the state and is used again when it fits. Other spools get the value for every variant.

**What counts as an edit** (`edits.py`): a difference from what OrcaSlicer has in memory, not from the file. OrcaSlicer 2.5 writes every setting from memory, so after a sync changed a file, each save without a restart brings the old value back. The state keeps what each run of OrcaSlicer holds (`sessions`; two windows can be open), also for the preset of an archived spool. A save that matches is put right in the file and never sent. Five seconds after a start, before any sync, the plugin compares the files with the state: a save it missed when OrcaSlicer closed is either old memory or an edit still to send (`pending`). A session not seen for 30 days is forgotten.

**Why not simpler:** 0.1.0 to 0.2.2 turned every list into "off" or nothing. 0.2.3 sent no lists at all, because sending all-equal lists without knowing OrcaSlicer's memory undoes changes made in Spoolman. Writing the sent value into all variants of the edited preset makes its next save look like an edit of the others.

**Accepted cost:** tuning only High Flow gives the filament's other spools that value for Standard too. A Spoolman value always meant all variants.

**After an update** from a version without this state, a list that is all-equal or the profile's own can't be told from old memory: it stays in the preset, the sync names it once, and the next change in Spoolman replaces it.

**A wrong "off" stored by 0.2.2 and older** can't be told from a chosen one, so it isn't guessed at: the 0.2.3 changelog says how to check. Deleting the field in Spoolman and syncing brings the profile's value back (checked on real 0.23.1 and 0.27.1).
