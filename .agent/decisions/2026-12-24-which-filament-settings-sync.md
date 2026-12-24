# Which filament settings get a Spoolman field

**Decision:** `config.SYNCED` takes settings that describe how the material prints, plus every switch or counterpart a synced setting needs to have an effect. Printer hardware and tool-change mechanics stay out. Added on 2026-12-24 ([#37](https://github.com/Igloczek/spoolman-for-orcaslicer/pull/37)): cooling, overhang and bridge fan, XY and Z shrinkage, adaptive pressure advance, softening temperature and the recommended nozzle temperature range.

**Why these and not others**

- Switches come with their values: OrcaSlicer applies the overhang threshold and speed only with `enable_overhang_bridge_fan` on (off in some vendor profiles), and `slow_down_layer_time` only with `slow_down_for_layer_cooling` on.
- Every field appears in every user's Spoolman filament form, a deleted one comes back on the next sync, and its label, unit and type are never updated afterwards. Adding a field later is easy, taking one back isn't.
- **Deferred:** air filtration and exhaust fan (5 keys; they need a printer with an exhaust fan, and system profiles set them by material) and multi-tool ramming (3 keys; they depend on the toolhead). Reconsider when a user names the printer and the values they change from the system profile.
- Not asked for: chamber temperature, auxiliary, support interface, ironing and first layer fan, "don't slow down outer walls". If the list keeps growing, consider letting users choose the fields.

**Effect of adding a key:** not breaking. An edit made earlier in a preset goes to Spoolman on the first sync and to the filament's other spools (and filaments with the same `orca_profile`). When spools differ, one value wins after up to a few syncs. Unedited presets push nothing. The changelog says so whenever a key is added.
