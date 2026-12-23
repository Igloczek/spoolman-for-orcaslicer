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
encoding. `read_json` falls back to it for a file that isn't UTF-8 (else `is_ours` would take our own
preset for the user's), and the sync writes such a preset again as UTF-8 even when nothing changed,
because OrcaSlicer can't read it. `write_json` escapes everything beyond ASCII, so 0.2.1 still reads the
files after a downgrade.
