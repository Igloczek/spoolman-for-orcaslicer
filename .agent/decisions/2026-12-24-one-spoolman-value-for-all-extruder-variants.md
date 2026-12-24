# One Spoolman value stands for every extruder variant

**Decision:** a Spoolman field holds one value, and it applies to all extruder variants (nozzle types) of a preset. The plugin compares a saved preset with its own values per variant, so a list OrcaSlicer wrote with the same values is no edit. A list of several values is never pushed, not even when they are all the same or as a list in a text field: it stays in that preset and the plugin says so (`Report.kept`). A switch the plugin can't read is no value, never "off".

**Why**

- 0.1.0 to 0.2.2 turned any list into `false` for a switch and dropped it for a number, so every save of a preset built on a library profile wrote three wrong "off" values to Spoolman.
- Pushing a list whose values are all the same looks safe and isn't. OrcaSlicer writes every setting from memory: after a value changed in Spoolman and synced, a save without a restart holds the old value in all variants, and pushing it would undo the change for every spool.
- Clearing a field from `nil` in every variant would, on Spoolman 0.26 and newer (which merges `extra`), not stick, and the next sync would bring a wrong "off" to the last preset that was still right.

**Still open (pending):** edits of these settings in OrcaSlicer don't reach Spoolman. The agreed next step pushes the one new value the changed variants share, leaves the edited preset as it is, remembers what was sent, and guards against saves from old memory. It ships before adaptive pressure advance and the recommended nozzle temperatures ([#37](https://github.com/Igloczek/spoolman-for-orcaslicer/pull/37)) sync.

**A wrong "off" already stored** can't be told from a chosen one, so it isn't guessed at: the 0.2.3 changelog says how to check. Deleting the field in Spoolman and syncing brings the profile's value back (checked on real 0.23.1 and 0.27.1).
