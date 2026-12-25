# Preset names carry no Spoolman ids, unless two would clash

**Decision:** per-spool presets are named `<vendor> <material> <name> · <grams> g` (grams rounded to 50), per-filament presets `<vendor> <name>` or their shared `orca_profile` label. A Spoolman id (`#<id>` before " · ") is added only when two presets would get the same name, or one would match a system preset's name (`unique_names`).

**What counts as a clash (council, 2026-12-25, #58 and #55):** a name is taken while another preset has it, also when it is out of date (OrcaSlicer 2.5 can't rename) or given up in the same sync. Whoever wants a taken name gets its own id; the preset that has it keeps it, or moves on to its own new name in a live sync. Only a new preset may take the exact name of one removed in the same sync: OrcaSlicer moves filament slots with a rename, so a renamed one could pull a slot to another spool. Names that differ only in case are one file on Windows and macOS and count as the same. Where two spools already share a preset (up to 0.2.4), the one whose id is in the file keeps it; while that file can't be read, both wait and the other presets are synced.

Accepted: an edit saved for the other spool in the moment such a repair runs is named, not sent, and one of a setting without a Spoolman field is lost without a message; after such a repair a slot can point to the other spool, so the changelog asks to check it; on 2.5 an id can stay in a name after the clash is over, counted in the notice about outdated names; two spools that pass names on in one sync need one more rename at the next; a name that changes only in case is not renamed; going back to 0.2.4 can share presets again, and the next sync with a newer version repairs it.

**Why:** the maintainer, 2026-12-11 (e33e803): ids in every name were noise he never asked for; they're needed only to tell duplicates apart.

**How to apply:** identity lives in the filament id (`SPOOLMAN_S<spool>` / `SPOOLMAN_<filament>`), never in the name, so renames are safe. Naming changes are public API (council).
