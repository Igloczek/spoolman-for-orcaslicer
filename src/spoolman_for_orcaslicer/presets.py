"""Building presets and reading and writing their files."""

from __future__ import annotations

import re
import sys
import time
from pathlib import Path
from typing import Any

from .catalog import Catalog, closest_system_profile
from .config import EXTRA_PREFIX, ID_PREFIX, NOT_COPIED, OURS, PERCENTS, PLATE_TEMPS, SYNCED
from .files import is_blank, json_object, legacy_encoding, put_in_place, read_file, write_json
from .naming import material_of, vendor_of, without_plus
from .spoolman import SpoolmanError
from .values import as_setting, canonical, decode_extra


def one_line(key: str, value: Any) -> str:
    """A value from Spoolman as a preset holds it. OrcaSlicer puts text settings into custom G-code as they are,
    where a line break would start a command. Only settings that are text of their own (notes) keep theirs."""
    text = as_setting(value)
    if key in SYNCED and SYNCED[key][1] == "text":
        return text
    return re.sub(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+", " ", text).strip()


def build_preset(catalog: Catalog, filament: dict, name: str, filament_id: str, version: str) -> tuple[dict, str]:
    """The preset for a filament, and the system profile it started from.

    Lowest to highest precedence: the closest system profile (copied, not inherited: OrcaSlicer
    keeps a preset's own filament_id only when it has no parent), Spoolman's own filament fields,
    then the orca_<setting> extra fields.
    """
    material = material_of(filament)
    parent = closest_system_profile(catalog, filament, material)
    if parent is None and without_plus(material) != material:
        material = without_plus(material)
        parent = closest_system_profile(catalog, filament, material)
    if parent is None:
        raise SpoolmanError(f"No OrcaSlicer system profile for material {material!r} ({filament.get('name')})")
    preset: dict[str, Any] = {
        k: v for k, v in catalog.config_of(parent).items() if k not in NOT_COPIED and v is not None
    }

    def put(key: str, value: Any) -> None:
        if value is not None and value != "":
            preset[key] = [one_line(key, value)]

    put("filament_type", material)
    put("filament_vendor", vendor_of(filament) or None)
    colour = str(filament.get("color_hex") or "")[:6]
    if re.fullmatch("[0-9A-Fa-f]+", colour):
        put("default_filament_colour", "#" + colour.upper())
    put("filament_density", filament.get("density"))
    put("filament_diameter", filament.get("diameter"))
    if filament.get("price") and filament.get("weight"):
        put("filament_cost", round(filament["price"] / filament["weight"] * 1000, 2))
    if filament.get("settings_extruder_temp"):
        put("nozzle_temperature", filament["settings_extruder_temp"])
        put("nozzle_temperature_initial_layer", filament["settings_extruder_temp"])
    if filament.get("settings_bed_temp"):
        for key in PLATE_TEMPS:
            put(key, filament["settings_bed_temp"])
    for field_key, raw in (filament.get("extra") or {}).items():
        setting = field_key[len(EXTRA_PREFIX) :]
        if not field_key.startswith(EXTRA_PREFIX) or setting not in SYNCED:
            continue
        value = decode_extra(raw)
        if value is None:
            continue
        if isinstance(value, list):
            if any(str(v).strip('"') for v in value):
                preset[setting] = [one_line(setting, str(v)) for v in value]
        elif not (isinstance(value, str) and value.strip('"') == ""):
            put(setting, f"{as_setting(value)}%" if setting in PERCENTS else value)
    preset.update(
        {
            "name": name,
            "inherits": "",
            "from": "User",
            "version": version,
            "filament_id": filament_id,
            "filament_settings_id": [name],
            "compatible_printers": [],
            "compatible_printers_condition": "",
        }
    )
    return preset, parent


def edits_in(saved: dict | None, last_built: dict | None) -> list[str]:
    """Keys without a Spoolman field changed in OrcaSlicer since the plugin last wrote the preset."""
    if not saved or not last_built:
        return []
    return [
        key
        for key, value in saved.items()
        if key not in OURS
        and key not in SYNCED
        and key in last_built
        and canonical(value) != canonical(last_built[key])
    ]


def merge(built: dict, saved: dict | None, edits: list[str]) -> dict:
    """The built preset plus the edits made in OrcaSlicer and the keys OrcaSlicer added on saving. The same
    value stays the way OrcaSlicer wrote it, so its save is no reason to write the file again."""
    merged = dict(built)
    for key, value in (saved or {}).items():
        if key not in OURS and (key in edits or key not in merged or canonical(value) == canonical(merged[key])):
            merged[key] = value
    return merged


def read_info(path: Path) -> dict[str, str]:
    """An OrcaSlicer .info file (its Orca Cloud bookkeeping) as a dict. Bytes that aren't UTF-8 survive
    a read and write_info."""
    info = {}
    try:
        for line in path.read_text(encoding="utf-8", errors="surrogateescape").splitlines():
            key, sep, value = line.partition("=")
            if sep:
                info[key.strip()] = value.strip()
    except FileNotFoundError:
        pass
    return info


def write_info(path: Path, info: dict[str, str]) -> None:
    tmp = path.with_name(path.name + ".tmp")  # half a file would lose the setting_id, the link to the cloud copy
    tmp.write_text(
        "".join(
            f"{k} = {info.get(k, '')}\n" for k in ("sync_info", "user_id", "setting_id", "base_id", "updated_time")
        ),
        encoding="utf-8",
        errors="surrogateescape",
    )
    put_in_place(tmp, path)


# OrcaSlicer keeps a user preset without a parent (every preset of this plugin) in this subfolder of
# the user filament folder, and loads it first: a file of the same name in the folder itself is
# never loaded.
BASE_FOLDER = "base"


def preset_path(folder: Path, name: str) -> Path:
    """The file of a preset in the user filament folder, refusing any name that would land elsewhere or that
    no file can have."""
    base = folder / BASE_FOLDER
    longest = f"{name}.json.tmp"
    # Linux counts bytes, Windows and macOS characters.
    if len(longest.encode("utf-8", "replace") if sys.platform == "linux" else longest) > 255:
        raise SpoolmanError(
            f"The preset name {name[:60]}… is too long for a file; "
            "check this spool's name, vendor and remaining weight in Spoolman"
        )
    path = base / f"{name}.json"
    if path.resolve().parent != base.resolve():
        raise SpoolmanError(f"Refusing unsafe preset name {name!r}")
    return path


def read_preset(path: Path) -> dict | None:
    """A preset file. OrcaSlicer's and ours are UTF-8; one 0.2.1 wrote is in the system's encoding. Text
    that is valid in both is told apart by the name, which is the file's, then by the order of the keys:
    OrcaSlicer sorts them, 0.2.1 didn't."""
    raw = read_file(path)
    if raw is None:
        return None
    data = json_object(raw)
    legacy = None if raw.isascii() else json_object(raw, legacy_encoding())
    if data is None or legacy is None:
        return legacy if data is None else data
    named = [d for d in (data, legacy) if d.get("name") == path.stem]
    if len(named) == 1:
        return named[0]
    return legacy if named and list(data) != sorted(data) else data


def has_our_id(preset: dict) -> bool:
    return str(preset.get("filament_id", "")).startswith(ID_PREFIX)


def written_by_us(path: Path) -> bool:
    """True for a missing or blank file or one this plugin wrote; never a preset the user made, or one
    that can't be read."""
    if not path.exists():
        return True
    try:
        data = read_preset(path)
        return is_blank(path) if data is None else has_our_id(data)
    except OSError:
        return False


def root_copy(path: Path) -> Path:
    return path.parent.parent / path.name if path.parent.name == BASE_FOLDER else path


def is_ours(path: Path) -> bool:
    """True when the plugin may write or remove this preset: no preset of the user's has its name,
    neither in base/ nor in the folder root (OrcaSlicer would load one instead of the other)."""
    return written_by_us(path) and written_by_us(root_copy(path))


def not_ours(path: Path) -> str:
    """Why the plugin may not write this preset."""
    try:
        whole = all(read_preset(p) is not None or not p.exists() or is_blank(p) for p in (path, root_copy(path)))
    except OSError:
        whole = False
    if whole:
        return f"{path.name} is a preset of yours, not a Spoolman one; rename it to let the plugin manage this spool"
    return (
        f"{path.name} can't be read, so it was left alone: another program is using it, or it is damaged. Sync "
        "again; if this stays, repair or delete the file in OrcaSlicer's user filament folder"
    )


def marked_for_upload(info: dict[str, str]) -> dict[str, str]:
    return {**info, "sync_info": "update", "updated_time": str(int(time.time()))}


def copy_file(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_bytes(source.read_bytes())
    put_in_place(tmp, target)


def adopt_stray_presets(folder: Path) -> list[str]:
    """Move the presets earlier versions wrote to the folder root into base/, where OrcaSlicer looks.

    Where both copies exist, OrcaSlicer loaded the one in base/. The newer copy stays: a newer root
    copy is the plugin's last update, which never reached OrcaSlicer; a newer base/ copy was saved in
    OrcaSlicer, and the sync takes its edits as usual. Returns the names of the presets whose base/
    copy was replaced: OrcaSlicer has to load them again.

    OrcaSlicer takes an .info without its preset for a request to delete the cloud copy. So both files
    are copied before the .info and then the preset go; an interrupted move is finished the next time."""
    replaced = []
    for stray in sorted(folder.glob("*.json")):
        try:
            data = read_preset(stray)
        except OSError:
            continue
        if data is None or not has_our_id(data):
            continue  # the user's own preset
        target = folder / BASE_FOLDER / stray.name
        if not written_by_us(target):
            continue  # a preset of the user's has this name in base/: leave both alone
        try:
            blank = is_blank(target)
        except OSError:
            continue  # locked just now: the next sync moves it
        newer = target.exists() and (blank or stray.stat().st_mtime > target.stat().st_mtime)
        info, target_info = stray.with_suffix(".info"), target.with_suffix(".info")
        if not target.exists():
            if info.exists():
                target_info.unlink(missing_ok=True)  # of a preset removed before
            copy_file(stray, target)  # the copy OrcaSlicer loaded: nothing changes for it
        if info.exists() and not target_info.exists():
            known = read_info(info)
            same = target.read_bytes() == stray.read_bytes()
            write_info(target_info, known if same or not known.get("setting_id") else marked_for_upload(known))
        if newer:
            save_preset(target, data)  # marks a cloud copy for upload
            replaced.append(stray.stem)
        if read_info(info).get("setting_id") == read_info(target_info).get("setting_id"):
            info.unlink(missing_ok=True)
        remove_preset(stray)  # and a second cloud copy of it, if it has one
    return replaced


def remove_preset(path: Path) -> None:
    """Delete a preset file. One in the Orca Cloud keeps its .info, marked for deletion, so OrcaSlicer
    deletes the cloud copy on its next start instead of downloading it again."""
    path.unlink(missing_ok=True)
    info_path = path.with_suffix(".info")
    info = read_info(info_path)
    if info.get("setting_id"):
        write_info(info_path, {**info, "sync_info": "delete"})
    else:
        info_path.unlink(missing_ok=True)


def save_preset(path: Path, preset: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # The .info first: when only that is written, the next sync still sees an old preset and saves it
    # again. A new preset without its mark would stay as it is, and the cloud copy would win.
    info_path = path.with_suffix(".info")
    info = read_info(info_path)
    if info.get("setting_id"):
        # In the Orca Cloud already: mark this version for upload, or the cloud copy wins.
        write_info(info_path, marked_for_upload(info))
    else:
        # No .info: OrcaSlicer uploads it as new. A setting_id without sync_info would look
        # uploaded already, and the cloud sync would delete it as removed elsewhere.
        info_path.unlink(missing_ok=True)
    write_json(path, preset)


def filament_folder(preset_file: str, sub: str | None) -> Path:
    """The user filament folder, from the file of any user preset: a filament one (sub None), or a
    printer or process one (sub "filament"). Presets without a parent are in a base/ subfolder."""
    folder = Path(preset_file).parent
    if folder.name == "base":
        folder = folder.parent
    return folder if sub is None else folder.parent / sub
