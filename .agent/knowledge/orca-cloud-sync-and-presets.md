# Plugin presets: where OrcaSlicer keeps them, and its cloud sync

**Folder.** OrcaSlicer keeps a user preset without a parent (`inherits` empty, which every plugin preset is) in `<user filament folder>/base/`, and loads `base/` first: a file of the same name in the folder root is never loaded ("Preset already present"). `PresetCollection::path_from_name(..., detach)` and `load_presets` in `src/libslic3r/Preset.cpp`, the same in 2.5.3 and the 2.6 nightlies. Until 0.2.0 the plugin wrote to the folder root, so after a restart OrcaSlicer kept loading the older `base/` copy: Spoolman values never arrived, and edits saved in OrcaSlicer (written to `base/`) were never seen. 0.2.1 writes to `base/`, and `adopt_stray_presets` cleans up the root copies once (the newer copy wins). The user filament folder is derived from any user preset's file with `filament_folder`, which strips a `base/` level.

**A preset file OrcaSlicer can't read** (damaged, half-written) was deleted with its `.info` at the next start up to 2.5.4. From 2.5.5 (OrcaSlicer#17936) it stays on disk and is only logged, so nothing but the plugin or the user clears it away. Read in the source on 2026-12-31; a 2.6 nightly of that day kept such a file too (run), 2.5.5 itself was not run.

A user preset in OrcaSlicer has a `.info` file next to its `.json`; signed in to the Orca cloud, OrcaSlicer syncs presets by it (`presets.py`):

- An **`.info` without its preset** is a request to delete the cloud copy: OrcaSlicer 2.5.4 scans for them once at startup (`scan_orphaned_info_files`), whatever their `sync_info`. Never leave one, not even between two steps (`adopt_stray_presets`).
- A preset the plugin creates gets **no `.info`**: OrcaSlicer uploads it as new. A `setting_id` without `sync_info` would look uploaded already, and the cloud sync would delete it as removed elsewhere.
- Updating a preset that has a `setting_id` sets `sync_info = update` and a new `updated_time`; removing one sets `sync_info = delete`, so the cloud copy goes too.
- Presets the plugin didn't write are never changed (`is_ours`: only a preset whose `filament_id` starts with `SPOOLMAN_`).
- Preset names may not contain `@` (it ties a preset to the printer named after it) or characters file systems reserve (`safe_name`); a name that matches a system preset gets the Spoolman id added (`unique_names`).
