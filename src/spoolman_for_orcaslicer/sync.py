"""Syncing Spoolman spools and filaments with OrcaSlicer presets."""

from __future__ import annotations

import copy
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .catalog import Catalog
from .config import EXTRA_PREFIX, SYNCED
from .edits import Edits, forget_old_sessions, note_unsent, opened, remember, take_edits, with_own_values
from .files import read_json, read_own_json, write_json
from .log import log
from .naming import Target, targets_for
from .presets import (
    adopt_stray_presets,
    build_preset,
    edits_in,
    is_ours,
    merge,
    preset_path,
    read_preset,
    remove_preset,
    save_preset,
)
from .spoolman import Spoolman, SpoolmanError

KEPT_NOTE = "Kept in this preset only (Spoolman holds one value for every nozzle type)"


@dataclass
class Report:
    created: list[str] = field(default_factory=list)
    updated: list[str] = field(default_factory=list)
    renamed: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    pushed: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)  # edits Spoolman can't hold: they stay in the preset
    overruled: list[str] = field(default_factory=list)  # edits that lost to another preset's
    fields_added: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    loaded: list[str] = field(default_factory=list)  # applied to the running OrcaSlicer already
    stale: int = 0  # presets whose name changed in Spoolman but that couldn't be renamed now
    note: str = ""

    @property
    def changed(self) -> bool:
        return bool(self.created or self.updated or self.renamed or self.removed)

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
                (KEPT_NOTE, self.kept),
                ("Replaced by a later preset's value for the same filament", self.overruled),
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
    ):
        self.spoolman, self.catalog, self.folder, self.state_path = spoolman, catalog, folder, state_path
        self.per_spool, self.version = per_spool, version
        self.delete_live, self.rename_live = delete_live, rename_live
        self.session = session  # differs for every start of OrcaSlicer

    def state(self) -> dict:
        return read_own_json(self.state_path) or {}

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
        if edits.extra:
            for fid in fids:
                self.spoolman.set_filament_extra(fid, edits.extra)
            report.pushed.append(f"{name}: " + ", ".join(k[len(EXTRA_PREFIX) :] for k in edits.extra))

    def sync(self, live: bool = False) -> Report:
        """Bring the preset files in line with Spoolman.

        `live`: the running OrcaSlicer can follow a rename (rename_live), so presets whose name
        changed (grams left, a renamed filament) get the new name. Otherwise they keep the old one:
        a renamed file would leave its filament slots empty after the next start.
        """
        report = Report()
        state = self.state()
        spools = self.spoolman.spools()
        fields = self.spoolman.fields()
        report.fields_added = self.spoolman.add_missing_fields(fields)
        if report.fields_added:
            fields = self.spoolman.fields()
        self.folder.mkdir(parents=True, exist_ok=True)
        replaced = adopt_stray_presets(self.folder)
        targets = targets_for(spools, self.per_spool, self.catalog.names())

        # Edits saved in OrcaSlicer go to Spoolman first, so every preset sharing those settings
        # (other spools, other filaments with the same Orca: Profile) is built with them below.
        pushed: dict[int, dict] = {}
        pushed_by: dict[tuple[int, str], str] = {}
        found: dict[str, tuple[dict | None, list[str]]] = {}
        for target in targets:
            known = state.get(target.key, {})
            if not known.get("name") or known.get("removed"):
                continue
            try:
                path = preset_path(self.folder, known["name"])
            except SpoolmanError:
                continue
            if not is_ours(path):
                continue
            saved = read_preset(path)
            found[target.key] = (saved, edits_in(saved, known.get("built")))
            if not saved:
                continue
            opened(known, saved, self.session)
            profile = self.profile(known.get("parent"))
            edits = take_edits(known, saved, profile, fields, self.session, just_saved=False)
            self.push(target.shares_with, known["name"], edits, report)
            for key, value in edits.extra.items():
                for fid in target.shares_with:
                    earlier = pushed.setdefault(fid, {})
                    if key in earlier and earlier[key] != value:
                        lost = f"{pushed_by[fid, key]}: {SYNCED[key[len(EXTRA_PREFIX) :]][0]}"
                        if lost not in report.overruled:
                            report.overruled.append(lost)
                    earlier[key] = value
                    pushed_by[fid, key] = known["name"]

        new_state: dict[str, dict] = {}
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
                        raise SpoolmanError(
                            f"{checked.name} is a preset of yours, not a Spoolman one; "
                            "rename it to let the plugin manage this spool"
                        )
                saved, edits = found.get(target.key) or (read_preset(old_path), [])
                built, parent, preset = build(name, saved, edits)
            except SpoolmanError as exc:
                report.errors.append(str(exc))
                if known:
                    new_state[target.key] = known
                continue

            if rename:
                save_preset(path, preset)  # a new preset, and a new Orca Cloud copy
                if self.rename_live(old_name, name):
                    remove_preset(old_path)  # usually gone already with OrcaSlicer's delete
                    report.renamed.append(f"{old_name} → {name}")
                    report.loaded.append(name)
                    remember(entry, preset, self.session, loaded=True)
                    new_state[target.key] = {
                        **entry,
                        "name": name,
                        "parent": parent,
                        "built": built,
                        "shares_with": target.shares_with,
                    }
                    continue
                path.unlink(missing_ok=True)
                report.stale += 1
                name, path = old_name, old_path
                built, parent, preset = build(name, saved, edits)

            remember(entry, preset, self.session)
            new_state[target.key] = {
                **entry,
                "name": name,
                "parent": parent,
                "built": built,
                "shares_with": target.shares_with,
            }
            # A preset an earlier version wrote in the system's encoding is one OrcaSlicer can't read.
            if saved == preset and old_path == path and read_json(path) == saved:
                continue
            if old_path != path:
                old_path.unlink(missing_ok=True)
            save_preset(path, preset)
            (report.updated if saved else report.created).append(name)

        # Presets whose update earlier versions left where OrcaSlicer doesn't look: load them now.
        report.updated += [
            n for n in replaced if n not in report.updated + report.created and n in self.names(new_state)
        ]

        in_use = {entry["name"] for entry in new_state.values()}
        for key, known in state.items():
            if key in new_state or known.get("name") in in_use:
                continue
            try:
                path = preset_path(self.folder, known["name"])
            except (SpoolmanError, KeyError):
                continue
            if path.exists() and is_ours(path):
                if self.delete_live and self.delete_live(known["name"]):
                    report.loaded.append(known["name"])
                remove_preset(path)  # the file may be gone already with OrcaSlicer's delete
                report.removed.append(known["name"])
                # Keep watching it: OrcaSlicer may write it back once from memory before restarting.
                known["removed"] = True
            # And when the spool comes back, its preset is still in the memory of a running OrcaSlicer.
            forget_old_sessions(known)
            if known.get("removed") and (known["sessions"] or known["name"] in report.removed):
                new_state[key] = {k: known[k] for k in ("name", "removed", "file", "sessions", "own") if k in known}

        try:
            self.save_state(new_state)
        except OSError as exc:  # the presets are written: OrcaSlicer still has to load them
            report.errors.append(f"Couldn't save the sync state: {exc}")
        return report

    def opened(self) -> None:
        """OrcaSlicer has started: note what it loaded, before a sync or a save changes the files."""
        state = self.state()
        for entry in state.values():
            try:
                saved = read_preset(preset_path(self.folder, entry["name"]))
            except (OSError, SpoolmanError, KeyError):
                continue
            if saved and "file" in entry:
                opened(entry, saved, self.session)
        if state:
            self.save_state(state)

    def loaded(self, names: list[str]) -> None:
        """OrcaSlicer has loaded these presets as their files are."""
        state = self.state()
        for entry in state.values():
            if entry.get("name") in names and self.session in entry.get("sessions", {}):
                entry["sessions"][self.session]["holds"] = {}
        self.save_state(state)

    @staticmethod
    def names(state: dict) -> set[str]:
        return {entry["name"] for entry in state.values() if entry.get("name") and not entry.get("removed")}

    def push_saved(self, name: str) -> Report:
        """Write the settings of a preset just saved in OrcaSlicer to Spoolman."""
        report = Report()
        state = self.state()
        for key, entry in state.items():
            if entry.get("name") != name:
                continue
            saved = read_preset(preset_path(self.folder, name))
            if entry.get("removed"):  # its spool is gone; should it come back, this is old memory
                if saved:
                    holds = {k: saved[k] for k in SYNCED if k in saved}
                    entry.setdefault("sessions", {})[self.session] = {"seen": time.time(), "holds": holds}
                    self.save_state(state)
                continue
            if not saved:
                return report
            before = copy.deepcopy(entry)
            try:
                profile = self.profile(entry.get("parent"))
                edits = take_edits(entry, saved, profile, self.spoolman.fields(), self.session, just_saved=True)
                fids = entry.get("shares_with") or ([int(key)] if key.isdigit() else [])
                self.push(fids, name, edits, report)
            except SpoolmanError:
                note_unsent(before, saved, self.session)
                self.save_state({**state, key: before})
                raise
            entry["built"] = {
                **entry["built"],
                **{k: saved[k] for k in SYNCED if EXTRA_PREFIX + k in edits.extra and k not in entry["own"]},
            }
            # OrcaSlicer has just written all it has in memory: only what is put back below differs.
            entry["sessions"][self.session] = {"seen": time.time(), "holds": {k: saved[k] for k in edits.restored}}
            self.save_state(state)
            if edits.restored:
                save_preset(preset_path(self.folder, name), {**saved, **edits.restored})
        return report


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
