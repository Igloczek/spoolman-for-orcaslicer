# AGENTS.md

Spoolman for OrcaSlicer is an OrcaSlicer plugin that turns Spoolman spools into filament presets, syncs their settings both ways and books filament use to the right spool.

**The playbook wins.** How this repository is run (autonomy and the council, `Chief of staff`, triage, reporter comms and the issue ledger, alphas, releases, closing, pruning, security, dependencies, memory) is the shared playbook in [`.agent/oss/`](.agent/oss/README.md), vendored byte for byte: never edit it here. This project's values are in [`.agent/oss.json`](.agent/oss.json); [`docs/FAQ.md`](docs/FAQ.md) is generated from it. This file holds only what is specific to this project; where the two differ on anything the playbook covers, the playbook wins.

## North star

A user installs one file, points it at Spoolman, and from then on picks spools in OrcaSlicer's filament list with the grams left in the name. Nothing they made by hand is ever touched, every print is booked once to the right spool, and it keeps working on every upgrade of OrcaSlicer, Spoolman and the plugin. When something cannot work, the plugin says exactly what to change.

## Scope

In scope:

- **The filament list is the spool picker** (top priority): one preset per active spool, `<vendor> <material> <name> · <grams> g`, kept current while OrcaSlicer runs; slots follow a renamed preset; one preset per filament as an option; Spoolman ids in a name only when names collide. New presets start from the closest OrcaSlicer system profile.
- Settings sync both ways for `config.SYNCED`; an empty Spoolman field means no override; filaments with the same `orca_profile` share settings.
- Booking: measured by the printer (Klipper/Moonraker, `SET_ACTIVE_SPOOL` in the G-code) or the slicer's estimate on export, for any printer; never twice for the same G-code.
- The Spoolman tab shows Spoolman's own web UI inside OrcaSlicer.

Out of scope (don't add or suggest): other slicers; rebuilding Spoolman's UI in OrcaSlicer; runtime dependencies or a pip package; measured booking for firmware other than Klipper.

## Public API

Changing any of this goes through the playbook's council; breaking it is the maintainer's call.

- Settings and defaults (`config.DEFAULTS`): `spoolman_url` `""`, `profiles` `spool` (or `filament`), `sync_on_startup` `true`, `booking` `printer` (or `estimate`, `off`), `active_spool_macro` `SET_ACTIVE_SPOOL ID={id}`.
- Preset names (above) and filament ids `SPOOLMAN_S<spool>` (per spool) / `SPOOLMAN_<filament>` (per filament).
- Spoolman extra fields the plugin creates: `orca_<setting>` for each `SYNCED` key, and `orca_profile`; the `SYNCED` key list itself.
- Plugin name `Spoolman for OrcaSlicer`, file `spoolman_for_orcaslicer.py`, its stored state (`plugin_data`, the legacy `spoolman_filaments` takeover).
- Supported: OrcaSlicer 2.5 and newer; Spoolman 0.23 and newer. 0.x until OrcaSlicer 2.6 ships and every feature is tested on it; 1.0.0 needs the maintainer.
- Install path: download the release asset, install it in OrcaSlicer's **Plugins** window ([FAQ](docs/FAQ.md#how-to-update)).

## Build, test, architecture

- The plugin is the package in `src/spoolman_for_orcaslicer/`; `scripts/build.py` bundles it into one file in `dist/` (gitignored). No `.whl`: OrcaSlicer keys a wheel plugin by its file name, version included. Modules import each other's names unrenamed (`from .naming import Target`) and no two define the same top-level name; the build refuses both.
- Only `orca_host`, `app` and `plugin` touch `orca`; everything else is plain Python tested without OrcaSlicer.
- `scripts/verify` (what CI runs: ruff, tests, build, tests against the built file). `python3 scripts/guard.py [<base>]` is the regression guard: replays real Spoolman recordings (`tests/test_real_spoolman.py`, re-recorded by `python3 dev/record_spoolman.py`, Docker) and fails on changed `src/` lines no test runs; OrcaSlicer-bound lines need a live check, passed as `ORCA_CHECKED=<PR URL>`.
- Tests by area: `test_sync`, `test_gcode`, `test_catalog`, `test_values` (logic), `test_build` (bundle), `test_real_spoolman` (real path); fixtures in `tests/helpers.py` (`FakeSpoolman` uses 0.23's replace-`extra` semantics). What only OrcaSlicer shows: a live check with `python3 dev/install.py`, recorded in the PR.
- Requirements and release steps: [CONTRIBUTING.md](CONTRIBUTING.md).

## Project rules

- Presets the user made are never touched: only files the plugin wrote (`is_ours`) change. Orca cloud sync must not see a plugin preset as deleted elsewhere.
- Only the `SYNCED` keys are read from Spoolman, so whoever can edit Spoolman can't put G-code into every print.
- A failed sync or booking never blocks slicing or an export; one clear message.
- OrcaSlicer 2.6 comes first: no workarounds or fixes only 2.5 needs (maintainer, 2026-12-25).
- Features that need OrcaSlicer 2.6 (live updates) degrade quietly on 2.5.
- Spoolman up to 0.25 replaces a filament's `extra` on PATCH, 0.26 and newer merge it and clear a key only on `null`. Send the newer ones only what changed; for older or unknown ones: read, merge, write, then check the answer.
- Security review (sweep and maintenance): `spoolman.py` contacts only the configured address (no redirects, no other hosts); messages and logs show it through `redact_url`, so `user:password` never reaches a log.
- Live testing: never save G-code files (G-code reaches a printer only through OrcaSlicer's Upload or Print); never show a user's printer, spools, prices or addresses in screenshots, logs or GitHub.
- The README comparison table is fair: a cell about another plugin comes from its code or docs, `?` where unverified. Never copy code from a GPL project (Spooler is GPL) into this MIT one.
- No sister project: new maintainer rules for this repository go here, playbook rules upstream.

Facts and past decisions: `.agent/knowledge/`, `.agent/decisions/` (`iglo.memory search`). Triage specifics: [`.github/triage.md`](.github/triage.md).
