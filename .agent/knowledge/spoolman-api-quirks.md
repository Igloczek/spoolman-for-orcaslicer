# Spoolman API quirks the plugin works around

- **PATCH replaces `extra` up to 0.25 and merges it from 0.26.** Checked on real servers (2026-12-24: 0.23.1, 0.24.0, 0.25.0, 0.26.0, 0.27.0, 0.27.1). Up to 0.25, `PATCH /api/v1/filament/{id}` with `{"extra": {...}}` replaces the whole dict: a key left out is cleared (other tools' too) and a `null` value is refused with 422. From 0.26 a key left out stays and `null` clears it. `Spoolman.set_filament_extra` therefore GETs the filament, PATCHes the full merged dict, and sends `null` only for the cleared keys the answer still has; it never looks at the version. `FakeSpoolman` in the tests replaces by default and merges with `merges = True`.
- **Extra values are JSON strings**, sometimes encoded more than once by other tools; `values.decode_extra` unwraps up to three levels.
- **Extra fields must exist before they're written.** The plugin creates the `orca_<setting>` fields it syncs (`add_missing_fields`), with Spoolman field types matching `config.SYNCED`; "choice" fields get OrcaSlicer's own values (`CHOICES`), as single choice. Percent settings (`filament_retract_before_wipe`) are stored as the number; OrcaSlicer writes "70%".
- **Booking usage:** `PUT /api/v1/spool/{id}/use` with `{"use_weight": grams}` subtracts from the spool.
- The field keys match PipSpool's (`orca_` prefix), so data PipSpool stored carries over.
