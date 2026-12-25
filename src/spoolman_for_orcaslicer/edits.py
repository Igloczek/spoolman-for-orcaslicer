"""Which synced settings the user edited in OrcaSlicer, and what of them goes to Spoolman.

A saved preset file alone can't tell: OrcaSlicer writes every setting from memory, also one that a sync
has changed in the file since OrcaSlicer loaded it. So the sync state holds, for each preset:

- "file": the synced settings as the plugin last left or took them,
- "sessions": for each OrcaSlicer (several windows can be open), the older values it "holds" in memory,
- "own": values per extruder variant that stay in this preset. "value" is what Spoolman holds with them:
  once that changes, it replaces them. "was" is the file's value before a save, until a sync knows what
  Spoolman holds. "local" ones have no value to share and stay.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from .config import EXTRA_PREFIX, SYNCED
from .values import canonical, decode_extra, encode_extra, per_variant, same_setting

UNSET = ("", "nil", None)
REPLACED = "replaced"  # among the sessions: the values of a preset file a sync is about to write
SESSION_DAYS = 30  # an OrcaSlicer not heard from for this long is closed


@dataclass
class Edits:
    extra: dict[str, str | None] = field(default_factory=dict)  # for Spoolman; None clears a field
    kept: list[str] = field(default_factory=list)  # settings with nothing Spoolman can hold
    unsure: list[str] = field(default_factory=list)  # settings where what the user changed isn't known
    restored: dict[str, Any] = field(default_factory=dict)  # saved from old memory: the values they had

    @property
    def labels(self) -> list[str]:
        return [SYNCED[key[len(EXTRA_PREFIX) :]][0] for key in self.extra] + self.kept + self.unsure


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


def opened(entry: dict, in_memory: dict, saved: dict, session: str) -> None:
    """OrcaSlicer has started and loaded this preset. A value older than the file's isn't the user's edit:
    one another OrcaSlicer still has, or one a sync has replaced in the file (`saved`) since it was loaded."""
    file = entry.get("file") or {}
    differing = {k: v for k, v in in_memory.items() if k in file and not equal(k, v, file[k])}
    holds = {
        k: v for k, v in differing.items() if in_old_memory(entry, k, v) or (k in saved and equal(k, saved[k], file[k]))
    }
    entry.setdefault("sessions", {}).setdefault(session, {"seen": time.time(), "holds": holds})


def in_old_memory(entry: dict, key: str, value: Any, session: str | None = None) -> bool:
    """Whether an OrcaSlicer (this session's, when that is known) still has this older value in memory."""
    sessions = entry.get("sessions") or {}
    known = [sessions[session]] if session in sessions else sessions.values()
    return any(key in s["holds"] and equal(key, value, s["holds"][key]) for s in known)


def take_edits(
    entry: dict,
    saved: dict,
    in_memory: dict | None,
    profile: dict,
    fields: dict[str, dict],
    session: str,
    just_saved: bool,
) -> Edits:
    """The edits in a preset file, recorded in its state `entry`. `in_memory`: the preset as this OrcaSlicer
    has it, None when it isn't loaded. OrcaSlicer writes from memory, so a value it doesn't have there is
    another one's, and what that one changed isn't known. `just_saved`: this OrcaSlicer wrote the file now;
    otherwise the sync found it so, and it may also have been loaded from a closed OrcaSlicer's file."""
    result = Edits()
    built = entry.get("built") or {}
    sessions = entry.setdefault("sessions", {})
    file, own = (dict(entry.get(k) or {}) for k in ("file", "own"))

    def record(key: str, now: Any, wrote: str | None) -> None:
        """The file has a new value: every OrcaSlicer but the one that wrote it still has the earlier one."""
        for name, other in sessions.items():
            if name == wrote:
                other["holds"].pop(key, None)
            elif key in file:
                other["holds"].setdefault(key, file[key])
        file[key] = now

    def keep_unsent(key: str, now: Any, wrote: str | None) -> None:
        earlier = own.get(key, {"was": file[key]} if just_saved and key in file else {})
        own[key] = {"list": now, "base": now, **{k: earlier[k] for k in ("value", "was") if k in earlier}}
        record(key, now, wrote)
        result.unsure.append(SYNCED[key][0])

    for key, now in saved.items():
        definition = fields.get(EXTRA_PREFIX + key) if key in SYNCED else None
        if key not in built or not definition:
            continue
        known = key in file
        if known and equal(key, now, file[key]):
            continue
        ours = in_memory is not None and equal(key, now, in_memory.get(key))
        wrote = session if ours and just_saved else None
        if known and key not in own and equal(key, now, built[key]):  # an older version of the plugin sent it
            record(key, now, wrote)
            continue
        if known and in_old_memory(entry, key, now, session if ours else None):
            result.restored[key] = file[key]
            continue
        several = len(per_variant(now, is_text(key))) > 1
        if not known:
            if equal(key, now, built[key]):
                record(key, now, wrote)
                continue
            # The first look at a setting, after an update of the plugin: whether the user edited it or
            # OrcaSlicer wrote it from old memory, and what Spoolman held then, is not known.
            keep_unsent(key, now, wrote)
            continue
        elif session not in sessions or not ours:
            keep_unsent(key, now, wrote)
            continue
        else:
            in_use = key in own and equal(key, own[key]["list"], file[key])
            in_file = own[key]["base"] if in_use else file[key]
            bases = {name: s["holds"].get(key, in_file) for name, s in sessions.items()}
            base = bases[session]
            writers = [] if just_saved else [b for name, b in bases.items() if name != REPLACED]
            record(key, now, wrote)
        own.pop(key, None)
        shared, value = shared_value(key, now, base, profile.get(key))
        sure = True
        for other_base in writers:  # a closed OrcaSlicer may have written it, meaning another value
            other_shared, other_value = shared_value(key, now, other_base, profile.get(key))
            sure = sure and not (shared and other_shared and other_value != value)
        shared = shared and sure
        encoded = encode_extra(definition, value) if shared and value is not None else None
        if not shared or (value is not None and encoded is None):
            own[key] = {"list": now, "base": base, **({"local": True} if sure else {})}
            if several:
                (result.kept if sure else result.unsure).append(SYNCED[key][0])
            continue
        if several:
            own[key] = {"list": now, "base": base, "value": encoded}
        result.extra[EXTRA_PREFIX + key] = encoded
    entry.update(file=file, own=own)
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
            kept = dict(own[key])
            if "local" not in kept and "value" not in kept:
                changed = in_spoolman is not None and not equal(key, preset[key], kept.get("was", preset[key]))
                kept["value"] = None if changed else in_spoolman
            kept.pop("was", None)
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


def remember(entry: dict, preset: dict, session: str, in_memory: dict | None) -> None:
    """Record the preset file as it is now, and what each OrcaSlicer has in memory instead. `in_memory`:
    the preset as this one had it when the file was read, None when it wasn't loaded."""
    file, oldest = entry.get("file") or {}, time.time() - SESSION_DAYS * 86400
    sessions = {
        name: {"seen": known["seen"], "holds": {k: known["holds"].get(k, file.get(k)) for k in SYNCED}}
        for name, known in (entry.get("sessions") or {}).items()
        if name not in (session, REPLACED) and known["seen"] > oldest
    }
    sessions[session] = {"seen": time.time(), "holds": in_memory or {}}
    for known in sessions.values():
        known["holds"] = {
            k: v
            for k, v in known["holds"].items()
            if k in SYNCED and k in preset and v is not None and not equal(k, v, preset[k])
        }
    entry.update(file={k: preset[k] for k in SYNCED if k in preset}, sessions=sessions)


def before_writing(entry: dict, preset: dict, saved: dict | None) -> dict:
    """The entry to store until `preset` is written: if the sync stops before that, the values in the file
    (`saved`) are old ones and no edits."""
    holds = {k: v for k, v in (saved or {}).items() if k in SYNCED and k in preset and not equal(k, v, preset[k])}
    if not holds:
        return entry
    return {**entry, "sessions": {**entry["sessions"], REPLACED: {"seen": time.time(), "holds": holds}}}
