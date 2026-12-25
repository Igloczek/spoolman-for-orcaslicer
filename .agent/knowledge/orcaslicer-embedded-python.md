# How OrcaSlicer runs the plugin's Python: file encoding and exceptions

Read in OrcaSlicer's source at v2.5.4 on 2026-12-23 (not run on Windows).

- **Default file encoding is the system's, not UTF-8.** `PythonInterpreter.cpp` starts Python 3.12 with
  `PyConfig_InitPythonConfig` and never sets `utf8_mode`, and the Windows manifest declares no UTF-8
  code page. So `read_text()`, `write_text()` and `open()` without `encoding=` use the ANSI code page
  on Windows (cp1252 in Western Europe). OrcaSlicer itself reads preset files as UTF-8 JSON, and every
  per-spool preset name contains `·`. Files shared with OrcaSlicer need an explicit `encoding="utf-8"`.
- **An exception in a slicing-pipeline capability fails the export.** `run_post_process_plugins`
  (`src/slic3r/GUI/PostProcessor.cpp`) turns any exception from `execute` at `psGCodePostProcess`, and
  a `RecoverableError` or `FatalError` result, into a `RuntimeError`. Only a success or skipped result
  lets the export through, so the booking step must catch everything it can meet, not just
  `SpoolmanError`.
- **The same capability also runs during slicing** (`PluginHooks.cpp`), where an exception becomes a
  `SlicingError`.
- **`print` can raise on Windows too**: stdout keeps the system's encoding, which has no `→` in cp1252,
  so `log()` escapes what the stream can't hold and never raises.

Up to 0.2.1 the plugin wrote its presets, `state.json`, settings and `booked.json` in the system's
encoding. Valid UTF-8 doesn't prove a file is UTF-8: `ﾂｷ` in cp932 has the bytes of `·`.

- **Files only the plugin writes** (`read_own_json`): `write_json` escapes everything beyond ASCII, so any
  other character comes from 0.2.1 and the system's encoding goes first. 0.2.1 still reads these files after
  a downgrade. Never write them with `ensure_ascii=False`.
- **In the C locale Python turns UTF-8 mode on**, so 0.2.1 wrote UTF-8 under the Linux AppImage although
  `locale.getencoding()` says ASCII there (`legacy_encoding`).
- **Look at the bytes before using the system's encoding** (`raw.isascii()`): the Linux AppImage runs with
  `LC_ALL=C`, where that codec isn't loaded yet; importing it made OrcaSlicer 2.5.4 ask the user for a
  permission ("Python audit event open") at every start.
- **Presets** (`read_preset`): OrcaSlicer rewrites them as UTF-8, so the name decides, which is always the
  file's name, then the order of the keys: OrcaSlicer sorts them, the plugin doesn't. The sync writes a preset that isn't proper UTF-8 again even when nothing changed, because
  OrcaSlicer can't read it.
- **Unreadable is not missing** (`read_file`): on Windows another program can lock a file for a moment. Only a
  missing file reads as None; any other `OSError` stops the sync or booking, so nothing gets replaced.
- **Two windows are two processes** with the same `state.json`. `lock.py` keeps them apart with a lock of the
  operating system (`flock`, `msvcrt.locking`), which is freed when OrcaSlicer crashes. OrcaSlicer 2.5.4 asks for
  no permission for it (`audit_event_categories` in `PluginAuditManager.cpp` doesn't list those events; seen in
  the Linux AppImage on 2026-12-25, the lock itself runs in CI on
  Windows and macOS, OrcaSlicer there wasn't tried). A window that hangs with
  the lock makes the others wait; they say so after 10 seconds. A lock file that is only created and deleted would stay after a crash.
