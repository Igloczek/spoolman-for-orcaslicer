"""Syncing Spoolman spools and filaments with OrcaSlicer presets."""

from __future__ import annotations

import copy
import functools
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .catalog import Catalog
from .config import EXTRA_PREFIX, SYNCED
from .edits import Edits, before_writing, equal, in_old_memory, opened, remember, take_edits, with_own_values
from .files import read_json, read_own_json, write_json
from .lock import one_window
from .log import log
from .naming import Target, in_common, is_earlier_name_of, is_name_of, recipients, targets_for, unique_names
from .presets import (
    BASE_FOLDER,
    adopt_stray_presets,
    build_preset,
    edits_in,
    has_our_id,
    is_ours,
    merge,
    not_ours,
    preset_path,
    read_preset,
    remove_preset,
    save_preset,
)
from .spoolman import Spoolman, SpoolmanError

KEPT_NOTE = "Kept in this preset only (Spoolman holds one value for every nozzle type)"
UNSURE_NOTE = (
    "Kept in this preset only (the plugin can't tell what was changed; to share it, "
    "enter the value in Spoolman or change it once more in OrcaSlicer)"
)
LOST_NOTE = (
    "Not saved to Spoolman (this preset's filament has no active spool, has changed, or no longer "
    "shares its settings; to keep the value, enter it in Spoolman)"
)
DAMAGED_NOTE = (
    "The plugin's record of the last sync (state.json) was damaged, so it was made again from your presets. "
    "Settings you changed in OrcaSlicer stay; vendor, material and colour are the ones in Spoolman. "
    "If a spool got a new preset, what you changed is in its old one"
)
# What Spoolman's own fields always decide when it isn't known who changed a preset.
SPOOLMANS = ("filament_type", "filament_vendor", "default_filament_colour")


@dataclass
class Report:
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    renamed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    pushed: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)  # edits Spoolman can't hold: they stay in the preset
    unsure: list[str] = field(default_factory=list)  # edits it can't be sure of: they stay too
    lost: list[str] = field(default_factory=list)  # edits that no longer have a filament to go to
    overruled: list[str] = field(default_factory=list)  # edits that lost to another preset's
    fields_added: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    loaded: list[str] = field(default_factory=list)  # applied to the running OrcaSlicer already
    postponed: list[str] = field(default_factory=list)  # saved in OrcaSlicer while the sync ran
    written: dict[str, dict] = field(default_factory=dict)  # each preset as this sync left its file
    stale: int = 0  # presets whose name changed in Spoolman but that couldn't be renamed now
    note: str = ""

    @property
    def changed(self) -> bool:
        return bool(self.created or self.updated or self.renamed or self.removed)

    @property
    def unsent(self) -> list[tuple[str, list[str]]]:
        """Why edits didn't go to Spoolman, and which."""
        notes = ((KEPT_NOTE, self.kept), (UNSURE_NOTE, self.unsure), (LOST_NOTE, self.lost))
        return [(note, items) for note, items in notes if items]

    @property
    def needs_restart(self) -> bool:
        return any(n not in self.loaded for n in self.created + self.updated + self.removed)

    def summary(self) -> str:
        sections = [
            f"{label}:\n  " + "\n  ".join(items)
            for label, items in (
                ("Added", self.created),
                ("Updated", self.updated),
                ("Renamed", self.renamed),
                ("Removed", self.removed),
                ("Saved to Spoolman", self.pushed),
                *self.unsent,
                ("Replaced by another preset's value for the same filament", self.overruled),
                ("Not updated, as you saved it during the sync; sync again", self.postponed),
                ("New Spoolman fields", self.fields_added),
                ("Errors", self.errors),
            )
            if items
        ]
        if not sections:
            return "Your Spoolman presets are up to date."
        if self.needs_restart:
            sections.append("Restart OrcaSlicer to load the changes." + (f"\n{self.note}" if self.note else ""))
        return "\n\n".join(sections)


def well_formed(state: dict) -> bool:
    """Whether the sync state is what the plugin writes, as far as a sync relies on it."""
    kinds = {"name": str, **dict.fromkeys(("built", "writing", "file", "own", "sessions", "meant_for"), dict)}
    return all(
        isinstance(entry, dict) and all(isinstance(entry[k], kind) for k, kind in kinds.items() if k in entry)
        for entry in state.values()
    )


def preset_id(entry: dict) -> str | None:
    """The filament id of the preset an entry of the state is about."""
    return (entry.get("built") or entry.get("writing") or {}).get("filament_id")


def belongs(entry: dict, saved: dict) -> bool:
    """Whether a preset file is this entry's own, before or after a sync that broke off: a name can pass to
    another spool."""
    return saved.get("filament_id") in [(entry.get(k) or {}).get("filament_id") for k in ("built", "writing")]


def same_filaments(entry: dict, saved: dict) -> bool:
    """Whether a preset file is this entry's own, also under the id of another spool of the same filament."""
    meant = entry["meant_for"].get(saved["filament_id"])
    return belongs(entry, saved) or (bool(meant) and meant == entry["meant_for"].get(preset_id(entry)))


def for_same_filament(state: dict, saved: dict | None, target: Target) -> bool:
    """Whether a preset file is the target's, or that of an earlier spool of the same filament."""
    if not saved or saved.get("filament_id") == target.filament_id:
        return bool(saved)
    earlier = [e["meant_for"].get(saved.get("filament_id"), {}) for e in state.values() if belongs(e, saved)]
    return any(in_common(meant, target.meant_for) for meant in earlier)


def holds_settings_of(entry: dict, saved: dict) -> bool:
    """Whether a preset file has this entry's settings: OrcaSlicer may still write the id the preset had before
    its shared profile got another first filament, or its name another spool of the same filament."""
    meant_for = entry["meant_for"]
    return in_common(meant_for.get(saved["filament_id"], {}), meant_for.get(preset_id(entry), {}))


def saved_again(path: Path, there: dict | None, saved: dict | None) -> bool:
    """Whether OrcaSlicer saved this preset after the sync read it, the first (`saved`) or the second time."""
    now = read_preset(path)
    return bool(now) and (now != there or (bool(saved) and now != saved))


WAIT_NOTE = "Spoolman: waiting for another OrcaSlicer window to finish its sync. If this lasts, close that window."


def alone(method: Callable) -> Callable:
    """From reading the sync state to writing it, no other OrcaSlicer window may do the same: one would write
    back what it read and drop what the other recorded."""

    @functools.wraps(method)
    def locked(self: Syncer, *args: Any, **kwargs: Any) -> Any:
        with one_window(self.state_path.with_name("state.lock"), self.long_wait):
            return method(self, *args, **kwargs)

    return locked


class Syncer:
    """Spoolman <-> preset files. Knows nothing of OrcaSlicer itself, so it is tested on its own.

    `delete_live(name)` deletes a preset from the running OrcaSlicer, and `rename_live(old, new)`
    loads preset `new`, moves the filament slots holding `old` to it and deletes `old`; each returns
    False when it can't.
    """

    def __init__(
        self,
        spoolman: Spoolman,
        catalog: Catalog,
        folder: Path,
        state_path: Path,
        per_spool: bool = True,
        version: str = "2.5.0.0",
        delete_live: Callable[[str], bool] | None = None,
        rename_live: Callable[[str, str], bool] | None = None,
        session: str = "",
        in_memory: Callable[[str], dict | None] | None = None,
        long_wait: Callable[[], None] = lambda: log(WAIT_NOTE),
    ):
        self.spoolman, self.catalog, self.folder, self.state_path = spoolman, catalog, folder, state_path
        self.per_spool, self.version = per_spool, version
        self.delete_live, self.rename_live = delete_live, rename_live
        self.session, self.in_memory = session, in_memory  # this OrcaSlicer, and a preset as it has it loaded
        self.long_wait = long_wait

    def loaded_preset(self, name: str) -> dict | None:
        return self.in_memory(name) if self.in_memory else None

    def take_edits(self, entry: dict, saved: dict, fields: dict[str, dict], just_saved: bool) -> Edits:
        # Read after the file: OrcaSlicer changes its memory before it writes.
        in_memory = self.in_memory(entry["name"]) if self.in_memory else saved
        profile = self.profile(entry.get("parent"))
        return take_edits(entry, saved, in_memory, profile, fields, self.session, just_saved)

    def state(self) -> dict:
        """The sync state. A rename that broke off after OrcaSlicer had deleted the old preset is done, and so
        is a new preset whose file is there. "meant_for" says for each id a preset's file can have which
        filaments its edits are for; versions without it stored only who got them. A damaged one is empty here,
        until a sync has made it again (`recovered`)."""
        state = read_own_json(self.state_path)
        self.damaged = self.state_path.exists() if state is None else not well_formed(state)
        if state is None or self.damaged:
            return {}
        for key, entry in state.items():
            if "meant_for" not in entry:
                fids = entry.get("shares_with") or ([int(key)] if key.isdigit() else [])
                ids = [entry[k]["filament_id"] for k in ("built", "writing") if entry.get(k)]
                entry["meant_for"] = {i: {str(fid): None for fid in fids} for i in ids}
            if "writing" in entry and not entry["built"]:
                file = read_preset(preset_path(self.folder, entry["name"])) or {}
                if file.get("filament_id") == entry["writing"]["filament_id"]:
                    entry["built"] = entry.pop("writing")
            new = entry.get("renaming")
            if new and preset_path(self.folder, new).exists():
                old = read_preset(preset_path(self.folder, entry["name"]))  # maybe another spool's by now
                if old is None or not belongs(entry, old):
                    entry["name"] = new
                    del entry["renaming"]
        return state

    def recovered(self, targets: list[Target]) -> dict:
        """The sync state made again from the plugin's presets, after its file was damaged. What the user changed
        in a preset can't be told from what a sync wrote, so every setting without a Spoolman field counts as
        changed and stays. A synced one that differs from Spoolman stays too, and the sync names it."""

        def may_be_of(target: Target, name: str) -> bool:
            return is_name_of(target, name) or (self.per_spool and is_earlier_name_of(target, name))

        # One of these that can't be read stops the sync: with a new state its edits would be lost.
        files = {
            path.stem: read_preset(path)
            for path in (self.folder / BASE_FOLDER).glob("*.json")
            if any(may_be_of(t, path.stem) for t in targets)
        }
        ours = {name: saved for name, saved in files.items() if saved and has_our_id(saved)}
        state = {}
        for target in targets:
            # Any other name is a copy the user saved. So may be one that differs in the grams only: where that
            # leaves several, none is touched, and the spool gets a new preset.
            same_id = [n for n, saved in ours.items() if saved["filament_id"] == target.filament_id]
            named = [n for n in same_id if n == target.name] or [n for n in same_id if is_name_of(target, n)]
            if not named:
                named = [n for n in same_id if may_be_of(target, n)]
            if not named and target.key.startswith("profile:") and target.name in ours:
                # The id of a filament that led the shared profile before, unless it is that filament's own preset.
                holder = ours[target.name]["filament_id"]
                if not any(t.filament_id == holder and is_name_of(t, target.name) for t in targets):
                    named = [target.name]
            if len(named) != 1:
                continue
            name, saved = named[0], ours[named[0]]
            try:
                built, parent = build_preset(self.catalog, target.filament, name, target.filament_id, self.version)
            except SpoolmanError:  # the sync reports it
                built, parent = dict.fromkeys(saved), None
            state[target.key] = {
                "name": name,
                "parent": parent,
                "built": {
                    **{k: None for k in saved if k not in SYNCED and k not in SPOOLMANS},
                    **{k: v for k, v in built.items() if k in SYNCED},
                    "filament_id": saved["filament_id"],
                },
                "shares_with": target.shares_with,
                "meant_for": dict.fromkeys((saved["filament_id"], target.filament_id), target.meant_for),
            }
        return state

    def save_state(self, state: dict) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        write_json(self.state_path, state)

    def profile(self, name: str | None) -> dict:
        """The system profile a preset was built from; empty when OrcaSlicer no longer has it."""
        return self.catalog.config_of(name) if name in self.catalog.names() else {}

    def push(self, fids: list[int], name: str, edits: Edits, report: Report) -> None:
        """Write edited settings to the Spoolman filaments sharing them."""
        if edits.kept:
            report.kept.append(f"{name}: " + ", ".join(edits.kept))
        if edits.unsure:
            report.unsure.append(f"{name}: " + ", ".join(edits.unsure))
        if edits.extra:
            for fid in fids:
                self.spoolman.set_filament_extra(fid, edits.extra)
            report.pushed.append(f"{name}: " + ", ".join(k[len(EXTRA_PREFIX) :] for k in edits.extra))

    def settle_names(self, targets: list[Target], state: dict, strangers: dict[str, dict]) -> None:
        """Give each preset a name no other one has. Where two have one name (up to 0.2.4), the one whose file
        it is keeps it, as the filament slots mean that one, and the other becomes a new preset."""
        claims: dict[str, list[str]] = {}
        for key in (t.key for t in targets if t.key not in strangers):
            if state.get(key, {}).get("name") and not state[key].get("removed"):
                claims.setdefault(state[key]["name"].lower(), []).append(key)
        own = {}
        for keys in claims.values():
            theirs = keys
            if len(keys) > 1:
                try:
                    files = {k: read_preset(preset_path(self.folder, state[k]["name"])) for k in keys}
                    theirs = [k for k in keys if files[k] and belongs(state[k], files[k])] or keys[:1]
                except OSError as exc:  # locked for now: they keep the name until a sync can tell whose it is
                    log(f"can't read {state[keys[0]]['name']}.json: {exc}")
            own.update({k: state[k]["name"] for k in theirs})
        staying = {t.key for t in targets} - set(strangers)
        going = {e["name"] for k, e in state.items() if k not in staying and e.get("name") and not e.get("removed")}
        unique_names(targets, self.catalog.names(), own, going - set(own.values()))
        for target in targets:
            if any(target.key in keys for keys in claims.values()) and target.key not in own:
                state[target.key]["name"] = target.name
                state[target.key].pop("sessions", None)  # those are about the other one's file

    def send_edits(
        self,
        state: dict,
        targets: list[Target],
        strangers: dict[str, dict],
        spools: list[dict],
        fields: dict[str, dict],
        report: Report,
    ) -> tuple[dict[int, dict], dict[str, tuple[dict | None, list[str]]]]:
        """Send the edits saved in OrcaSlicer, before any preset is built: every preset sharing those settings
        (other spools, other filaments with the same Orca: Profile) is built with them. Returns what each
        filament got, and for each preset its own file and the settings edited in it."""
        pushed: dict[int, dict] = {}
        pushed_by: dict[tuple[int, str], str] = {}
        found: dict[str, tuple[dict | None, list[str]]] = {key: (None, []) for key in strangers}
        staying = [t.key for t in targets if t.key in state and t.key not in strangers]
        # The presets that go first: where both were edited, the one that stays wins.
        for key in [k for k in state if k not in staying] + staying:
            known = state[key]
            if not known.get("name") or known.get("removed"):
                continue
            try:
                path = preset_path(self.folder, known["name"])
            except SpoolmanError:
                continue
            if not is_ours(path):
                continue
            saved = read_preset(path)
            own_file = saved if saved and same_filaments(known, saved) else None
            if key in staying:
                edited = edits_in(own_file, known.get("built"))
                if "writing" in known:  # the sync that wrote it broke off: only what differs from that too
                    edited = [k for k in edits_in(own_file, known["writing"]) if k in edited]
                found[key] = (own_file, edited)
            if not saved:
                continue
            others = [e for k, e in state.items() if k != key and e.get("name") == known["name"]]
            if not own_file and any(belongs(e, saved) for e in others):
                continue  # the name passed on in a sync that broke off
            ours = holds_settings_of(known, saved)
            # What a file of another preset has stays out of the state too.
            edits = self.take_edits(known if ours else copy.deepcopy(known), saved, fields, just_saved=False)
            meant = known["meant_for"][saved["filament_id"]] if ours else {}
            # Its spool is gone, and without a time the filament's number may be another server's by now.
            untold = key not in staying and None in meant.values()
            fids = [] if untold else recipients(key, meant, spools)
            if key not in staying or not fids:
                lost = [] if fids else [label for label in edits.labels if label not in edits.kept + edits.unsure]
                lost += edits.kept + edits.unsure
                if key in strangers:
                    waiting = [SYNCED[k][0] for k, own in known.get("own", {}).items() if own.get("value") is None]
                    lost += [label for label in waiting if label not in lost]
                if lost:
                    report.lost.append(f"{known['name']}: " + ", ".join(lost))
                edits = Edits(extra=edits.extra if fids else {})
            self.push(fids, known["name"], edits, report)
            for name, value in edits.extra.items():
                for fid in fids:
                    earlier = pushed.setdefault(fid, {})
                    if name in earlier and earlier[name] != value:
                        overruled = f"{pushed_by[fid, name]}: {SYNCED[name[len(EXTRA_PREFIX) :]][0]}"
                        if overruled not in report.overruled:
                            report.overruled.append(overruled)
                    earlier[name] = value
                    pushed_by[fid, name] = known["name"]
        return pushed, found

    @alone
    def sync(self, live: bool = False) -> Report:
        """Bring the preset files in line with Spoolman.

        `live`: the running OrcaSlicer can follow a rename (rename_live), so presets whose name
        changed (grams left, a renamed filament) get the new name. Otherwise they keep the old one:
        a renamed file would leave its filament slots empty after the next start.
        """
        report = Report()
        state = self.state()
        # A rename that broke off earlier: the old preset stays, the new one is removed below.
        for entry in [e for e in state.values() if "renaming" in e]:
            new = entry.pop("renaming")
            state[f"renaming:{new}"] = {"name": new, "removed": True}
        spools = self.spoolman.spools()
        fields = self.spoolman.fields()
        report.fields_added = self.spoolman.add_missing_fields(fields)
        if report.fields_added:
            fields = self.spoolman.fields()
        self.folder.mkdir(parents=True, exist_ok=True)
        replaced = adopt_stray_presets(self.folder)
        targets = targets_for(spools, self.per_spool)
        if self.damaged:
            state = self.recovered(targets)
            report.errors.append(DAMAGED_NOTE)
        # A filament that joins or leaves a shared profile gets another key, and may keep its preset.
        keys = {t.key for t in targets}
        for target in targets:
            there = state.get(target.key)
            if there and not there.get("removed"):
                continue
            for key in [k for k in state if k not in keys]:
                if preset_id(state[key]) == target.filament_id and is_name_of(target, state[key].get("name", "")):
                    state[target.key] = {**state.pop(key), "shares_with": target.shares_with}
                    if there and "name" in there:  # OrcaSlicer may write that one back: the sync still removes it
                        state[f"removed:{there['name']}"] = there
        # Another server's spool or filament under this id, or a spool that holds another filament now: it gets a
        # new preset under its own name, as OrcaSlicer may still have the old one loaded.
        strangers = {
            t.key: state[t.key]
            for t in targets
            if (meant := state.get(t.key, {}).get("meant_for", {}).get(preset_id(state.get(t.key, {}))))
            and not in_common(meant, t.meant_for)
        }
        had_name = [(e.get("name"), e.get("meant_for", {})) for e in state.values()]
        self.settle_names(targets, state, strangers)
        # Before the files are read: what is saved after this is an edit the next sync finds.
        memory = {
            t.key: self.loaded_preset((t.key not in strangers and state.get(t.key, {}).get("name")) or t.name)
            for t in targets
        }
        pushed, found = self.send_edits(state, targets, strangers, spools, fields, report)
        for key, entry in strangers.items():
            del state[key]
            state[f"removed:{entry['name']}"] = {"name": entry["name"], "removed": True}

        # Nothing is written before the state knows of it: a sync that breaks off would otherwise take its
        # own presets for edits. `unwritten` is that state, and `writes` what follows.
        new_state: dict[str, dict] = {}
        unwritten = dict(state)
        writes: list[tuple] = []
        for target in targets:
            known = state.get(target.key, {})
            old_name = None if known.get("removed") else known.get("name")
            filament = target.filament
            filament = dict(filament, extra={**(filament.get("extra") or {}), **pushed.get(int(filament["id"]), {})})

            entry = {k: known[k] for k in ("file", "sessions", "own") if k in known}

            def build(
                name: str,
                saved: dict | None,
                edits: list[str],
                filament: dict = filament,
                target: Target = target,
                entry: dict = entry,
            ) -> tuple[dict, str, dict]:
                built, parent = build_preset(self.catalog, filament, name, target.filament_id, self.version)
                profile, extra = self.profile(parent), filament["extra"]
                preset = with_own_values(entry, merge(built, saved, edits), saved, profile, extra)
                return built, parent, preset

            try:
                name = target.name
                path = preset_path(self.folder, name)
                old_path = preset_path(self.folder, old_name) if old_name else path
                rename = old_path != path and old_path.exists()
                if rename and not (live and self.rename_live):
                    name, path, rename = old_name, old_path, False
                    report.stale += 1
                for checked in {path, old_path}:
                    if not is_ours(checked):
                        raise SpoolmanError(not_ours(checked))
                there = read_preset(old_path)
                saved, edits = found.get(target.key) or (there if for_same_filament(state, there, target) else None, [])
                built, parent, preset = build(name, saved, edits)
            except SpoolmanError as exc:
                report.errors.append(str(exc))
                if known:
                    new_state[target.key] = known
                continue

            entry["meant_for"] = {
                filament_id: meant
                for had, ids in [(name, known.get("meant_for", {})), *had_name]
                if had == name
                for filament_id, meant in ids.items()
                if in_common(meant, target.meant_for)
            } | {target.filament_id: target.meant_for}
            remember(entry, preset, self.session, memory[target.key])
            # The preset this one replaces, under another name, goes: its edits don't count any more.
            for key, replaced_entry in state.items():
                if key not in keys and "name" in replaced_entry and preset_id(replaced_entry) == target.filament_id:
                    unwritten[key] = {"name": replaced_entry["name"], "removed": True}
            unwritten[target.key] = {
                **before_writing(entry, preset, saved or there),
                "name": old_name if rename else name,
                "parent": parent,
                "built": known.get("built") or {},
                "writing": built,
                "shares_with": target.shares_with,
                **({"renaming": name} if rename else {}),
            }

            writes.append(
                (
                    target,
                    entry,
                    build,
                    rename,
                    name,
                    path,
                    old_name,
                    old_path,
                    saved,
                    there,
                    edits,
                    built,
                    parent,
                    preset,
                )
            )

        try:
            self.save_state(unwritten)
        except OSError as exc:
            report.errors.append(f"Couldn't save the sync state, so no preset was changed: {exc}")
            report.updated += [n for n in replaced if n in self.names(state)]
            return report
        for write in writes:
            target, entry, build, rename, name, path, old_name, old_path, saved, there, edits, built, parent, preset = (
                write
            )
            if saved_again(old_path, there, saved):
                new_state[target.key] = unwritten[target.key]  # the next sync takes the edit
                report.postponed.append(old_name or name)
                continue
            renamed = False
            if rename:
                save_preset(path, preset)  # a new preset, and a new Orca Cloud copy
                renamed = self.rename_live(old_name, name)
                if renamed:
                    remove_preset(old_path)  # usually gone already with OrcaSlicer's delete
                    report.renamed.append(f"{old_name} → {name}")
                    report.loaded.append(name)
                    remember(entry, preset, self.session, preset)
                else:
                    path.unlink(missing_ok=True)
                    report.stale += 1
                    if saved_again(old_path, there, saved):  # unsaved edits can be why the rename failed
                        new_state[target.key] = unwritten[target.key]
                        report.postponed.append(old_name)
                        continue
                    name, path = old_name, old_path
                    built, parent, preset = build(name, saved, edits)
            new_state[target.key] = {
                **entry,
                "name": name,
                "parent": parent,
                "built": built,
                "shares_with": target.shares_with,
            }
            report.written[name] = preset
            # A preset an earlier version wrote in the system's encoding is one OrcaSlicer can't read.
            if renamed or (saved == preset and old_path == path and read_json(path) == saved):
                continue
            if old_path != path:
                old_path.unlink(missing_ok=True)
            save_preset(path, preset)
            (report.updated if there else report.created).append(name)

        # Presets whose update earlier versions left where OrcaSlicer doesn't look: load them now.
        report.updated += [
            n for n in replaced if n not in report.updated + report.created and n in self.names(new_state)
        ]

        in_use = {entry.get("name", "") for entry in new_state.values()}
        for key, known in state.items():
            if key in new_state or known.get("name", "") in in_use:
                continue
            try:
                path = preset_path(self.folder, known["name"])
            except (SpoolmanError, KeyError):
                continue
            alike = [preset_path(self.folder, n) for n in in_use if n.lower() == known["name"].lower()]
            if path.exists() and any(p.exists() and p.samefile(path) for p in alike):
                continue  # one file under both names, as on Windows
            if path.exists() and is_ours(path):
                if self.delete_live and self.delete_live(known["name"]):
                    report.loaded.append(known["name"])
                remove_preset(path)  # the file may be gone already with OrcaSlicer's delete
                report.removed.append(known["name"])
                # Keep watching it: OrcaSlicer may write it back once from memory before restarting.
                new_state[key] = {"name": known["name"], "removed": True}

        try:
            self.save_state(new_state)
        except OSError as exc:  # the presets are written: OrcaSlicer still has to load them
            report.errors.append(f"Couldn't save the sync state: {exc}")
        return report

    @alone
    def opened(self) -> None:
        """OrcaSlicer has started: note what it loaded, before a save or a sync."""
        state = self.state()
        for entry in state.values():
            name = entry.get("name", "")
            in_memory = self.loaded_preset(name)
            if in_memory:
                opened(entry, in_memory, read_preset(preset_path(self.folder, name)) or {}, self.session)
        if state:
            self.save_state(state)

    @alone
    def loaded(self, imported: dict[str, dict], written: dict[str, dict]) -> None:
        """OrcaSlicer has loaded these presets (`imported`: what their files held) after a sync that left them
        as `written`. Another window's sync may have changed a file since: then this OrcaSlicer has an older
        value. One that isn't the sync's is an edit saved before the import, and stays one."""
        state = self.state()
        for entry in state.values():
            name, file = entry.get("name"), entry.get("file") or {}
            if name in imported and self.session in entry.get("sessions", {}):
                ours = {k: v for k, v in written.get(name, {}).items() if k in file and k in imported[name]}
                entry["sessions"][self.session]["holds"] = {
                    k: v for k, v in ours.items() if equal(k, v, imported[name][k]) and not equal(k, v, file[k])
                }
        if not self.damaged:
            self.save_state(state)

    @staticmethod
    def names(state: dict) -> set[str]:
        return {entry["name"] for entry in state.values() if entry.get("name") and not entry.get("removed")}

    @alone
    def push_saved(self, name: str) -> Report:
        """Write the settings of a preset just saved in OrcaSlicer to Spoolman."""
        report = Report()
        state = self.state()
        named = {k: e for k, e in state.items() if e.get("name") == name and not e.get("removed")}
        if not named:
            return report
        path = preset_path(self.folder, name)
        saved = read_preset(path)
        if not saved or not is_ours(path):
            return report
        # A sync that gives the name to another spool broke off: whose file is it?
        named = {k: e for k, e in named.items() if belongs(e, saved)} or named
        for key, entry in named.items():
            in_memory = self.loaded_preset(name) or {}
            before, ours = copy.deepcopy(entry), holds_settings_of(entry, saved)
            edits = self.take_edits(entry, saved, self.spoolman.fields(), just_saved=True)
            fids = []
            if ours and edits.extra:
                fids = recipients(key, entry["meant_for"][saved["filament_id"]], self.spoolman.spools())
            if not ours or (edits.extra and not fids):
                if edits.labels:
                    report.lost.append(f"{name}: " + ", ".join(edits.labels))
                state[key] = before  # the next sync puts the file right
                continue
            self.push(fids, name, edits, report)
            entry["built"] = {
                **entry["built"],
                **{k: saved[k] for k in SYNCED if EXTRA_PREFIX + k in edits.extra and k not in entry["own"]},
            }
            # A sync may have changed the file since the save, so its memory counts, not only this file.
            file = entry["file"]
            holds = {
                k: v
                for k, v in in_memory.items()
                if k in file and not equal(k, v, file[k]) and in_old_memory(entry, k, v, self.session)
            }
            entry["sessions"][self.session] = {
                "seen": time.time(),
                "holds": {**holds, **{k: saved[k] for k in edits.restored}},
            }
            self.save_state(state)
            if edits.restored:
                self.restore(path, saved, edits.restored)
        return report

    @staticmethod
    def restore(path: Path, saved: dict, values: dict) -> None:
        """Put these settings right in the file as it is now: since it was read (`saved`), OrcaSlicer may have
        saved it again, which stays, or another window's sync given it to another spool."""
        now = read_preset(path)
        if now and is_ours(path) and now["filament_id"] == saved["filament_id"]:
            save_preset(path, {**now, **{k: v for k, v in values.items() if equal(k, now.get(k), saved[k])}})


def take_over_storage(old: Path, new: Path) -> None:
    """Copy settings and sync state from the folder of the plugin's earlier name. The settings come last:
    once they exist the takeover counts as done, and without the state a sync can't tell edits."""
    try:
        settings, state = read_own_json(old / "settings.json"), read_own_json(old / "state.json")
        new.mkdir(parents=True, exist_ok=True)
        if state is not None:
            write_json(new / "state.json", upgrade_state(state))
        write_json(new / "settings.json", settings or {})
    except OSError as exc:
        log(f"couldn't take over the settings from {old.name}, the next start tries again: {exc}")
    else:
        log(f"took over settings from {old.name}")


def upgrade_state(state: dict) -> dict:
    """Sync state written by the plugin's earlier name: 'generated'/'members' -> 'built'/'shares_with'."""
    for entry in state.values():
        if isinstance(entry, dict):
            if "generated" in entry:
                entry["built"] = entry.pop("generated")
            if "members" in entry:
                entry["shares_with"] = entry.pop("members")
    return state
