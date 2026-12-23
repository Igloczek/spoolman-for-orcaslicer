# A live check in OrcaSlicer without a desktop

Done on 2026-12-23 with v2.5.4 for #34. It needs no real printer, Spoolman or OrcaSlicer profile.

- **Where:** the Linux AppImage (check its digest, then `--appimage-extract` and `chmod -R a+rX`) in an `ubuntu:24.04` container with `xvfb`, `openbox`, `xdotool`, `imagemagick`, `dbus-x11`, `libwebkit2gtk-4.1-0`, `libopengl0`, `libgl1-mesa-dri`, `libmspack0t64` and `gstreamer1.0-plugins-base`. Spoolman runs in a second container on the same Docker network, seeded with `dev/record_spoolman.py`'s `seed()`.
- **Start:** `LIBGL_ALWAYS_SOFTWARE=1 WEBKIT_DISABLE_COMPOSITING_MODE=1 WEBKIT_DISABLE_SANDBOX_THIS_IS_DANGEROUS=1 dbus-run-session AppRun --datadir <dir> cube.stl`. An `OrcaSlicer.conf` with `app.language`, `models` (vendor `Custom`, model `Generic Klipper Printer`) and `presets` skips the setup wizard.
- **Plugin:** copy the built file to `<dir>/orca_plugins/spoolman_for_orcaslicer.py/`, then activate it once in the Plugins window and allow threads and the Spoolman host. The first request to a new host is refused and only then asks for permission. Settings can be written to `orca_plugins/plugin_data/spoolman_for_orcaslicer/settings.json` while it runs.
- **Presets:** a user printer preset inheriting `MyKlipper 0.4 nozzle` with `host_type` `octoprint` and `print_host` at a fake host, and a process preset with `"slicing_pipeline_plugin": ["Set active Spoolman spool"]`.
- **Export:** only Print > Upload to the fake host (`GET /api/version`, `POST /api/files/local`), which looks at the G-code in memory. The booking step runs then, not while slicing.
- **Log:** the plugin's `print` lines are in OrcaSlicer's stdout, not in `<dir>/log`.
