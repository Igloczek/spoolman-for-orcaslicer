# A live check in OrcaSlicer without a desktop

Done on 2026-12-23 with v2.5.4 for #34. It needs no real printer, Spoolman or OrcaSlicer profile.

- **Where:** the Linux AppImage (check its digest, then `--appimage-extract` and `chmod -R a+rX`) in an `ubuntu:24.04` container with `ca-certificates`, `xvfb`, `xauth`, `openbox`, `xdotool`, `imagemagick`, `dbus-x11`, `libwebkit2gtk-4.1-0`, `libopengl0`, `libgl1-mesa-dri`, `libmspack0t64` and `gstreamer1.0-plugins-base`. Spoolman runs in a second container on the same Docker network, seeded with `dev/record_spoolman.py`'s `seed()`.
- **Start:** export `LIBGL_ALWAYS_SOFTWARE=1 WEBKIT_DISABLE_COMPOSITING_MODE=1 WEBKIT_DISABLE_SANDBOX_THIS_IS_DANGEROUS=1 SSL_CERT_FILE=/etc/ssl/certs/ca-certificates.crt` (without the last one a question about certificates comes first), then run `xvfb-run -s "-screen 0 1600x1000x24" dbus-run-session sh -c 'openbox & squashfs-root/AppRun --datadir <dir> cube.stl'` in the folder the AppImage was extracted in. Run `xdotool` and `import` inside that session too: they need its `DISPLAY` and `XAUTHORITY`. An `OrcaSlicer.conf` with `app.language`, `models` (vendor `Custom`, model `Generic Klipper Printer`) and `presets` skips the setup wizard.
- **Plugin:** copy the built file to `<dir>/orca_plugins/spoolman_for_orcaslicer.py/`, then activate it once in the Plugins window and allow threads and the Spoolman host. The first request to a new host is refused and only then asks for permission. Settings can be written to `orca_plugins/plugin_data/spoolman_for_orcaslicer/settings.json` while it runs.
- **Presets:** a user printer preset inheriting `MyKlipper 0.4 nozzle` with `host_type` `octoprint` and `print_host` at a fake host, and a process preset with `"slicing_pipeline_plugin": ["Set active Spoolman spool"]`.
- **Export:** only Print > Upload to the fake host (`GET /api/version`, `POST /api/files/local`), which looks at the G-code in memory. The booking step runs then, not while slicing.
- **Log:** the plugin's `print` lines are in OrcaSlicer's stdout, not in `<dir>/log`.
- **OrcaSlicer 2.6 (live renames):** the same container runs the nightly's Ubuntu 24.04 AppImage; done on 2026-12-25 with 2.6.0-dev build db9ef468 for #55 and #53. At the first start allow the plugin to call OrcaSlicer's tools. New presets load at the second start. Only **Sync Spoolman** from the speed dial (Space on the plate) renames live; it asks once whether to run. To see which preset a filament slot holds, open its list.
- **Two windows:** start a second OrcaSlicer with the same `--datadir` in the same session. `docker pause` on Spoolman keeps the first sync, and so its lock, going for up to 10 seconds. `/proc/locks` and `/proc/<pid>/fd` show who holds `state.lock` and who waits.
- **Window position:** without a stored one, OrcaSlicer can open partly off the screen, and scripted clicks miss. Once it is up, run `xdotool windowmove <id> 0 0 windowsize <id> 1600 1000`. For a project to save or open, pass a file after `--datadir <dir>`.

## On macOS over ssh

Done on 2026-12-25 with 2.5.3 and 2.6.0-dev for #53 and #55, next to an OrcaSlicer in use, which it left alone.

- **Start:** `launchctl bootstrap gui/<uid>` with a plist that runs `sandbox-exec -f <profile> …/OrcaSlicer --datadir <dir>`. Set `HOME` and `CFFIXED_USER_HOME` to a scratch folder.
- **Sandbox profile:** deny outbound network, then allow `localhost:<port>` for each port needed. Allowing `localhost:*` and denying one port afterwards blocked all of localhost. Also deny the Keychain services and the real OrcaSlicer folder. Test the profile before the first start.
- **2.6:** add `--mcp --mcp-port <port>`; the token is in `<datadir>/mcp/token`. `action_run`, `preset_save`, `filament_list`, `dialog_answer` and `widget_list {include_web: true}` cover syncs, saves, slots, messages and the Spoolman tab.
- **2.5.3** has no MCP server: use a helper plugin with full access that posts `NSEvent` clicks, and `orca.host.preset.filament.begin_update()` for edits. Give all values of a setting that has one per nozzle type.
- **Two processes** can share one `--datadir`; give each its own MCP port.
- **A save during a sync:** delay Spoolman's PATCH by less than the plugin's 10-second timeout while another preset's edit is waiting. A proxy in front of Spoolman must pass `Host` through, or Spoolman refuses writes from its own page with 403.
- **A live load that takes seconds** needs about 120 spools. Keep test temperatures within OrcaSlicer's limits, or its safety question stops the save.
