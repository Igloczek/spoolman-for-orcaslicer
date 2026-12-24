"""Which synced settings the user edited in OrcaSlicer, and what of them goes to Spoolman.

A saved preset file alone can't tell: OrcaSlicer writes every setting from memory, also one that a sync
has changed in the file since OrcaSlicer loaded it. So the sync state holds, for each preset:

- "file": the synced settings as the plugin last left or took them,
- "sessions": for each run of OrcaSlicer (several can be open), what it "holds" in memory where that
  differs from "file", until it restarts or loads the preset,
- "pending": edits that couldn't be sent yet,
- "own": values per extruder variant that stay in this preset. "value" is what Spoolman holds with them:
  once that changes, it replaces them. "local" ones have no value to share and stay.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from .config import EXTRA_PREFIX, SYNCED
from .values import canonical, decode_extra, encode_extra, per_variant, same_setting

UNSET = ("", "nil", None)
SESSION_DAYS = 30  # an OrcaSlicer not heard from for this long is closed


@dataclass
class Edits:
    extra: dict[str, str | None] = field(default_factory=dict)  # for Spoolman; None clears a field
    kept: list[str] = field(default_factory=list)  # settings with nothing Spoolman can hold
    restored: dict[str, Any] = field(default_factory=dict)  # saved from old memory: the values they had


def is_text(key: str) -> bool:
    return SYNCED[key][1] == "text"


def equal(key: str, one: Any, other: Any) -> bool:
    return same_setting(one, other, is_text(key))


def shared_value(key: str, saved: Any, base: Any, profile: Any) -> tuple[bool, Any]:
    """The one value an edit means for every extruder variant, if it has one: (True, value)."""
    text = is_text(key)
    now, before = per_variant(saved, text), per_variant(base, text)
    if not now:
        return False, None
    if any(v != now[0] for v in now):
        if profile is not None and equal(key, saved, profile):
            return True, None  # back to the profile's own values
        if len(before) == 1:
            before *= len(now)
        if len(before) != len(now):
            return False, None
        changed = [v for v, old in zip(now, before, strict=True) if v != old]
        if not changed or any(v != changed[0] for v in changed):
            return False, None
        value = changed[0]
    else:
        value = now[0]
    raw = saved[now.index(value)] if isinstance(saved, list) else value
    return True, None if value in UNSET else raw


def opened(entry: dict, saved: dict | None, session: str) -> None:
    """OrcaSlicer has started and loaded this preset file: record what it has in memory."""
    sessions = entry.setdefault("sessions", {})
    if session in sessions:
        return
    file, held = entry.get("file") or {}, {}
    for key in SYNCED:
        if saved and key in saved and key in file and not equal(key, saved[key], file[key]):
            if in_old_memory(entry, key, saved[key]):
                held[key] = saved[key]
            else:
                entry.setdefault("pending", {})[key] = saved[key]
    sessions[session] = {"seen": time.time(), "holds": held}


def in_old_memory(entry: dict, key: str, value: Any, session: str | None = None) -> bool:
    """Whether an OrcaSlicer (this session's, when that is known) still has this older value in memory."""
    sessions = entry.get("sessions") or {}
    known = [sessions[session]] if session in sessions else sessions.values()
    return any(key in s["holds"] and equal(key, value, s["holds"][key]) for s in known)


def note_unsent(entry: dict, saved: dict, session: str) -> None:
    """Spoolman couldn't be reached: remember which settings of a preset just saved are edits."""
    file = entry.get("file") or {}
    entry["pending"] = {
        key: saved[key]
        for key in SYNCED
        if key in saved
        and key in file
        and not equal(key, saved[key], file[key])
        and not in_old_memory(entry, key, saved[key], session)
    }


def take_edits(
    entry: dict, saved: dict, profile: dict, fields: dict[str, dict], session: str, just_saved: bool
) -> Edits:
    """The edits in a preset file, recorded in its state `entry`. `just_saved`: this OrcaSlicer wrote it
    now; otherwise the sync found it so, and any OrcaSlicer may have written it."""
    result = Edits()
    built = entry.get("built") or {}
    sessions = entry.setdefault("sessions", {})
    file, own, pending = (dict(entry.get(k) or {}) for k in ("file", "own", "pending"))
    holds = sessions.get(session, {}).get("holds", {})
    for key, now in saved.items():
        definition = fields.get(EXTRA_PREFIX + key) if key in SYNCED else None
        if key not in built or not definition:
            continue
        known = key in file
        if known and equal(key, now, file[key]):
            pending.pop(key, None)
            continue
        noted = key in pending and equal(key, now, pending[key])
        if known and not noted and in_old_memory(entry, key, now, session if just_saved else None):
            result.restored[key] = file[key]
            continue
        several = len(per_variant(now, is_text(key))) > 1
        if not known:
            file[key] = now
            if equal(key, now, built[key]):
                continue
            values = per_variant(now, is_text(key))
            if several and (all(v == values[0] for v in values) or equal(key, now, profile.get(key))):
                # The first look at a setting, after an update of the plugin: a list with the same value
                # everywhere, or the profile's own, may come from OrcaSlicer's old memory. It stays until
                # Spoolman's value changes.
                own[key] = {"list": now, "base": now}
                result.kept.append(SYNCED[key][0])
                continue
            base = built[key]
        else:
            in_use = key in own and equal(key, own[key]["list"], file[key])
            base = own[key]["base"] if in_use else holds.get(key, file[key])
            for name, other in sessions.items():
                if name == session and (just_saved or noted):
                    other["holds"].pop(key, None)
                else:
                    other["holds"].setdefault(key, file[key])
            file[key] = now
        own.pop(key, None)
        pending.pop(key, None)
        shared, value = shared_value(key, now, base, profile.get(key))
        encoded = encode_extra(definition, value) if shared and value is not None else None
        if not shared or (value is not None and encoded is None):
            own[key] = {"list": now, "base": base, "local": True}
            if several:
                result.kept.append(SYNCED[key][0])
            continue
        if several:
            own[key] = {"list": now, "base": base, "value": encoded}
        result.extra[EXTRA_PREFIX + key] = encoded
    entry.update(file=file, own=own, pending=pending)
    return result


def with_own_values(entry: dict, preset: dict, saved: dict | None, profile: dict, extra: dict) -> dict:
    """A built preset with the values that stay in it; those Spoolman (`extra`) has overruled are dropped."""
    preset, own = dict(preset), dict(entry.get("own") or {})
    for key in SYNCED:
        if key not in preset:
            continue
        variants = len(per_variant(profile.get(key, preset[key]), is_text(key)))
        if key in own:
            in_spoolman = extra.get(EXTRA_PREFIX + key)
            kept = own[key] if "local" in own[key] else {"value": in_spoolman, **own[key]}
            own[key] = kept
            if kept.get("local") or canonical(decode_extra(in_spoolman)) == canonical(decode_extra(kept["value"])):
                # The profile for another printer can have another number of variants: the list waits.
                if len(per_variant(kept["list"], is_text(key))) in (1, variants):
                    preset[key] = kept["list"]
                    continue
            else:
                del own[key]
        # The same setting the way OrcaSlicer wrote it is no reason to write the file again.
        same = saved and key in saved and equal(key, saved[key], preset[key])
        if same and len(per_variant(saved[key], is_text(key))) in (1, variants):
            preset[key] = saved[key]
    entry["own"] = own
    return preset


def remember(entry: dict, preset: dict, session: str, loaded: bool = False) -> None:
    """Record the preset file as it is now. `loaded`: this OrcaSlicer has it in memory like this."""
    file = entry.get("file") or {}
    sessions = entry.setdefault("sessions", {})
    sessions.setdefault(session, {"holds": {}})["seen"] = time.time()
    forget_old_sessions(entry)
    for name, known in sessions.items():
        holds = {k: known["holds"].get(k, file.get(k)) for k in SYNCED if k in preset}
        if name == session and loaded:
            holds = {}
        known["holds"] = {k: v for k, v in holds.items() if v is not None and not equal(k, v, preset[k])}
    entry["file"] = {k: preset[k] for k in SYNCED if k in preset}


def forget_old_sessions(entry: dict) -> None:
    oldest = time.time() - SESSION_DAYS * 86400
    entry["sessions"] = {k: s for k, s in (entry.get("sessions") or {}).items() if s["seen"] > oldest}
