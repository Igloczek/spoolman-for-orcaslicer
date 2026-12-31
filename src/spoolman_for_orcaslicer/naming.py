"""Preset names, and which spools and filaments get a preset."""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace

from .config import GRAM_STEP, ID_PREFIX, SHARE_FIELD
from .values import decode_extra, is_finite


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9+]+", (text or "").lower())


def material_of(filament: dict) -> str:
    """'Flexible (TPU)' -> 'TPU': Spoolman materials often carry the base type in parentheses."""
    material = filament.get("material") or ""
    match = re.search(r"\(([^)]+)\)", material)
    return (match.group(1) if match else material).strip()


def without_plus(material: str) -> str:
    """'PLA+' / 'PETG Plus' -> 'PLA' / 'PETG': OrcaSlicer files "plus" filaments under the base type."""
    return re.sub(r"\s*(\+|\bplus)$", "", material, flags=re.IGNORECASE).strip() or material


def vendor_of(filament: dict) -> str:
    return str((filament.get("vendor") or {}).get("name") or "")


def safe_name(name: str) -> str:
    # '@' would tie the preset to the printer named after it. The name is the file name too: no
    # path separators, characters Windows reserves, or control characters.
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f@]', " ", str(name))
    return " ".join(name.split()).strip(" .")[:80]


def shared_label(filament: dict) -> str:
    value = decode_extra((filament.get("extra") or {}).get(SHARE_FIELD))
    return safe_name(value) if isinstance(value, str) else ""


def share_key(filament: dict) -> str:
    label = shared_label(filament)
    return f"profile:{label.lower()}" if label else str(int(filament["id"]))


def share_groups(filaments: dict[int, dict]) -> dict[str, list[dict]]:
    """Filaments by the settings they share; each list starts with its lowest id, which leads."""
    groups: dict[str, list[dict]] = {}
    for fid in sorted(filaments):
        groups.setdefault(share_key(filaments[fid]), []).append(filaments[fid])
    return groups


def spool_preset_name(spool: dict) -> str:
    """'<vendor> <material> <name> · <grams left> g', e.g. 'JAYO PLA+ Black · 550 g'."""
    filament = spool.get("filament") or {}
    vendor, material, name = vendor_of(filament), str(filament.get("material") or ""), str(filament.get("name") or "")
    parts = [] if vendor and name.lower().startswith(vendor.lower()) else [vendor]
    if material and material.lower() not in name.lower():
        parts.append(material)
    label = safe_name(" ".join([*parts, name])) or "Spool"
    grams = spool.get("remaining_weight")
    if is_finite(grams):
        label += f" · {max(0, round(grams / GRAM_STEP) * GRAM_STEP)} g"
    return label


def filament_preset_name(group: list[dict]) -> str:
    """The Orca: Profile value for shared settings, else '<vendor> <name>'."""
    label = shared_label(group[0])
    if label:
        return safe_name(label) or "Filament"
    filament = group[0]
    vendor, name = vendor_of(filament), filament.get("name") or f"Filament {filament['id']}"
    if vendor and not name.lower().startswith(vendor.lower()):
        name = f"{vendor} {name}"
    return safe_name(name) or "Filament"


def with_id(target: Target) -> str:
    """Its name with the Spoolman id: 'JAYO PLA+ Grey #19 · 1100 g'."""
    tag = "#" + target.filament_id[len(ID_PREFIX) :].lstrip("S")
    return target.name.replace(" · ", f" {tag} · ", 1) if " · " in target.name else f"{target.name} {tag}"


def is_name_of(target: Target, name: str) -> bool:
    """Whether the name is the target's, also with its Spoolman id, which unique_names may add more than once."""
    own = replace(target)
    while len(own.name) < len(name):
        own.name = with_id(own)
    return own.name == name


GRAMS = re.compile(r" · \d+ g$")


def is_earlier_name_of(target: Target, name: str) -> bool:
    """Whether the name is the target's, also with other grams left."""
    grams = GRAMS.search(name)
    return is_name_of(replace(target, name=GRAMS.sub("", target.name) + (grams.group() if grams else "")), name)


def unique_names(
    targets: list[Target],
    taken: set[str] = frozenset(),
    own: dict[str, str] | None = None,
    going: set[str] = frozenset(),
) -> list[Target]:
    """OrcaSlicer knows presets by name only. Names that two presets would share (two spools of one
    filament with the same grams left), or that another one has, get the Spoolman id. Another one is a
    system preset (`taken`) or one that stays (`own`: key -> name), which may still have a name from when
    its spool held more, also when it gets another name in this sync. A name whose preset goes (`going`)
    can pass to a new preset, but not to a renamed one: OrcaSlicer moves the filament slots with a rename."""
    own = own or {}
    wanted = [target.name.lower() for target in targets]
    holders = {name.lower(): key for key, name in own.items()} | {name.lower(): "" for name in taken}
    for target in targets:
        if wanted.count(target.name.lower()) > 1:
            target.name = with_id(target)
        # On Windows a name in another case is the same file, and removing the old preset would delete the new one.
        blocked = {name.lower() for name in going if target.key in own or name != target.name}
        while target.name.lower() in blocked or holders.get(target.name.lower(), target.key) != target.key:
            target.name = with_id(target)
        holders[target.name.lower()] = target.key
        if own.get(target.key, "").lower() == target.name.lower():
            target.name = own[target.key]
    return targets


@dataclass
class Target:
    """A preset the sync keeps: its state key, name and id, the filament it's built from, the filaments
    its edits go to now, and those they are meant for (`registered`)."""

    key: str
    name: str
    filament_id: str
    filament: dict
    shares_with: list[int]
    meant_for: dict[str, str | None] = field(default_factory=dict)


def registered(filaments: list[dict]) -> dict[str, str | None]:
    """When Spoolman registered these filaments, by id. Together they tell a filament from another one with
    its id, on another server or after a deletion."""
    return {str(int(f["id"])): f.get("registered") for f in filaments}


def in_common(one: dict[str, str | None], other: dict[str, str | None]) -> bool:
    """Whether a filament is in both. Without a time in one of them (older sync state) its id decides."""
    return any(fid in other and (None in (time, other[fid]) or time == other[fid]) for fid, time in one.items())


def recipients(key: str, meant_for: dict[str, str | None], spools: list[dict]) -> list[int]:
    """The filaments an edit goes to as Spoolman is now: the shared profile it was made in (`key`), or else
    those sharing with the filaments it was meant for. None when they are gone or share no profile any more."""
    filaments = {int(s["filament"]["id"]): s["filament"] for s in spools}
    groups = share_groups(filaments)
    if not in_common(meant_for, registered(groups.get(key, []))):
        found = {share_key(f) for f in filaments.values() if in_common(meant_for, registered([f]))}
        key = found.pop() if len(found) == 1 else ""
    return [int(f["id"]) for f in groups.get(key, [])]


def targets_for(spools: list[dict], per_spool: bool) -> list[Target]:
    """The presets to keep, with the names they would have on their own (see unique_names)."""
    filaments: dict[int, dict] = {}
    for spool in spools:
        filament = spool.get("filament") or {}
        if not spool.get("archived") and "id" in filament:
            filaments.setdefault(int(filament["id"]), filament)
    groups = share_groups(filaments)
    if not per_spool:
        return [
            Target(
                key,
                filament_preset_name(group),
                f"{ID_PREFIX}{int(group[0]['id'])}",
                group[0],
                [int(f["id"]) for f in group],
                registered(group),
            )
            for key, group in groups.items()
        ]
    targets = []
    for spool in sorted(spools, key=lambda s: int(s.get("id", 0))):
        filament = spool.get("filament") or {}
        if spool.get("archived") or "id" not in filament:
            continue
        # Built from the spool's own filament (its colour, temperatures).
        targets.append(
            Target(
                f"spool:{int(spool['id'])}",
                spool_preset_name(spool),
                f"{ID_PREFIX}S{int(spool['id'])}",
                filament,
                [int(f["id"]) for f in groups[share_key(filament)]],
                registered([filament]),
            )
        )
    return targets
