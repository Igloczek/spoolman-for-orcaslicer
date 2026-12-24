"""Settings, defaults and the OrcaSlicer settings that sync with Spoolman."""

from __future__ import annotations

PLUGIN_NAME = "Spoolman for OrcaSlicer"
# Storage folder of this plugin's earlier name; its settings and sync state are taken over once.
LEGACY_KEYS = ("spoolman_filaments",)

# Presets carry filament_id SPOOLMAN_S<spool> (per spool) or SPOOLMAN_<filament> (per filament).
ID_PREFIX = "SPOOLMAN_"
# Spoolman extra fields holding OrcaSlicer settings. The keys match PipSpool's, so data it stored
# in Spoolman carries over.
EXTRA_PREFIX = "orca_"
# Filaments with the same value in this Spoolman field share their settings.
SHARE_FIELD = "orca_profile"

GRAM_STEP = 50  # per-spool names round the filament left to this, so they change rarely
RESYNC_SECONDS = 300  # after a sync the user starts, re-sync this often until OrcaSlicer closes
DEFAULT_MACRO = "SET_ACTIVE_SPOOL ID={id}"
MODES = ("spool", "filament")
# How a print's filament is booked to its spools: the printer measures it (Klipper/Moonraker, via the
# active-spool command in the G-code), the slicer's estimate is booked on export, or not at all.
BOOKING = ("printer", "estimate", "off")
BOOKED_DAYS = 7  # the same G-code exported again within this many days isn't booked twice
DEFAULTS = {
    "spoolman_url": "",
    "profiles": "spool",
    "sync_on_startup": True,
    "booking": "printer",
    "active_spool_macro": DEFAULT_MACRO,
}

# The settings that get a Spoolman extra field and sync both ways: key -> (label, type, unit).
# Only these are ever read from Spoolman, so whoever can edit Spoolman can't, say, put start
# G-code into every print.
SYNCED: dict[str, tuple[str, str, str | None]] = {
    "filament_flow_ratio": ("Flow ratio", "float", None),
    "filament_max_volumetric_speed": ("Max volumetric speed", "float", "mm³/s"),
    "enable_pressure_advance": ("Enable pressure advance", "boolean", None),
    "pressure_advance": ("Pressure advance", "float", None),
    "nozzle_temperature": ("Nozzle temperature", "integer", "°C"),
    "nozzle_temperature_initial_layer": ("Nozzle temperature, first layer", "integer", "°C"),
    "hot_plate_temp": ("Smooth PEI plate temperature", "integer", "°C"),
    "hot_plate_temp_initial_layer": ("Smooth PEI plate temperature, first layer", "integer", "°C"),
    "textured_plate_temp": ("Textured PEI plate temperature", "integer", "°C"),
    "textured_plate_temp_initial_layer": ("Textured PEI plate temperature, first layer", "integer", "°C"),
    "cool_plate_temp": ("Cool plate temperature", "integer", "°C"),
    "cool_plate_temp_initial_layer": ("Cool plate temperature, first layer", "integer", "°C"),
    "textured_cool_plate_temp": ("Textured cool plate temperature", "integer", "°C"),
    "textured_cool_plate_temp_initial_layer": ("Textured cool plate temperature, first layer", "integer", "°C"),
    "eng_plate_temp": ("Engineering plate temperature", "integer", "°C"),
    "eng_plate_temp_initial_layer": ("Engineering plate temperature, first layer", "integer", "°C"),
    "supertack_plate_temp": ("SuperTack plate temperature", "integer", "°C"),
    "supertack_plate_temp_initial_layer": ("SuperTack plate temperature, first layer", "integer", "°C"),
    "filament_retraction_length": ("Retraction length", "float", "mm"),
    "filament_retraction_speed": ("Retraction speed", "float", "mm/s"),
    "filament_deretraction_speed": ("Deretraction speed", "float", "mm/s"),
    "filament_retraction_minimum_travel": ("Retraction travel distance threshold", "float", "mm"),
    "filament_retract_when_changing_layer": ("Retract on layer change", "boolean", None),
    "filament_retract_restart_extra": ("Extra length on restart", "float", "mm"),
    "filament_wipe": ("Wipe while retracting", "boolean", None),
    "filament_wipe_distance": ("Wipe distance", "float", "mm"),
    "filament_retract_before_wipe": ("Retract amount before wipe", "float", "%"),
    "filament_z_hop": ("Z-hop height", "float", "mm"),
    "filament_z_hop_types": ("Z-hop type", "choice", None),
    "filament_retract_lift_above": ("Only lift Z above", "float", "mm"),
    "filament_retract_lift_below": ("Only lift Z below", "float", "mm"),
    "filament_retract_lift_enforce": ("Z-hop on surfaces", "choice", None),
    "fan_min_speed": ("Fan min speed", "integer", "%"),
    "fan_max_speed": ("Fan max speed", "integer", "%"),
    "close_fan_the_first_x_layers": ("No cooling for the first layers", "integer", None),
    "reduce_fan_stop_start_freq": ("Keep fan always on", "boolean", None),
    "fan_cooling_layer_time": ("Fan layer time", "float", "s"),
    "slow_down_layer_time": ("Slow-down layer time", "float", "s"),
    "overhang_fan_speed": ("Overhang fan speed", "integer", "%"),
    "overhang_fan_threshold": ("Overhang fan threshold", "choice", None),
    "internal_bridge_fan_speed": ("Internal bridge fan speed", "integer", "%"),
    "filament_shrink": ("Shrinkage (XY)", "float", "%"),
    "adaptive_pressure_advance": ("Enable adaptive pressure advance", "boolean", None),
    "adaptive_pressure_advance_model": ("Adaptive pressure advance model", "text", None),
    "adaptive_pressure_advance_overhangs": ("Adaptive pressure advance for overhangs", "boolean", None),
    "adaptive_pressure_advance_bridges": ("Pressure advance for bridges", "float", None),
    "activate_air_filtration": ("Activate air filtration", "boolean", None),
    "activate_air_filtration_during_print": ("Air filtration during print", "boolean", None),
    "activate_air_filtration_on_completion": ("Air filtration on completion", "boolean", None),
    "during_print_exhaust_fan_speed": ("Exhaust fan speed during print", "integer", "%"),
    "complete_print_exhaust_fan_speed": ("Exhaust fan speed after print", "integer", "%"),
    "temperature_vitrification": ("Softening temperature", "integer", "°C"),
    "nozzle_temperature_range_low": ("Recommended nozzle temperature, min", "integer", "°C"),
    "nozzle_temperature_range_high": ("Recommended nozzle temperature, max", "integer", "°C"),
    "filament_multitool_ramming": ("Multi-tool ramming", "boolean", None),
    "filament_multitool_ramming_flow": ("Multi-tool ramming flow", "float", "mm³/s"),
    "filament_multitool_ramming_volume": ("Multi-tool ramming volume", "float", "mm³"),
    "filament_density": ("Density", "float", "g/cm³"),
    "filament_diameter": ("Diameter", "float", "mm"),
    "filament_cost": ("Cost", "float", "per kg"),
    "filament_notes": ("Notes", "text", None),
}
# The values a "choice" field offers: OrcaSlicer's own, as its preset files write them.
CHOICES = {
    "filament_z_hop_types": ["Auto Lift", "Normal Lift", "Slope Lift", "Spiral Lift"],
    "filament_retract_lift_enforce": ["All Surfaces", "Top Only", "Bottom Only", "Top and Bottom"],
    "overhang_fan_threshold": ["0%", "10%", "25%", "50%", "75%", "95%"],
}
# Settings OrcaSlicer writes as a percentage ("70%"); Spoolman keeps the number.
PERCENTS = {"filament_retract_before_wipe", "filament_shrink"}
PLATE_TEMPS = [k for k in SYNCED if k.endswith(("plate_temp", "plate_temp_initial_layer"))]

# Keys of a system profile that describe that profile, not the filament.
NOT_COPIED = {
    "inherits",
    "compatible_printers",
    "compatible_printers_condition",
    "compatible_prints",
    "compatible_prints_condition",
    "filament_settings_id",
    "filament_id",
    "setting_id",
    "name",
    "from",
    "instantiation",
    "description",
    "version",
    "renamed_from",
}
# Keys the plugin always sets; a different value in the file is never an edit made in OrcaSlicer.
OURS = {
    "name",
    "inherits",
    "from",
    "version",
    "filament_id",
    "filament_settings_id",
    "compatible_printers",
    "compatible_printers_condition",
}
