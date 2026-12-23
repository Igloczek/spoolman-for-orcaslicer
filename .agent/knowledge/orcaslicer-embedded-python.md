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
