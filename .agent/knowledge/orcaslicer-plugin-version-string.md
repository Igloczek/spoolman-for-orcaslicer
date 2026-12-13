# OrcaSlicer treats a plugin's version as a plain string

Checked 2026-12-13 against OrcaSlicer `main` (44305b1) and `v2.5.3`, `src/slic3r/plugin/`, when pre-release versions like `0.3.0-alpha.60.1` were introduced:

- `PluginFsUtils.cpp` (`read_python_plugin_metadata`) reads `version` from the PEP 723 header with `unquote_toml_string`: no parsing, no validation. Any string loads.
- The plugin's key is the file stem (`spoolman_for_orcaslicer`), so installing a file with the same name replaces the installed plugin whatever the versions: alpha over stable, stable over alpha, or an older version over a newer one.
- `PluginConfig.cpp` stores `plugin_version` next to saved capability config and only compares it for equality (to skip no-op saves).
- The only Semver comparison (`Semver::parse` in `is_cloud_version_newer`, `PluginManager.cpp`) drives the "update available" badge of plugins from Orca's cloud catalog. This plugin is installed from a local file and isn't in that catalog. Should it ever be, semver orders `0.3.0-alpha.60.1` before `0.3.0`, so a stable release would show as an update to its alphas.
- The plugin's own code never reads its version.

So a pre-release version in the header is safe to ship; `scripts/build.py` still only accepts `X.Y.Z` or `X.Y.Z-alpha.<issue>.<n>` (betas were dropped on 2026-12-13, `2026-12-13-release-on-confirmation-no-betas.md`), with the same grammar as `scripts/release.py` (no leading zeros, build numbers from 1).
